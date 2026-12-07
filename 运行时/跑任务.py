#!/usr/bin/env python3
"""一条命令跑完：清理 → 预热(注入中文/画质 + 恢复登录态) → 交给三月七小助手 → 收割。

安全纪律（都是被审查出来的坑，别删）：
  1. **单实例**：flock 文件锁 + 检测已有浏览器/9222 占用，绝不双开抢同一个 profile
  2. **拦截跑不了的任务**：模拟宇宙/锄大地要窗口（源码环境锁），带锁的任务 CLI 也拦
  3. **总超时 + 进程组收割**：卡住不会一直烧云游戏时长

用法:
    python3 运行时/跑任务.py 3             # 按序号
    python3 运行时/跑任务.py 清体力         # 按名字
    python3 运行时/跑任务.py --列表
    python3 运行时/跑任务.py 3 --超时 60     # 分钟，默认 120
"""
import argparse
import fcntl
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import 任务表 as 表  # noqa: E402

CONF = HERE / "本机路径.yaml"
LOG_DIR = HERE / "日志"
功耗文件 = HERE / ".功耗.json"
画质档 = {"standard": "0", "low": "2"}
模式名 = {"standard": "标准", "low": "低功耗"}


def 读功耗模式():
    """面板写的偏好：low = 降画质省电（标清）；读不到按标准。"""
    try:
        d = json.loads(功耗文件.read_text(encoding="utf-8"))
        return "low" if d.get("mode") == "low" else "standard"
    except (OSError, ValueError):
        return "standard"
LOCK = HERE / ".运行锁"
# 谁在跑、跑的是哪个：任何入口（面板/AI/网页控制台）都写这一份，插件只读。
任务状态 = HERE / ".当前任务.json"
状态已开始 = False
BROWSER_TAG = "--march-7th-assistant-sr-cloud-game"
DEBUG_PORT = 9222
必需键 = ("chromium", "chromedriver", "浏览器profile", "登录态备份", "三月七目录")

# ---- 画面兜底：小助手自己过不去的普通界面 ----
# 坐标只写「画面比例」，运行时按 innerWidth/innerHeight 换算，不假设 1920×1080。
兜底 = {
    "标题页进入": (0.50, 0.958),         # 标题页底部的「点击进入」
    "配队角色位": [(0.599, 0.888), (0.643, 0.888), (0.688, 0.888), (0.731, 0.888)],
    "配队角色卡": [(0.054, 0.224), (0.121, 0.224), (0.189, 0.224), (0.256, 0.224)],
    "配队启动": (0.858, 0.888),          # 「启动「差分宇宙」」
}
兜底任务 = ("divergent", "divergentloop")   # 会停在配队页的任务
配队静默秒 = 90        # 「开始对局」后日志安静这么久，就按配队页处理（正常加载约 35 秒）
标题页重试秒 = 20      # 同一屏最快多久点一次
弹窗检查秒 = 10        # 多久看一眼云游戏自己的 DOM 弹窗（「网络已恢复 / 我知道了」）
标题页最多点 = 3
# 局内「全屏失明」：恢复的中断对局会让 m7a 一直刷「未识别出任何界面」，
# 它在局里没有「返回主界面」那条路，只有 ESC 退得回大世界（2026-12-07 实测）。
失明触发次数 = 3       # 连续几次未识别就按 ESC
Esc最多次 = 2          # 一次运行最多按几次，避免反复弹菜单
Esc间隔秒 = 15         # 两次 ESC 的最小间隔，给画面反应时间
配队最多试 = 2

子进程 = {}          # 正在跑的 m7a，收到信号时整组收
停止请求 = False      # 收尾阶段用：等大厅/预热时也要能被 SIGTERM 打断


def _装信号处理():
    def _on_term(signum, frame):
        global 停止请求
        停止请求 = True
        print("\n[收到终止信号] 正在收尾（关 m7a → 关浏览器）…", flush=True)
        p = 子进程.get("m7a")
        if p and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                pass
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _on_term)
        except (ValueError, OSError):
            pass


def 归一退出码(rc):
    """把信号退出码折成插件认识的「已中断」。

    SIGTERM/SIGINT 的处理器只收 m7a，父进程这里拿到的是 -15/-2；
    直接 SystemExit(-15) 会被 shell 折成 241，状态里也认不出「已中断」。
    """
    if rc == -15:
        return 143
    if rc == -2:
        return 130
    return rc


class 启动失败(Exception):
    """用户能看懂的失败，不带堆栈。"""


class 已停止(Exception):
    """等待大厅阶段收到 SIGTERM：不算失败，按「已中断」退出（143）。"""


def load_conf():
    if not CONF.exists():
        例子 = HERE / "本机路径.example.yaml"
        raise 启动失败(
            f"缺少配置文件 {CONF.name}。\n"
            f"先复制一份：cp {例子} {CONF}\n然后按本机实际路径改。")
    conf = {}
    for line in CONF.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        conf[k.strip()] = v.split("#")[0].strip()
    缺 = [k for k in 必需键 if not conf.get(k)]
    if 缺:
        raise 启动失败(f"{CONF.name} 里缺少：{', '.join(缺)}（对着 example 补上）")
    return conf


def 写状态(**kw):
    """把当前任务写进 .当前任务.json（原子替换）。

    只回答「跑的是哪个」，不回答「在不在跑」——后者永远看 flock。
    写坏了也不影响跑任务：调用方吞掉异常。
    """
    try:
        cur = json.loads(任务状态.read_text(encoding="utf-8")) if 任务状态.exists() else {}
    except (OSError, ValueError):
        cur = {}
    cur.update(kw)
    try:
        临时 = 任务状态.with_suffix(".json.tmp")
        临时.write_text(json.dumps(cur, ensure_ascii=False), encoding="utf-8")
        临时.replace(任务状态)
    except OSError:
        pass


def 拿锁():
    """进程级文件锁。拿不到说明已经有一个在跑。

    必须 a+ 再截断：以前用 "w" 会在抢锁**之前**把文件清空，
    第二个进程哪怕被拒，也会把正在跑的那个 pid 抹掉——
    结果界面以为空闲、状态条变「空闲」，任务其实还在跑。
    """
    f = open(LOCK, "a+", encoding="utf-8")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        raise 启动失败("已经有一个任务在跑了（同一账号同时只能一个云会话，否则报 -1034）。\n"
                       f"要是确定没在跑，删掉锁文件：{LOCK}")
    f.seek(0)
    f.truncate()
    f.write(str(os.getpid()))
    f.flush()
    return f


def 端口空闲(port):
    """能不能 bind。必须开 SO_REUSEADDR：上一个 chrome 刚退时端口还在 TIME_WAIT，
    以前会把这段时间误判成「被别的程序占着」，导致跑一次之后第二次起不来。"""
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def 带标签的浏览器():
    """找小助手/我们启动的 chrome（靠命令行里的 TAG）。"""
    hits = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
        except OSError:
            continue
        if BROWSER_TAG.encode() in cmd:
            hits.append(pid)
    return hits


def 检查残留():
    hits = 带标签的浏览器()
    if hits:
        # 上一个任务刚收尾时 chrome 可能还在退（最多等 30 秒），等它自己走，
        # 别让用户刚跑完一次就再也起不来。
        for _ in range(20):
            time.sleep(0.5)
            hits = 带标签的浏览器()
            if not hits:
                break
        if hits:
            raise 启动失败("还有一个浏览器开着（云游戏会话没释放）。\n"
                           "先把上一个关掉再来，别强杀（会丢登录态）：\n"
                           "  kill -TERM %s" % " ".join(hits))
    if not 端口空闲(DEBUG_PORT):
        raise 启动失败(f"调试端口 {DEBUG_PORT} 被别的程序占着，浏览器起不来。\n"
                       f"查是谁：ss -ltnp | grep {DEBUG_PORT}")


def 清理旧文件(max_mb):
    print(f"== 清理旧截图/日志（上限 {max_mb}MB）==", flush=True)
    subprocess.run([sys.executable, str(HERE / "清理.py"), "--max-mb", str(max_mb)], check=False)


def 页面状态():
    """返回 (大厅, 登录页, 排队, 待同意, 有协议文本)；端口不通全 False。

    「待同意」= 屏幕上有一个可见的「同意/我同意/接受」按钮。
    这类按钮**不许自动点**：用户协议、隐私政策、实名、支付这些意思表示
    只能由用户本人作出，AI 代点等于替人签约。检测到就停下来等人。
    """
    try:
        import json as _json
        import websocket
        tabs = _json.load(urllib.request.urlopen(
            f"http://127.0.0.1:{DEBUG_PORT}/json", timeout=3))
        pages = [t for t in tabs if t.get("type") == "page"]
        if not pages:
            return False, False, False
        ws = websocket.create_connection(pages[0]["webSocketDebuggerUrl"], timeout=5,
                                         suppress_origin=True)
        try:
            ws.send(_json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {
                "expression":
                    "(()=>{const t=document.body?document.body.innerText:'';"
                    "const lf=document.querySelector('#mihoyo-login-platform-iframe');"
                    # 登录框要看「可见」才算，登录后 iframe 可能还留在 DOM 里
                    "const lv=!!(lf&&lf.getClientRects().length);"
                    "const bs=document.querySelectorAll('button,a,[role=\"button\"],span');"
                    "let ag=false;"
                    "for(const e of bs){const s=(e.innerText||'').trim();"
                    "if(/^(我同意|同意|同意并继续|同意并接受|接受|我已知晓)$/.test(s)"
                    "&&e.getClientRects().length){ag=true;break;}}"
                    "return {lobby:/进入游戏/.test(t),login:lv,"
                    "queue:/排队|预计等待/.test(t),consent:ag,"
                    "terms:/用户协议|隐私政策|服务条款|个人信息保护/.test(t)}})()",
                "returnByValue": True}}))
            while True:
                msg = _json.loads(ws.recv())
                if msg.get("id") == 1:
                    v = msg.get("result", {}).get("result", {}).get("value") or {}
                    return (bool(v.get("lobby")), bool(v.get("login")),
                            bool(v.get("queue")), bool(v.get("consent")),
                            bool(v.get("terms")))
        finally:
            ws.close()
    except Exception:
        return False, False, False, False, False


需要扫码 = object()   # 哨兵：登录失效要保留浏览器，不能一关了之
需要同意 = object()   # 哨兵：出现协议/同意按钮，必须由用户本人点


def 等就绪(warm, timeout=600):
    """等云游戏大厅。排队是正常状态，等；只有预热挂了或登录失效才提前失败。

    默认 10 分钟——云游戏排队经常 1~5 分钟，以前只等 2 分钟会让「排队中」
    被判成失败，还把浏览器关了，等于每试一次丢一次队列。
    """
    end = time.time() + timeout
    排队过 = False
    while time.time() < end:
        if 停止请求:
            raise 已停止()
        if warm.poll() is not None:
            raise 启动失败(f"预热进程退出了（退出码 {warm.returncode}），看上面的日志。")
        lobby, login, queue, consent, terms = 页面状态()
        if lobby:            # 先看大厅：登录框可能只是留在 DOM 里
            return
        if login:            # 登录页上的「同意并登录」属于登录流程，交给扫码那一支
            return 需要扫码
        if consent:          # 独立的协议弹窗/勾选框：不代点
            return 需要同意
        if queue and not 排队过:
            排队过 = True
            print("== 正在排队，等它（最多 10 分钟）==", flush=True)
        time.sleep(3)
    raise 启动失败(f"云游戏大厅 {timeout // 60} 分钟没出来（排队太久或网络异常），看日志。")


# ---------------------------------------------------------------------------
# 画面兜底：m7a 覆盖不到的界面，用 CDP 按画面比例点普通 UI
# ---------------------------------------------------------------------------


def _cdp_连():
    """连到云游戏那个页面。预热占 9222；m7a 发现端口被占时会退到 9223。"""
    import websocket
    for port in (DEBUG_PORT, DEBUG_PORT + 1):
        try:
            tabs = json.load(urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json", timeout=2))
        except Exception:
            continue
        pages = [t for t in tabs if t.get("type") == "page"]
        if not pages:
            continue
        try:
            return websocket.create_connection(pages[0]["webSocketDebuggerUrl"],
                                               timeout=10, suppress_origin=True)
        except Exception:
            continue
    return None


def _cdp_调(ws, mid, method, params=None):
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(ws.recv())
        if msg.get("id") == mid:
            if "error" in msg:
                raise RuntimeError(str(msg["error"]))
            return msg.get("result", {})


def 按比例点击(点列表):
    """按 viewport 比例点一串位置；返回是否点到。"""
    ws = _cdp_连()
    if ws is None:
        return False
    try:
        r = _cdp_调(ws, 1, "Runtime.evaluate",
                   {"expression": "({w:innerWidth,h:innerHeight})", "returnByValue": True})
        v = r.get("result", {}).get("value") or {}
        w, h = float(v.get("w") or 0), float(v.get("h") or 0)
        if w < 100 or h < 100:
            return False
        for i, (rx, ry) in enumerate(点列表):
            x, y = rx * w, ry * h
            base = {"x": x, "y": y, "button": "left", "clickCount": 1, "pointerType": "mouse"}
            _cdp_调(ws, 10 + i * 3, "Input.dispatchMouseEvent",
                   {"type": "mouseMoved", "x": x, "y": y, "button": "none",
                    "buttons": 0, "pointerType": "mouse"})
            _cdp_调(ws, 11 + i * 3, "Input.dispatchMouseEvent",
                   dict(base, type="mousePressed", buttons=1))
            _cdp_调(ws, 12 + i * 3, "Input.dispatchMouseEvent",
                   dict(base, type="mouseReleased", buttons=0))
            time.sleep(0.3)
        return True
    except Exception:
        return False
    finally:
        try:
            ws.close()
        except Exception:
            pass


class 画面兜底(threading.Thread):
    """盯 m7a 日志，只处理它自己过不去的普通界面。

    - 标题页「点击进入」：m7a 认得这一屏但点不动，重试 3 次就失败退出
    - 差分宇宙配队页：日志停在「开始对局」不动，4 个角色位是空的，要先选人再启动

    坐标只用画面比例 + 运行时视口；协议类按钮（「同意/接受」）仍然只有本人能点。
    """

    def __init__(self, 日志路径, tid, 说):
        super().__init__(daemon=True)
        self.日志路径 = Path(日志路径)
        self.tid = tid
        self.说 = 说
        self.停 = threading.Event()
        self.偏移 = 0
        self.最后活动 = time.time()
        self.标题页上次 = 0.0
        self.标题页次数 = 0
        self.配队起点 = None
        self.配队次数 = 0
        self.上次弹窗检查 = 0.0
        self.失明次数 = 0
        self.上次Esc = 0.0
        self.Esc次数 = 0

    # -- 读日志 --
    def _读新行(self):
        try:
            with open(self.日志路径, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self.偏移)
                新 = f.read()
                self.偏移 = f.tell()
        except OSError:
            return
        for 行 in 新.splitlines():
            if not 行.strip():
                continue
            self.最后活动 = time.time()
            self._看行(行)

    def _看行(self, 行):
        if "未识别" in 行:
            self.失明次数 += 1
            if self.失明次数 >= 失明触发次数:
                self._按Esc()
            return
        self.失明次数 = 0
        if "当前界面" in 行 and "点击进入" in 行:
            self._点标题页()
        elif "开始对局" in 行:
            self.配队起点 = time.time()
            self.配队次数 = 0
        elif "检测到" in 行 and self.配队起点:
            self.配队起点 = None      # 已经进对局了，别再点配队

    # -- 动作 --
    def _点知道了(self):
        """云游戏客户端自己的 DOM 弹窗（网络已恢复 / 我知道了）；游戏画面是视频流，碰不到。"""
        ws = _cdp_连()
        if ws is None:
            return False
        try:
            expr = ("(()=>{const b=[...document.querySelectorAll('button,div,span,a')]"
                    ".find(e=>/^(我知道了|知道了)$/.test((e.innerText||'').trim())"
                    "&&e.getClientRects().length);if(b){b.click();return true}return false})()")
            r = _cdp_调(ws, 1, "Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return bool(r.get("result", {}).get("value"))
        except Exception:
            return False
        finally:
            try:
                ws.close()
            except Exception:
                pass

    def _点标题页(self):
        if self.标题页次数 >= 标题页最多点:
            return
        if time.time() - self.标题页上次 < 标题页重试秒:
            return
        self.标题页上次 = time.time()
        self.标题页次数 += 1
        if 按比例点击([兜底["标题页进入"]]):
            self.说("== 兜底：标题页「点击进入」，按画面比例点了一下 ==")
        else:
            self.说("== 兜底：想点标题页，但连不上浏览器（CDP） ==")

    def _按Esc(self):
        """连续失明时按 ESC：恢复的中断对局只能这样退回大世界。"""
        if self.Esc次数 >= Esc最多次:
            return
        if time.time() - self.上次Esc < Esc间隔秒:
            return
        self.上次Esc = time.time()
        self.Esc次数 += 1
        self.失明次数 = 0
        try:
            import 画面
            ok, 原因 = 画面.按键("Escape")
        except Exception as e:                  # noqa: BLE001 —— 兜底失败不能拖垮主流程
            ok, 原因 = False, str(e)
        self.说(f"== 兜底：连续未识别，按 ESC 第 {self.Esc次数} 次：{'成功' if ok else '失败 ' + 原因} ==")

    def _点配队(self):
        if self.tid not in 兜底任务 or self.配队次数 >= 配队最多试:
            return
        self.配队次数 += 1
        ok = 按比例点击(兜底["配队角色位"])
        time.sleep(1.0)
        ok = 按比例点击(兜底["配队角色卡"]) and ok
        time.sleep(1.0)
        ok = 按比例点击([兜底["配队启动"]]) and ok
        if ok:
            self.说("== 兜底：差分宇宙配队页，已点 4 个角色位 → 选人 → 启动 ==")
        else:
            self.说("== 兜底：想自动配队，但连不上浏览器（CDP） ==")

    # -- 主循环 --
    def run(self):
        while not self.停.wait(1.0):
            try:
                self._读新行()
                now = time.time()
                if now - self.上次弹窗检查 > 弹窗检查秒:
                    self.上次弹窗检查 = now
                    if self._点知道了():
                        self.说("== 兜底：点了云游戏弹窗里的「我知道了」 ==")
                if (self.配队起点 and self.tid in 兜底任务
                        and now - self.配队起点 > 配队静默秒
                        and now - self.最后活动 > 配队静默秒):
                    self.配队起点 = None
                    self._点配队()
                    self.最后活动 = time.time()   # 给点击后的画面留反应时间
                    if self.配队次数 < 配队最多试:
                        self.配队起点 = time.time()   # 还在卡就等下一轮再试
            except Exception:
                continue

    def 收工(self):
        self.停.set()


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("任务", nargs="?", default="", help="序号 / 中文名 / task id")
    ap.add_argument("--列表", action="store_true", help="列出可跑的任务")
    ap.add_argument("--超时", type=int, default=120, help="任务总超时（分钟），默认 120")
    ap.add_argument("--不关浏览器", action="store_true",
                    help="跑完留着浏览器方便人工接手（下次跑任务前要先关掉它）")
    ap.add_argument("--画质", default=None, choices=["0", "1", "2", "3"],
                    help="不传就按面板的功耗模式：标准=0，低功耗=2")
    ap.add_argument("--来源", default="cli", choices=["cli", "ai", "panel", "web"],
                    help="谁起的（写进 .当前任务.json，方便事后查）")
    args = ap.parse_args()
    模式 = 读功耗模式()
    画质 = args.画质 if args.画质 is not None else 画质档[模式]
    args.画质 = 画质

    if getattr(args, "列表") and args.任务:
        raise 启动失败("--列表 和任务名不能一起用：要列表就别给任务。")
    if getattr(args, "列表") or not args.任务:
        print("可跑的任务（序号｜名字｜说明）：")
        print(表.列表文本())
        if not args.任务:
            print("\n用法：python3 运行时/跑任务.py 3")
        return 0

    定位 = 表.定位(args.任务)
    if not 定位:
        建议 = 表.相近(args.任务)
        hint = f"\n你是不是想跑：{'、'.join(建议)}" if 建议 else ""
        raise 启动失败(f"没有「{args.任务}」这个任务。{hint}\n用 --列表 看全部。")
    名, tid, 锁 = 定位
    if 锁:
        raise 启动失败(f"「{名}」现在跑不了：{锁}\n换个任务吧，用 --列表 看能跑的。")

    条目 = 表.按名.get(名) or {}
    需要显示 = 条目.get("显示") == "xvfb"

    _装信号处理()
    conf = load_conf()
    保留浏览器 = args.不关浏览器
    留浏览器 = "按你的要求"
    锁文件 = 拿锁()
    rc = None          # 没跑到 m7a 就异常时保持 None，finally 里不能拿它做退出码判断
    try:
        检查残留()
        显示进程 = None
        if 需要显示:
            显示进程 = 确保虚拟显示()
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        日志 = LOG_DIR / f"{time.strftime('%m%d-%H%M')}-{tid}.log"
        global 状态已开始
        写状态(号=条目.get("号"), 名=名, id=tid, pid=os.getpid(), 开始=int(time.time()),
               来源=args.来源, 日志=str(日志), 参数=sys.argv[1:])
        状态已开始 = True

        with open(日志, "w", encoding="utf-8") as fh:  # 预热 + m7a 写同一份日志
            def 说(msg):
                """自己的检查点也写进任务日志，控制台只读一份就够。"""
                fh.write(msg + "\n")
                fh.flush()
                print(msg, flush=True)
            说(f"== 功耗模式：{模式名[模式]}（画质 {画质}）==")
            if 模式 == "low":
                说("提示：低功耗模式用标清画质省电，截图识别可能下降；任务失败可切回标准模式重试。")
            fh.flush()
            清理旧文件(float(conf.get("截图上限MB", 50)))
            fh.flush()
            说("== 预热：注入中文/画质 + 恢复登录态 + 打开云游戏 ==")
            预热 = subprocess.Popen(
                [sys.executable, str(HERE / "预热.py"),
                 "--chromium", conf["chromium"], "--driver", conf["chromedriver"],
                 "--profile", conf["浏览器profile"], "--backup", conf["登录态备份"],
                 "--quality", args.画质, "--hold"],
                stdout=fh, stderr=subprocess.STDOUT, text=True, start_new_session=True,
                env=dict(os.environ, **({"DISPLAY": DISPLAY} if 需要显示 else {})))
            try:
                状态 = 等就绪(预热)
                if 状态 is 需要同意:
                    # 「同意」这类按钮不许自动点：用户协议/隐私政策/实名/支付是用户本人的
                    # 意思表示，AI 代点等于替人签约。停在等人，浏览器也不关。
                    保留浏览器 = True
                    留浏览器 = "协议还没人同意"
                    for 行 in ("== 需要你本人确认协议（我不会代点）==",
                             "屏幕上有「同意 / 我同意 / 接受」这类按钮，或者协议、隐私政策需要确认。",
                             "这类同意只能由你本人作出，我不会替你勾选或点击。",
                             "",
                             "先看清楚是什么条款（条款名/链接会写在下一行的截图里）：",
                             "  python3 探针/cdp.py shot 探针/截图/协议.png",
                             "  控制台「画面」页也能看：python3 运行时/控制台.py",
                             "",
                             "看完你自己决定：",
                             "  · 接受 → 在对话里明确说「我同意」，我才会点那一下，并把你的原话记进日志",
                             "  · 不接受 → 直接说「不跑」，我把浏览器关掉，什么都不会点",
                             "  · 只想自己点 → 在有窗口的环境里跑 `python3 运行时/预热.py --no-headless --hold`"):
                        说(行)
                    说(f"日志: {日志}")
                    return 5
                if 状态 is 需要扫码:
                    # 登录态失效：这一支**绝不能**关浏览器，不然用户没机会扫码，
                    # 等于每试一次白排一次队（之前就是这么丢队列的）。
                    保留浏览器 = True
                    留浏览器 = "扫码还没完成"
                    for 行 in ("== 登录态失效：需要扫码 ==",
                             "浏览器留着不关。登录步骤（凭证都别贴进对话）：",
                             "  1) 面板「登录 / 扫码」→ 控制台「登录」页：二维码给另一台设备扫",
                             "  2) 只有一台手机：在同一页填手机号 + 短信验证码（人机验证用「点图」）",
                             "  3) 命令行备用：python3 运行时/扫码登录.py（PNG 只在本机看）",
                             "  登进去后**正常**关掉浏览器（别 kill -9），再重跑任务"):
                        说(行)
                    说(f"日志: {日志}")
                    return 4
                说("== 大厅已就绪，交给三月七小助手 ==")
                # PYTHONUNBUFFERED：不然 m7a 的日志会被块缓冲，界面上看着像卡死
                env = dict(os.environ, MARCH7TH_DOCKER_STARTED="true",
                           PYTHONUNBUFFERED="1",
                           MARCH7TH_BROWSER_PATH=conf["chromium"],
                           MARCH7TH_DRIVER_PATH=conf["chromedriver"],
                           **({"DISPLAY": DISPLAY} if 需要显示 else {}))
                命令 = [sys.executable, str(Path(conf["三月七目录"]) / "main.py"), tid]
                说(f"== 开始「{名}」({tid})，超时 {args.超时} 分钟 ==")
                p = subprocess.Popen(命令, cwd=conf["三月七目录"], env=env,
                                     stdout=fh, stderr=subprocess.STDOUT,
                                     start_new_session=True)
                子进程["m7a"] = p
                巡查 = 画面兜底(日志, tid, 说)
                巡查.start()
                try:
                    rc = 归一退出码(p.wait(timeout=args.超时 * 60))
                    结论 = "已中断" if rc in (130, 143) else (
                        "成功" if rc == 0 else f"失败（退出码 {rc}）")
                    说(f"== 任务 {名} 结束：{结论} ==")
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGTERM)
                    time.sleep(5)
                    if p.poll() is None:
                        os.killpg(p.pid, signal.SIGKILL)
                    说(f"== 任务 {名} 超过 {args.超时} 分钟，已强制停止 ==")
                    rc = 124
                finally:
                    巡查.收工()
            finally:
                收掉m7a()
                if 显示进程 and not 保留浏览器:
                    停止虚拟显示(显示进程)
                if 保留浏览器:
                    说(f"（{留浏览器}，浏览器没关；下次跑任务前先关掉它）")
                else:
                    停止预热(预热)
                    说("== 浏览器已关闭 ==")
            # 低功耗只可能影响识别；超时（124）、中断（130/143）是别的原因，别往画质上赖。
            if 模式 == "low" and rc not in (0, 124, 130, 143):
                说("提示：低功耗模式画质较低，可能是识别失败；切回标准模式重试。")
            说(f"日志: {日志}")
            return rc
    finally:
        try:
            锁文件.close()  # 释放 flock
        except Exception:
            pass


DISPLAY = ":99"


def 虚拟显示在跑():
    return os.path.exists("/tmp/.X11-unix/X99")


def 确保虚拟显示():
    """窗口类任务（锄大地/模拟宇宙）需要 X11；容器里没有就起一个 Xvfb。"""
    if 虚拟显示在跑():
        print(f"复用已有的虚拟显示 {DISPLAY}", flush=True)
        return None
    if not any(os.access(f"/usr/bin/{n}", os.X_OK) for n in ("Xvfb",)):
        raise 启动失败("这个任务要有窗口模式，但系统里没有 Xvfb。\n"
                       "装一下：apt-get install -y xvfb")
    p = subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", "1920x1080x24", "-nolisten", "tcp"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    for _ in range(40):
        if 虚拟显示在跑():
            print(f"已启动虚拟显示 {DISPLAY}", flush=True)
            return p
        if p.poll() is not None:
            raise 启动失败("Xvfb 启动失败，看看是不是端口/权限问题")
        time.sleep(0.25)
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except OSError:
        pass
    raise 启动失败("Xvfb 起了但没就绪")


def 停止虚拟显示(p):
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except OSError:
        pass


def 收掉m7a():
    """m7a 还活着就整组 SIGTERM，给 30 秒自己退（别硬杀，会丢 cookie）。"""
    礼貌结束(子进程.get("m7a"), "小助手")


def 礼貌结束(p, 原因):
    """先 SIGTERM 整组，等 30 秒；还不退才硬杀（并明确警告）。"""
    if not p or p.poll() is not None:
        return
    print(f"== {原因}，正在停止 ==", flush=True)
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except OSError:
        return
    for _ in range(60):
        if p.poll() is not None:
            return
        time.sleep(0.5)
    print("警告：30 秒没退，硬杀（登录态可能丢，下次要重新扫码）", flush=True)
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        pass


def 停止预热(预热):
    """SIGTERM 让它自己 d.quit() 落盘 cookie；不退再 kill 进程组。"""
    if 预热.poll() is not None:
        return
    try:
        预热.terminate()          # SIGTERM，让它自己 d.quit() 落盘 cookie
        预热.wait(timeout=30)
    except subprocess.TimeoutExpired:
        礼貌结束(预热, "预热进程没响应")


if __name__ == "__main__":
    rc = 1            # 非正常返回时状态文件不能再写「成功」
    try:
        rc = main()
    except 已停止:
        print("\n[收到终止信号] 已停止等待（浏览器会正常关掉）", file=sys.stderr)
        rc = 143
    except 启动失败 as e:
        print(f"\n[没跑起来] {e}", file=sys.stderr)
        rc = 3
    except KeyboardInterrupt:
        print("\n已中断", file=sys.stderr)
        rc = 130
    except Exception as e:                      # noqa: BLE001 —— 兜底也要把真实退出码写回状态文件
        print(f"\n[异常] {type(e).__name__}: {e}", file=sys.stderr)
        rc = 1
    finally:
        if 状态已开始:
            写状态(结束=int(time.time()), 码=rc)
    raise SystemExit(rc)

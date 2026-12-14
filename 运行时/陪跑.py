#!/usr/bin/env python3
"""陪跑：跟着一次运行看日志、做机械自愈、把处理不了的事写成求助简报。

为什么单独一个脚本：
  「AI 介入」分三层：这一层不含模型，只做确定性的事——每 N 秒读一次日志
  新增行、进程还在不在、9222 还通不通；命中已知特征就记一笔；只做白名单
  里的机械动作（Escape / 重开页面），每样最多两次；判不了的
  写一份 求助-<id>.md，交给 AI 或人按 出问题怎么办.md 处理。

  AI 不需要一直盯着：陪跑自己跑，只在需要判断时留一份简报。
  记录默认只在本机（私人/介入记录/），上传要人点、要脱敏，见 介入.py。

用法：
  python3 运行时/陪跑.py attach              # 跟着现在这次运行
  python3 运行时/陪跑.py attach --只观察      # 不动手，只记录
  python3 运行时/陪跑.py status              # 现在有没有陪跑

退出码：0 任务结束 / 2 没有在跑的任务 / 3 陪跑自己出错
"""
import argparse
import json
import re
import signal
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:                     # 直接 `python3 运行时/陪跑.py` 也能 import m7a
    sys.path.insert(0, str(HERE))

from m7a import cdp, logs, paths, procs, state  # noqa: E402

停止请求 = False

# 日志安静多久算「停滞」。差分宇宙单局可能好几分钟没输出，别设太短。
停滞秒 = 300
# 自愈动作的白名单：每个动作每次运行最多试几次。
最多自愈 = 2

# 已知特征 → 怎么归类、能不能机械自愈。
# 顺序有意义：先匹配到的说了算。
特征 = [
    (re.compile(r"未识别出任何界面|未识别.*界面"), "界面卡住", "Escape"),
    # 「未识别画面」在正常过场里也会闪一下，先只记一笔；一直重复（见「见行」）才会走到停滞求助。
    (re.compile(r"未识别画面"), "界面卡住", "等"),
    (re.compile(r"9222.*(?:占用|使用)|(?:占用|使用).*9222"), "端口占用", "等"),
    (re.compile(r"-1020|网络异常|连接已断开|重连"), "断连", "人"),
    (re.compile(r"-1034|另一个.*(?:会话|设备)|同时.*(?:登录|会话)"), "会话冲突", "人"),
    (re.compile(r"用户协议|隐私政策|实名|同意"), "待同意", "人"),
    (re.compile(r"扫码|二维码|登录态失效|请登录"), "待登录", "人"),
    (re.compile(r"Traceback|CRITICAL|FATAL"), "脚本异常", "人"),
]

ANSI = re.compile(r"\x1b\[[0-9;]*m")
行首 = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d+ \| [A-Z]+ \| ")

# 云游戏客户端断流/重连时会往页面上挂这些字（DOM，不是游戏画面）。截图里见过
# 「正在努力重连中 1/3」。日志可能还在照常刷，所以直接看页面文本。
# 注意：「网络已恢复/我知道了」是常态噪音（成功跑也会反复弹），不能当成断连。
重连字样 = ("正在努力重连", "正在重连")
_重连JS = ("(()=>{const t=document.body?document.body.innerText:'';"
          f"for(const w of {json.dumps(list(重连字样), ensure_ascii=False)})"
          "{if(t.includes(w))return w}return ''})()")


def runid(任务):
    """一次运行的稳定 id：`<开始戳>-<任务 id>`；缺字段也要给出可用名字。"""
    return f"{任务.get('开始') or 0}-{任务.get('id') or 任务.get('号') or 'task'}"


def 洗一行(line):
    """日志行去掉颜色码和「时间 | 级别 |」前缀，记录里只留人看的正文。"""
    return 行首.sub("", ANSI.sub("", line)).strip()


def 取尾部(path, n=40):
    """求助简报里的日志尾巴；只从文件尾部读，读不到给人话而不是空串。"""
    return "\n".join(logs.tail(path, lines=n, max_bytes=64 * 1024, width=4000)) \
        or "（日志读不到）"


def 进程在(pid):
    """pid 还在，而且真的是 跑任务.py（防 pid 复用）。"""
    try:
        value = int(pid)
    except (TypeError, ValueError):
        return False
    if value <= 0:
        return False
    return value in procs.pids_matching("跑任务.py")


def 读当前任务(p=None):
    """`.当前任务.json` + 进程核对；对不上就当没在跑。"""
    P = p or paths.default()
    d = state.read_object(P.task_state)
    if not d or not 进程在(d.get("pid")):
        return None
    return d


def 读退出码(P, 任务):
    """收尾时回读同一 pid 的退出码；换了任务（pid 不同）就当没拿到。"""
    d = state.read_object(P.task_state)
    if d.get("pid") == 任务.get("pid"):
        return d.get("码")
    return None


class 去重器:
    """同一症状 + 同一行只记一次。

    键沿用旧实现：`(类型, 行前 60 字)`——日志常有「同一条错在循环里刷屏」，
    不这样压会瞬间写出几百条一样的记录。
    """

    def __init__(self, 前缀长=60):
        self.前缀长 = 前缀长
        self._见过 = set()

    def 命中(self, 类型, line):
        """首次出现返回 True（该记），重复返回 False（跳过）。"""
        key = (类型, line[:self.前缀长])
        if key in self._见过:
            return False
        self._见过.add(key)
        return True

    def __len__(self):
        return len(self._见过)


class 陪跑状态:
    """采样循环里的「该不该报」判断，抽出来就能单测。

    两件事：日志停滞（只报一次，等新输出再重新计时）、
    连不上 9222（起浏览器有 90 秒宽限，之后每 10 分钟最多提一次）。
    时间一律由调用方传进来，测试不用等真时间。
    """

    def __init__(self, now, *, 停滞秒=停滞秒, 端口宽限=90.0, 端口间隔=600.0,
                 重连持续秒=60.0):
        self.停滞秒 = 停滞秒
        self.端口宽限 = 端口宽限
        self.端口间隔 = 端口间隔
        self.重连持续秒 = 重连持续秒
        self.上次有输出 = now
        self.已报停滞 = False
        self.端口静默到 = now + 端口宽限
        self.上次端口报 = float("-inf")   # 没报过：第一次过了宽限期就能报
        self.重连开始 = None
        self.已报重连 = False
        self.最近行 = []
        self.上次有行 = now
        self.重复中 = False

    def 有输出(self, now):
        """读到新行：重新开始计停滞时间。"""
        self.上次有输出 = now
        self.上次有行 = now
        self.已报停滞 = False

    def 见行(self, now, 文本):
        """读到一行日志：**新内容**才算进展。

        同一句在循环里刷屏（「未识别画面」、同一条报错）以前每行都会重置停滞计时，
        300 秒的阈值永远触发不了。现在重复内容不算输出；返回这行算不算新内容。
        """
        文本 = (文本 or "").strip()[:120]
        self.上次有行 = now
        if 文本 and 文本 in self.最近行:
            self.重复中 = True
            return False
        self.最近行.append(文本)
        self.最近行 = self.最近行[-64:]
        self.重复中 = False
        self.有输出(now)
        return True

    def 见重连(self, now, 字样):
        """页面上连续看到重连字样够久才报一次；字样消失后重新计时。

        字样是 None 表示这轮没读到页面（CDP 抖动/正在重载），不算「没看到」，
        计时不能清零，否则重连中途抖一下永远凑不满。
        """
        if 字样 is None:
            return False
        if not 字样:
            self.重连开始 = None
            self.已报重连 = False
            return False
        if self.重连开始 is None:
            self.重连开始 = now
            return False
        if self.已报重连 or now - self.重连开始 < self.重连持续秒:
            return False
        self.已报重连 = True
        return True

    def 该报停滞(self, now):
        if self.已报停滞 or now - self.上次有输出 <= self.停滞秒:
            return False
        self.已报停滞 = True
        self.上次有输出 = now
        return True

    def 该报端口(self, now):
        if now <= self.端口静默到 or now - self.上次端口报 <= self.端口间隔:
            return False
        self.上次端口报 = now
        return True


def _写文本(path, text):
    """非 JSON 的产物（md / jsonl）也走「临时文件 + replace」，写一半不破坏旧内容。"""
    target = Path(path)
    tmp = target.with_name(f".{target.name}.tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(target)
        return True
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False


def _追加一行(path, text):
    try:
        with Path(path).open("a", encoding="utf-8") as fh:
            fh.write(text + "\n")
        return True
    except OSError:
        return False


class 记录:
    """一条运行的证据：jsonl 追加、md 随时可读、状态文件给面板看。"""

    def __init__(self, 任务, 目录, 状态文件):
        self.任务 = 任务
        self.id = runid(任务)
        self.开始 = time.time()
        self.事件 = []
        self.自愈 = []
        self.需介入 = False
        self.求助 = ""
        self.目录 = Path(目录)
        self.状态文件 = Path(状态文件)
        self.目录.mkdir(parents=True, exist_ok=True)
        self.jsonl = self.目录 / f"{self.id}.jsonl"
        self.md = self.目录 / f"{self.id}.md"
        self._写状态("观察中")

    def 加(self, 类型, 说明, 动作="", 结果=""):
        e = {"时间": time.strftime("%F %T"), "类型": 类型, "说明": 说明}
        if 动作:
            e["动作"] = 动作
        if 结果:
            e["结果"] = 结果
        self.事件.append(e)
        _追加一行(self.jsonl, json.dumps(e, ensure_ascii=False))
        self._写摘要()
        # 状态文件也要跟着走，否则面板上的「事件 N 条 / 自愈 N 次」一直停在开场。
        self._写状态("需介入" if self.需介入 else "观察中")
        print(f"[{e['时间'][11:]}] {类型}：{说明}" + (f"（{动作}{结果}）" if 动作 else ""),
              flush=True)
        return e

    def 要人(self, 类型, 说明):
        self.需介入 = True
        self.求助 = str(self.目录 / f"求助-{self.id}.md")
        self.写求助(类型, 说明)
        self._写状态("需介入")
        # 时间线里单独标「求助」，不然同一症状会连着出现两条一样的。
        return self.加("求助", f"{类型}：{说明}")

    def 写求助(self, 类型, 说明):
        w = self.任务
        行 = [
            f"# 求助：{w.get('名') or '任务'} · {self.id}",
            "",
            f"- 时间：{time.strftime('%F %T')}",
            f"- 任务：{w.get('号')} {w.get('名')}",
            f"- 症状：{类型} — {说明}",
            f"- 日志：{w.get('日志')}",
            f"- 已试过：{'；'.join(self.自愈) or '无'}",
            "",
            "## 最近日志",
            "```",
            取尾部(w.get("日志"), 60),
            "```",
            "",
            "## 怎么办",
            "1. 按 出问题怎么办.md 对症状；不确定就先看截图/日志，不要猜。",
            "2. 要动手只走 `python3 运行时/操作.py <动作> --同意 \"<用户原话>\"`，",
            "   点同意/扫码/支付一律不许代点。",
            "3. 处理完把结论写回这条记录：`python3 运行时/介入.py 记 <id> \"<结论>\"`。",
        ]
        _写文本(self.求助, "\n".join(行) + "\n")

    def _写摘要(self):
        行 = [f"# 介入记录：{self.任务.get('名') or '任务'} · {self.id}", "",
              f"- 任务：{self.任务.get('号')} {self.任务.get('名')}",
              f"- 来源：{self.任务.get('来源') or '?'}",
              f"- 陪跑：{time.strftime('%F %T', time.localtime(self.开始))} 起",
              f"- 状态：{'需介入' if self.需介入 else '观察中'}",
              "", "## 时间线", ""]
        行 += [f"- {e['时间'][11:]} {e['类型']}：{e['说明']}"
               + (f"（{e.get('动作','')}{e.get('结果','')}）" if e.get("动作") else "")
               for e in self.事件]
        _写文本(self.md, "\n".join(行) + "\n")

    def _写状态(self, 状态):
        state.write_json(self.状态文件, {
            "id": self.id, "任务": self.任务.get("名"), "pid": self.任务.get("pid"),
            "开始": self.开始, "状态": 状态,
            "自愈": len(self.自愈), "事件": len(self.事件),
            "记录": str(self.md), "求助": self.求助, "更新": time.time(),
        })

    def 收尾(self, 码=None):
        # 先记「收尾」再写最终状态：加() 会把状态写成「观察中」，
        # 反过来写会把「收工」又盖回去。
        self.加("收尾", f"任务结束（退出码 {码}）" if 码 is not None else "任务结束")
        if not self.需介入:
            self._写状态("收工")
        self.写结果(码)

    def 写结果(self, 码):
        state.write_json(self.目录 / f"{self.id}.json", {
            "id": self.id,
            "任务": self.任务.get("名"),
            "号": self.任务.get("号"),
            "来源": self.任务.get("来源") or "",
            "开始": time.strftime("%F %T", time.localtime(self.开始)),
            "结束": time.strftime("%F %T"),
            "退出码": 码,
            "需介入": self.需介入,
            "自愈": self.自愈,
            "事件": self.事件,
        })


def 连页面():
    """连 9222/9223 上的页面；连不上返回 None（不是错误，下一轮再试）。"""
    try:
        return cdp.connect()
    except Exception:
        return None


def 有视频(ws):
    """页面上还有云游戏的 <video> 吗：白屏/崩掉时没有。"""
    if ws is None:
        return False
    try:
        return bool(ws.evaluate("!!document.querySelector('video')"))
    except Exception:
        return False


def 重连中(ws):
    """页面上显示的重连字样；没有是空串，读不到页面是 None（别当成「没有」）。"""
    if ws is None:
        return None
    try:
        值 = ws.evaluate(_重连JS)
    except Exception:
        return None
    return 值 if isinstance(值, str) else None


def 自愈(记录器, 动作, ws):
    """白名单里的机械动作。返回 (成功, 说明)。"""
    if 记录器.自愈.count(动作) >= 最多自愈:
        return False, "同一动作已试满"
    if 动作 == "等":
        return True, "先等它自己走"
    if 动作 == "Escape":
        # 局内（恢复的中断对局、选择/战斗界面）点画面底部没用，ESC 才退得回大世界。
        临时 = None
        try:
            if ws is None:
                临时 = 连页面()
                ws = 临时
            if ws is None:
                return False, "连不上 9222"
            ok, 原因 = ws.press_key("Escape")
            if not ok:
                return False, f"按键失败：{原因}"
            记录器.自愈.append(动作)
            return True, "按了 Escape"
        except Exception as e:
            return False, f"按键失败：{e}"
        finally:
            if 临时 is not None:
                临时.close()
    if 动作 == "重开页面":
        临时 = None
        try:
            if ws is None:
                临时 = 连页面()
                ws = 临时
            if ws is None:
                return False, "连不上 9222"
            ws.call("Page.reload", {"ignoreCache": False})
            记录器.自愈.append(动作)
            return True, "已刷新页面"
        except Exception as e:
            return False, f"刷新失败：{e}"
        finally:
            if 临时 is not None:
                临时.close()
    return False, "不认识的动作"


def _收到停止(*_):
    global 停止请求
    停止请求 = True


def _采样(记录器, 日志, 状态, 去重, args, ws, 任务):
    """跑一轮采样：读新行 → 归类/去重/自愈 → 端口/停滞检查。返回新的 ws。"""
    for line in (日志.read_new() if 日志 else []):
        状态.见行(time.time(), 洗一行(line))
        for pat, 类型, 处置 in 特征:
            if not pat.search(line):
                continue
            if not 去重.命中(类型, 洗一行(line)):
                break
            if 处置 == "人":
                # 要人自己会记一条；不要在前面再记一遍，否则同一行出现两次。
                记录器.要人(类型, 洗一行(line)[:160])
            else:
                记录器.加(类型, 洗一行(line)[:200])
                if 处置 != "等" and not args.只观察:
                    ok, 细节 = 自愈(记录器, 处置, ws)
                    记录器.加("自愈", f"{处置}：{细节}", 处置, "成功" if ok else "失败")
                    if not ok:
                        记录器.要人(类型, f"{洗一行(line)[:120]}（机械自愈没成：{细节}）")
                    if not ok and ws is not None:
                        # 连接可能已经坏了：丢掉，下一轮重连，别一直拿死连接重试。
                        ws.close()
                        ws = None
            if ws is None:
                ws = 连页面()
            break

    if ws is None:
        ws = 连页面()
    if ws is not None:
        字样 = 重连中(ws)
        if 状态.见重连(time.time(), 字样):
            记录器.要人("断连", f"云游戏页面显示「{字样}」（连续 {int(状态.重连持续秒)} 秒）")
    if ws is None and 进程在(任务.get("pid")) and 状态.该报端口(time.time()):
        记录器.加("端口", "连不上 9222，可能刚重启；继续等")

    if 状态.该报停滞(time.time()):
        now = time.time()
        if 状态.重复中 and now - 状态.上次有行 <= 状态.停滞秒:
            # 日志还在刷、只是重复同一句：不是黑屏/没动静，别刷新页面。
            记录器.要人("停滞", f"日志 {状态.停滞秒} 秒只有重复内容，没有新进展")
        elif args.只观察:
            记录器.加("停滞", f"日志 {状态.停滞秒} 秒没新行")
        elif ws and not 有视频(ws):
            # 没有 <video> 多半是断连/被送走，刷新等于把会话直接结束，交给人。
            记录器.要人("断连", "日志没动静，页面也没有 <video>（疑似断连，未刷新）")
        elif ws:
            ok, 细节 = 自愈(记录器, "重开页面", ws)
            记录器.加("自愈", f"页面黑屏但还有视频，刷新：{细节}", "重开页面", "成功" if ok else "失败")
            if not ok:
                记录器.要人("停滞", f"日志没动静，刷新也没成（{细节}）")
        else:
            记录器.加("停滞", f"日志 {状态.停滞秒} 秒没新行，先等")
            记录器.要人("停滞", f"日志 {状态.停滞秒} 秒没新行，看不出卡在哪")
    return ws


def main(argv=None, p=None):
    ap = argparse.ArgumentParser(description="跟着一次运行，记录并做机械自愈")
    sub = ap.add_subparsers(dest="动作", required=True)
    p_attach = sub.add_parser("attach", help="跟着现在这次运行")
    p_attach.add_argument("--间隔", type=int, default=20, help="采样间隔秒（默认 20）")
    p_attach.add_argument("--只观察", action="store_true", help="不做任何点击")
    sub.add_parser("status", help="现在有没有陪跑")
    args = ap.parse_args(argv)

    P = p or paths.default()
    if args.动作 == "status":
        return 说状态(P)

    任务 = 读当前任务(P)
    if not 任务:
        print("没有在跑的任务。先开始一个，再点「AI 陪跑」。")
        return 2
    记录器 = 记录(任务, P.private / "介入记录", P.companion)
    print(f"陪跑开始：{任务.get('名')}（pid {任务.get('pid')}，"
          f"{'只观察' if args.只观察 else '可机械自愈'}）", flush=True)

    signal.signal(signal.SIGTERM, _收到停止)
    signal.signal(signal.SIGINT, _收到停止)

    日志 = logs.Follower(任务["日志"]) if 任务.get("日志") else None
    if 日志 is not None:
        # 只报 attach 之后的新行：之前的日志不是这次陪跑的证据。
        日志.skip_to_end()
    状态 = 陪跑状态(time.time())
    去重 = 去重器()
    ws = None

    记录器.加("开始", f"跟着 {任务.get('名')} 跑，间隔 {args.间隔}s")

    while not 停止请求:
        if not 进程在(任务.get("pid")):
            break
        ws = _采样(记录器, 日志, 状态, 去重, args, ws, 任务)
        try:
            time.sleep(max(5, args.间隔))
        except InterruptedError:
            break

    码 = 读退出码(P, 任务)
    记录器.收尾(码)
    if ws is not None:
        ws.close()
    print("陪跑结束。记录：" + str(记录器.md))
    return 0


def 说状态(p=None):
    P = p or paths.default()
    d = state.read_object(P.companion)
    if not d:
        print("现在没有陪跑。")
        return 0
    # 收尾后状态就是「收工」；没等到收尾的，10 分钟没更新也算结束。
    多久 = time.time() - (d.get("更新") or 0)
    if d.get("状态") == "收工" or 多久 > 600:
        print(f"上次陪跑已结束（{d.get('任务')}）。记录：{d.get('记录') or ''}")
        return 0
    跑了几分钟 = max(0, int((time.time() - (d.get("开始") or time.time())) // 60))
    print(f"{d.get('状态')}：{d.get('任务')}，{跑了几分钟} 分钟，"
          f"事件 {d.get('事件')} 条，自愈 {d.get('自愈')} 次")
    if d.get("求助"):
        print("求助简报：" + d["求助"])
    print("记录：" + (d.get("记录") or ""))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as e:      # 文档承诺「3 = 陪跑自己出错」，别让堆栈直接糊给用户
        print(f"[陪跑失败] {e}", flush=True)
        raise SystemExit(3)

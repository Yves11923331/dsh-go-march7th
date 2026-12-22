#!/usr/bin/env python3
"""控制台：手机浏览器里点按钮跑任务、看日志、看游戏画面。

四个界面：
  任务  点一下就跑，能停
  日志  终端风格，按内容着色（报错红、警告黄、成功绿）
  画面  实时看游戏（CDP 截图拼成 MJPEG 推流）
  登录  二维码 / 手机号 + 短信验证码 / 人机验证点图（凭证只在本机，不进对话）

为什么是网页：Android 上的 Linux 容器都没有保证能用的图形界面，但都能开浏览器。
proot 共享 Android 网络命名空间，手机浏览器访问 127.0.0.1 就能打到这个服务。

前端在 `运行时/控制台/`（index.html / app.css / theme.js / lines.js / app.js；
日志列表和单份日志页是 logs.html / log.html / logview.js；没访问码时是
need_token.html）。启动时读一次，缺文件会直接报错并列出缺了哪几个——只拷
`控制台.py` 是起不来的。

数据路径（日志、锁、`.当前任务.json`）走 `m7a.paths`：仓库根默认按本文件位置推，
`M7A_HOME` 可以覆盖（测试和换机器用）。`「在不在跑」只认 flock`（`m7a.locks.probe`），
所以外部 / AI / 重启前起的任务，这里一样能显示、能停。

安全边界：默认只监听 127.0.0.1；所有页面、静态资源、日志、截图和接口都要访问码
（换一次 cookie）。访问码只在本机、只用于换 cookie，不回显到日志。
登录二维码只在本地控制台显示，不要把二维码贴进对话、聊天记录或发到外部。

用法:
    python3 运行时/控制台.py                 # 默认 127.0.0.1:8099
    M7A_CONSOLE_TOKEN=<码> python3 运行时/控制台.py   # 插件就这样传，码不进 argv
    python3 运行时/控制台.py --port 0 --干跑  # 随机端口（启动后会打印实际端口）
"""
import argparse
import html as html_lib
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from m7a import cdp  # noqa: E402
from m7a import config as confmod  # noqa: E402
from m7a import locks, logs, paths, procs  # noqa: E402
from m7a import state as state_mod  # noqa: E402
from m7a import tasks  # noqa: E402
from m7a import version as ver  # noqa: E402

P = paths.default()
# 表头徽标只从 插件/dsh-go-march7th/package.json 读（M7A_HOME 换仓库时跟着换）；
# 读不到就整段留空，别把 `unknown` 印成「vunknown」。
VERSION_BADGE = ver.label(P.repo)
LOG_DIR = P.logs
log_path = LOG_DIR / "控制台.log"
UI_DIR = HERE / "控制台"
ANSI = re.compile(r"\x1b\[[0-9;]*m")

state = {"running": False, "task": None, "code": None, "started": None, "proc": None}
state_lock = threading.Lock()
COOKIE_NAME = "m7a_console"
TOKEN = secrets.token_urlsafe(16)

# 前端文件：启动时全读进来，缺一个就报清楚（页面里还有 __ROWS__ 等占位符要服务端填）。
UI_FILES = ("index.html", "logs.html", "log.html", "need_token.html",
            "app.css", "theme.js", "lines.js", "app.js", "logview.js")
STATIC_TYPES = {
    "app.css": "text/css; charset=utf-8",
    "theme.js": "application/javascript; charset=utf-8",
    "lines.js": "application/javascript; charset=utf-8",
    "app.js": "application/javascript; charset=utf-8",
    "logview.js": "application/javascript; charset=utf-8",
}
ASSETS: dict[str, str] = {}


# ---------- 前端资源 ----------
def 缺失说明(name: str) -> str:
    return (f"控制台前端资源缺失：{UI_DIR / name}\n"
            f"从仓库重新取回 运行时/控制台/ 整个目录（只拷 控制台.py 不够）。")


def load_assets() -> None:
    """读取 运行时/控制台/ 下的前端文件；缺文件直接退出并列出缺哪些。"""
    missing = [name for name in UI_FILES if not (UI_DIR / name).is_file()]
    if missing:
        raise SystemExit("控制台前端资源缺失：\n  "
                         + "\n  ".join(str(UI_DIR / name) for name in missing)
                         + "\n从仓库重新取回 运行时/控制台/ 整个目录（只拷 控制台.py 不够）。")
    ASSETS.clear()
    for name in UI_FILES:
        try:
            ASSETS[name] = (UI_DIR / name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise SystemExit(f"读不了控制台前端文件 {UI_DIR / name}：{exc}") from exc


def 配置提示() -> None:
    """启动时把配置问题说清楚：控制台能开，但跑任务会失败。"""
    _cfg, missing, warnings = confmod.load_optional(paths=P)
    for warning in warnings:
        print(f"警告：本机路径.yaml {warning}", flush=True)
    if missing:
        print("警告：本机路径.yaml 有问题，跑任务会失败：" + "；".join(missing)
              + "（看日志不受影响，画面要浏览器开着）", flush=True)


# ---------- 日志 ----------
def log_files():
    """运行时/日志 下的全部日志，最新的在前。"""
    if not LOG_DIR.is_dir():
        return []
    try:
        files = list(LOG_DIR.glob("*.log"))
        return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []


def _safe_log(name):
    if not name.endswith(".log") or "/" in name or "\\" in name or name.startswith("."):
        return False
    return (LOG_DIR / name).is_file()


def 当前日志():
    """界面要看的日志：正在跑就用最新那个任务日志，否则用控制台自己的。
    以前固定读 控制台.log，可任务输出其实写在 日志/<时间>-<任务>.log，界面像卡住。"""
    # 任务日志（日志/<时间>-<任务>.log）优先；控制台自己的那份只做兜底
    最新 = logs.latest(LOG_DIR)
    if 最新 is None:
        return log_path
    with state_lock:
        running = state["running"]
    if running and Handler.dry:
        return log_path          # 干跑不产生任务日志，看自己的
    # 任务日志包含全部检查点和 m7a 输出，正常时优先显示它
    return 最新


def tail(n=300, path=None):
    path = path or 当前日志()
    try:
        # 只读文件尾部，别每次把几十 MB 拉进内存（2 秒一次）
        lines = logs.tail(path, lines=n, max_bytes=256 * 1024, width=4000)
    except OSError:
        return ""
    return ANSI.sub("", "\n".join(lines))


# ---------- 游戏画面（CDP 在 m7a/cdp.py，按 video 矩形裁剪）----------
def _连():
    return cdp.connect()


def 单帧(质量=60, 最宽=960):
    ws = _连()
    if ws is None:
        return None
    try:
        return ws.screenshot_jpeg(quality=质量, max_width=最宽)
    finally:
        ws.close()


def one_frame():
    return 单帧(质量=60, 最宽=960)


def 点击(fx, fy, 按住=0, 到=None):
    ws = _连()
    if ws is None:
        return False, "连不上浏览器（9222/9223 都没响应）"
    try:
        return ws.click_area_ratio(fx, fy, hold_ms=按住, drag_to=到)
    finally:
        ws.close()


def 按键(名称):
    ws = _连()
    if ws is None:
        return False, "连不上浏览器（9222/9223 都没响应）"
    try:
        return ws.press_key(名称)
    finally:
        ws.close()


# ---------- 登录二维码 ----------
_qr_lock = threading.Lock()


def 登录二维码():
    """导出当前登录框的二维码；没有登录框/浏览器返回 None。

    串行化：页面每 15 秒刷一次图，脚本本身最长要 15 秒找码；并发调两个只会
    互相抢浏览器，所以这里用锁排队，后来的等前一个出结果。
    """
    with _qr_lock:
        return _登录二维码()


def _登录二维码():
    try:
        out = LOG_DIR / "登录二维码.png"
        r = subprocess.run([sys.executable, str(HERE / "扫码登录.py"), "--图", str(out)],
                           capture_output=True, text=True, timeout=25)
        if r.returncode != 0:
            return None
        return out.read_bytes() if out.is_file() else None
    except Exception:
        return None


# ---------- 登录输入（实现在 运行时/登录输入.py，共用这套访问码）----------
def 登录状态():
    import 登录输入
    try:
        with 登录输入.会话() as s:
            st = s.状态()
        if st.get("logged_in"):
            try:
                import 登录态
                登录态.标记已验证("console", 最小间隔=20)
            except Exception:                         # noqa: BLE001 —— 只影响“已验证”标记
                pass
        return 200, st
    except 登录输入.无浏览器:
        return 200, {"open": False,
                     "error": "没找到运行中的浏览器：先回面板跑一次任务，让它停在「需要登录」"
                              "（退出码 4，浏览器会保留），再回来点「登录 / 扫码」。"}
    except Exception as e:  # noqa: BLE001
        return 200, {"open": False, "error": f"读登录框失败：{e}"}


def 登录动作(方法, *参数):
    import 登录输入
    try:
        with 登录输入.会话() as s:
            return 200, getattr(s, 方法)(*参数)
    except 登录输入.无浏览器:
        return 503, {"error": "没找到运行中的浏览器（游戏还没开）：先回面板跑一次任务，"
                              "让它停在「需要登录」（退出码 4），再回来点「登录 / 扫码」。"}
    except 登录输入.无登录框:
        return 409, {"error": "登录框不在了，可能已经登录"}
    except 登录输入.参数不对 as e:
        return 400, {"error": str(e)}


# ---------- 任务 ----------
def run_task(序号, dry):
    # 以锁为准：外部/AI/重启前起的任务还在跑时，别在这里再起一个（-1034）。
    if locks.probe(P.lock).running:
        return False
    task = tasks.BY_NO.get(序号)
    if task is None:
        return False
    with state_lock:
        if state["running"]:
            return False
        state.update(running=True, task=task.name, code=None,
                     started=time.time(), proc=None)
    P.ensure_runtime()
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    def worker():
        code = -1
        try:
            with open(log_path, "w", encoding="utf-8") as fh:
                cmd = ([sys.executable, "-c",
                        "import time\nfor i in range(10):\n"
                        "    print(f'模拟第 {i+1} 步', flush=True); time.sleep(1)\n"
                        "print('ERROR 模拟一条报错', flush=True)\n"
                        "print('WARNING 模拟一条警告', flush=True)\n"
                        "print('模拟完成', flush=True)\n", "干跑"]
                       if dry else
                       [sys.executable, str(HERE / "跑任务.py"), str(序号), "--来源", "web"])
                p = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT,
                                     start_new_session=True)
                with state_lock:
                    state["proc"] = p
                code = p.wait()
        except Exception as e:  # noqa: BLE001
            try:
                log_path.write_text(f"ERROR 启动失败: {e}", encoding="utf-8")
            except OSError:
                pass
        finally:
            with state_lock:
                state.update(running=False, code=code, proc=None)
    threading.Thread(target=worker, daemon=True).start()
    return True


def 外部任务信息(probe):
    """外部/AI/重启前起的任务：锁里的 pid + `.当前任务.json` 反查名字，不扫 /proc。

    pid 对不上就当状态是上一次的，别拿旧名字冒充正在跑的任务。
    """
    if probe.pid is None:
        return None
    info = state_mod.read_object(P.task_state)
    if not info or info.get("pid") != probe.pid:
        return None
    started = info.get("开始")
    return {"task": info.get("名"),
            "started": float(started) if isinstance(started, (int, float)) else None}


def stop_task():
    """停止任务：自己起的按进程组停，外部/AI 起的按锁里的 pid 停（跑任务.py 会收尾）。"""
    p = None
    for _ in range(30):
        with state_lock:
            p = state.get("proc")
            running = state["running"]
        if p or not running:
            break
        time.sleep(0.1)
    if p is not None and p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGTERM)
            return True
        except OSError:
            pass
    probe = locks.probe(P.lock)
    if not probe.running or probe.pid is None:
        return False
    try:
        os.kill(probe.pid, signal.SIGTERM)
        return True
    except OSError:
        return False


# ---------- 页面 ----------
def render_rows():
    out = []
    for t in tasks.TASKS:
        禁用 = bool(t.lock)
        no = "" if t.no is None else str(t.no)
        cls = "disabled" if 禁用 else ""
        disabled = " disabled" if 禁用 else ""
        locked = 1 if 禁用 else 0
        锁块 = ""
        if 禁用:
            锁块 = f"<div class=lock>{html_lib.escape(t.lock)}</div>"
        out.append(
            f'<li class="{cls}">'
            f'<span class="num">{no}</span>'
            f'<span><div class="tname">{html_lib.escape(t.name)}</div>'
            f'<div class="tmeta">{html_lib.escape(t.desc)} · {html_lib.escape(t.duration)}</div>'
            f'{锁块}</span>'
            f'<button class="run" data-locked="{locked}" onclick="go({no})"{disabled}>跑</button></li>')
    return "".join(out)


class Handler(BaseHTTPRequestHandler):
    dry = False

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data:; "
                         "style-src 'self' 'unsafe-inline'; "
                         "script-src 'self' 'unsafe-inline'; connect-src 'self'")
        if getattr(self, "_auth_grant", False):
            self.send_header("Set-Cookie", f"{COOKIE_NAME}={TOKEN}; Path=/; HttpOnly; SameSite=Strict")
            self._auth_grant = False
        self.end_headers()
        self.wfile.write(data)

    def _send_page(self, name, code=200, **fields):
        """取前端文件、填占位符再发；缺文件时说清楚缺哪个。"""
        body = ASSETS.get(name)
        if body is None:
            return self._send(500, 缺失说明(name), "text/plain; charset=utf-8")
        body = body.replace("__VERSION_BADGE__", html_lib.escape(VERSION_BADGE))
        for key, value in fields.items():
            body = body.replace(key, value)
        self._send(code, body, "text/html; charset=utf-8")

    def _cross_site(self):
        """只放行「同源」的浏览器请求；命令行没有 Origin，靠访问码/cookie 兜。"""
        origin = self.headers.get("Origin")
        if not origin or origin == "null":
            return False
        host = self.headers.get("Host", "")
        return origin not in (f"http://{host}", f"https://{host}")

    def _body(self):
        """登录输入用的小 JSON 体；限 4KB，防止拿这里当上传口。"""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("长度不对")
        if n <= 0 or n > 4096:
            raise ValueError("请求体为空或太大")
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def _authed(self, q=None):
        """访问码在 URL 上只用来换 cookie；之后所有页面、图片、日志和接口都认 cookie。"""
        q = q if q is not None else urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        token = q.get("t", [""])[0]
        if token and secrets.compare_digest(token, TOKEN):
            return True
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE_NAME and value and secrets.compare_digest(value, TOKEN):
                return True
        return False

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        path = url.path
        q = urllib.parse.parse_qs(url.query)
        if not self._authed(q):
            if path == "/":
                return self._send_page("need_token.html", code=403)
            return self._send(403, "需要访问码", "text/plain; charset=utf-8")
        if q.get("t", [""])[0]:
            self._auth_grant = True
        asset = path.lstrip("/")
        if asset in STATIC_TYPES:
            body = ASSETS.get(asset)
            if body is None:
                return self._send(500, 缺失说明(asset), "text/plain; charset=utf-8")
            self._send(200, body, STATIC_TYPES[asset])
        elif path == "/":
            self._send_page("index.html", __ROWS__=render_rows())
        elif path == "/logs":
            items = "".join(
                f'<li><a href="/log?f={urllib.parse.quote(x.name)}">{html_lib.escape(x.name)}</a>'
                f'<div class="tmeta">{time.strftime("%m-%d %H:%M", time.localtime(x.stat().st_mtime))}'
                f' · {x.stat().st_size // 1024} KB</div></li>'
                for x in log_files()) or '<li class="hint">还没有日志</li>'
            self._send_page("logs.html", __ITEMS__=items)
        elif path == "/log":
            name = q.get("f", [""])[0]
            if not _safe_log(name):
                return self._send(404, "{}")
            self._send_page("log.html", __NAME__=html_lib.escape(name))
        elif path == "/logtail":
            name = q.get("f", [""])[0]
            try:
                n = min(int(q.get("n", ["400"])[0] or 400), 2000)
            except ValueError:
                n = 400
            if not _safe_log(name):
                return self._send(404, "文件不存在")
            self._send(200, tail(n, LOG_DIR / name), "text/plain; charset=utf-8")
        elif path == "/qr":
            data = 登录二维码()
            if not data:
                return self._send(503, b"", "image/png")
            self._send(200, data, "image/png")
        elif path == "/login":
            code, obj = 登录状态()
            self._send(code, json.dumps(obj, ensure_ascii=False))
        elif path == "/login/shot":
            import 登录输入
            try:
                框 = None
                if all(k in q for k in ("x", "y", "w", "h")):
                    try:
                        x, y, w, h = (float(q[k][0]) for k in ("x", "y", "w", "h"))
                        缩放 = float(q.get("s", ["1"])[0] or 1)
                    except (ValueError, IndexError):
                        x = y = w = h = 0
                        缩放 = 1.0
                    if w > 0 and h > 0 and w <= 1920 and h <= 1920:
                        框 = {"x": max(0.0, x), "y": max(0.0, y), "w": w, "h": h}
                with 登录输入.会话() as 会话:
                    data, _w, _h = 会话.截图(框, scale=缩放) if 框 else 会话.截图()
                self._send(200, data, "image/png")
            except Exception:  # noqa: BLE001
                self._send(503, b"", "image/png")
        elif path == "/frame":
            self._stream(q)
        elif path == "/frame.jpg":
            data = one_frame()
            if not data:
                return self._send(503, b"", "image/jpeg")
            self._send(200, data, "image/jpeg")
        elif path == "/status":
            self._status()
        else:
            self._send(404, "{}")

    def _status(self):
        """在不在跑只认 flock：外部/AI/重启前起的任务也要显示出来。"""
        with state_lock:
            s = dict(state)
            s.pop("proc", None)
        own = bool(s["running"])
        probe = locks.probe(P.lock)
        s["running"] = own or probe.running
        s["external"] = probe.running and not own
        s["elapsed"] = time.time() - s["started"] if s["started"] else 0
        s["log"] = tail()
        if s["external"]:
            info = 外部任务信息(probe)
            s["task"] = info["task"] if info else None
            s["elapsed"] = time.time() - info["started"] if info and info["started"] else 0
        code = s["code"]
        if code == 0:
            verdict = "成功"
        elif code in (-15, 130, 143):
            verdict = "被停止"
        elif code is not None:
            verdict = f"失败（退出码 {code}）"
        else:
            verdict = ""
        s["verdict"] = verdict
        self._send(200, json.dumps(s, ensure_ascii=False))

    def _stream(self, q=None):
        """MJPEG：浏览器当视频渲染，比 img 定时刷新顺滑。

        `?w=` 控制帧宽（480~1600，默认 960）：手机取小省流量，桌面/全屏取大更清楚。
        """
        try:
            帧宽 = int((q or {}).get("w", ["960"])[0])
        except (TypeError, ValueError):
            帧宽 = 960
        帧宽 = max(480, min(1600, 帧宽))
        ws = cdp.connect()
        if not ws:
            return self._send(503, "游戏没开", "text/plain; charset=utf-8")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while True:
                data = ws.screenshot_jpeg(quality=55, max_width=帧宽)
                if data is None:      # 连接断了，重新连一次
                    try:
                        ws.close()
                    except Exception:
                        pass
                    ws = cdp.connect()
                    if not ws:
                        break
                    time.sleep(1)     # 别在失败时紧循环重连 CDP
                    continue
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n")
                self.wfile.write(f"Content-Length: {len(data)}\r\n\r\n".encode())
                self.wfile.write(data)
                self.wfile.write(b"\r\n")
                time.sleep(0.45)      # ≈2fps，够看动态，又不至于把 CPU 吃满
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            try:
                ws.close()
            except Exception:
                pass

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(url.query)
        if self._cross_site():
            return self._send(403, '{"error":"跨站请求被拒"}')
        if not self._authed(q):
            return self._send(403, '{"error":"需要访问码"}')
        if q.get("t", [""])[0]:
            self._auth_grant = True
        if url.path == "/screen/click":
            try:
                body = self._body()
                fx, fy = float(body.get("fx")), float(body.get("fy"))
                按住 = int(float(body.get("hold") or 0))
                到 = None
                if body.get("toFx") is not None and body.get("toFy") is not None:
                    到 = (float(body["toFx"]), float(body["toFy"]))
            except (ValueError, TypeError, AttributeError):
                return self._send(400, '{"error":"坐标不对"}')
            ok, 原因 = 点击(fx, fy, 按住=按住, 到=到)
            if not ok:
                print(f"[画面点击] 没生效：{原因}", flush=True)
            return self._send(200 if ok else 409, json.dumps(
                {"ok": ok, "error": "" if ok else 原因}, ensure_ascii=False))
        if url.path == "/screen/key":
            try:
                body = self._body()
                键 = str(body.get("key") or "")
            except (ValueError, TypeError):
                return self._send(400, '{"error":"请求体不对"}')
            ok, 原因 = 按键(键)
            if not ok:
                print(f"[画面按键] 没生效：{原因}", flush=True)
            return self._send(200 if ok else 409, json.dumps(
                {"ok": ok, "error": "" if ok else 原因}, ensure_ascii=False))
        if url.path in ("/login/fill", "/login/click", "/login/tap",
                        "/login/agree", "/login/cap"):
            try:
                body = self._body()
            except (ValueError, TypeError):
                return self._send(400, '{"error":"请求体不对"}')
            try:
                if url.path == "/login/fill":
                    code, obj = 登录动作("填", body.get("i"), body.get("v"))
                elif url.path == "/login/click":
                    code, obj = 登录动作("点", body.get("i"))
                elif url.path == "/login/agree":
                    code, obj = 登录动作("设协议", body.get("checked"))
                elif url.path == "/login/cap":
                    code, obj = 登录动作("验证码动作", body.get("k"))
                else:
                    code, obj = 登录动作("点坐标", body.get("x"), body.get("y"))
            except (ValueError, TypeError):
                return self._send(400, '{"error":"参数不对"}')
            return self._send(code, json.dumps(obj, ensure_ascii=False))
        if url.path == "/stop":
            ok = stop_task()
            return self._send(200, json.dumps(
                {"ok": ok, "msg": "已请求停止" if ok else "没有在跑的任务"}, ensure_ascii=False))
        if url.path != "/run":
            return self._send(404, "{}")
        try:
            n = int(q.get("n", ["0"])[0])
        except ValueError:
            return self._send(400, '{"error":"序号不对"}')
        t = tasks.BY_NO.get(n)
        if not t:
            return self._send(400, '{"error":"没有这个序号"}')
        if t.lock:
            return self._send(409, json.dumps({"error": t.lock}, ensure_ascii=False))
        ok = run_task(n, self.dry)
        self._send(200 if ok else 409, json.dumps(
            {"ok": ok, "task": t.name, "error": "" if ok else "已经有一个在跑"},
            ensure_ascii=False))


def main() -> int:
    global TOKEN
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8099,
                    help="监听端口，默认 8099；传 0 让系统分配（启动后打印实际端口）")
    ap.add_argument("--token", default=os.environ.get("M7A_CONSOLE_TOKEN", ""),
                    help="访问码；默认读环境变量 M7A_CONSOLE_TOKEN（插件用 env 传，避免进 argv），手动启动留空自动生成")
    ap.add_argument("--干跑", action="store_true", help="不真跑游戏，只验证界面和轮询")
    args = ap.parse_args()

    load_assets()
    if args.token:
        TOKEN = args.token
    Handler.dry = args.干跑
    配置提示()

    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("警告：控制台不在回环地址上，能访问这个端口的人可能看到任务、日志和游戏画面；"
              "访问码是唯一凭据。", flush=True)
    if (args.port and args.host in ("127.0.0.1", "localhost", "0.0.0.0")
            and not procs.port_free(args.port, args.host)):
        print(f"端口 {args.port} 已被占用：可能已经有一个控制台在跑（先关掉），"
              f"或者换个 --port。", file=sys.stderr, flush=True)
        return 1
    try:
        server = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        print(f"控制台起不来：绑定 {args.host}:{args.port} 失败（{e}）。"
              f"换个 --port，或先关掉占用的进程。", file=sys.stderr, flush=True)
        return 1
    port = server.server_address[1]

    shown = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    if args.token:
        # 插件自己会复制完整地址；不要把访问码写进 runs/console.log
        print(f"控制台：http://{shown}:{port}/（访问码由启动方提供）", flush=True)
    else:
        print(f"控制台：http://{shown}:{port}/?t={TOKEN}", flush=True)

    def 收到终止信号(*_args):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, 收到终止信号)
    try:
        server.serve_forever()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""控制台：手机浏览器里点按钮跑任务、看日志、看游戏画面。

四个界面：
  任务  点一下就跑，能停
  日志  终端风格，按内容着色（报错红、警告黄、成功绿）
  画面  实时看游戏（CDP 截图拼成 MJPEG 推流）
  登录  二维码 / 手机号 + 短信验证码 / 人机验证点图（凭证只在本机，不进对话）

为什么是网页：Android 上的 Linux 容器都没有保证能用的图形界面，但都能开浏览器。
proot 共享 Android 网络命名空间，手机浏览器访问 127.0.0.1 就能打到这个服务。

安全边界：默认只监听 127.0.0.1；所有页面、日志、截图和接口都要访问码（换一次 cookie）。
登录二维码只在本地控制台显示，不要把二维码贴进对话、聊天记录或发到外部。

用法:
    python3 运行时/控制台.py                 # 默认 127.0.0.1:8099
    python3 运行时/控制台.py --干跑           # 不真跑游戏，只验证界面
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
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import 任务表 as 表  # noqa: E402
import 画面 as scr  # noqa: E402

LOG_DIR = HERE / "日志"
log_path = LOG_DIR / "控制台.log"
ANSI = re.compile(r"\x1b\[[0-9;]*m")

state = {"running": False, "task": None, "code": None, "started": None, "proc": None}
state_lock = threading.Lock()
COOKIE_NAME = "m7a_console"
TOKEN = secrets.token_urlsafe(16)
CDP_PORTS = (9222, 9223)


# ---------- 日志 ----------
def log_files():
    if not LOG_DIR.is_dir():
        return []
    return sorted(LOG_DIR.glob("*.log"), key=lambda p: p.stat().st_mtime, reverse=True)


def _safe_log(name):
    if not name.endswith(".log") or "/" in name or "\\" in name or name.startswith("."):
        return False
    return (LOG_DIR / name).is_file()


def 当前日志():
    """界面要看的日志：正在跑就用最新那个任务日志，否则用控制台自己的。
    以前固定读 控制台.log，可任务输出其实写在 日志/<时间>-<任务>.log，界面像卡住。"""
    # 任务日志（日志/<时间>-<任务>.log）优先；控制台自己的那份只做兜底
    任务日志 = [f for f in log_files() if f.name != log_path.name]
    if not 任务日志:
        return log_path
    最新 = 任务日志[0]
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
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 256 * 1024))
            raw = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    lines = [ANSI.sub("", x).rstrip() for x in raw.splitlines()]
    return "\n".join(lines[-n:])


# ---------- 游戏画面（实现在 运行时/画面.py，按 video 矩形裁剪）----------
def one_frame():
    return scr.单帧(质量=60, 最宽=960)


# ---------- 任务 ----------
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
        r = subprocess.run([sys.executable, str(HERE / "扫码登录.py")],
                           capture_output=True, text=True, timeout=25)
        if r.returncode != 0:
            return None
        p = LOG_DIR / "登录二维码.png"
        return p.read_bytes() if p.is_file() else None
    except Exception:
        return None


# ---------- 登录输入（实现在 运行时/登录输入.py，共用这套访问码）----------
def 登录状态():
    import 登录输入
    try:
        with 登录输入.会话() as s:
            return 200, s.状态()
    except 登录输入.无浏览器:
        return 200, {"open": False,
                     "error": "没找到运行中的浏览器：先回面板跑一次任务，让它停在「需要登录」"
                              "（退出码 4，浏览器会保留），再回来点「登录 / 扫码」。"}
    except 登录输入.无登录框:
        return 200, {"open": False,
                     "hint": "没检测到登录框：可能已经登录，也可能游戏还没打开。"
                             "刚登录成功的话：先回面板「维护 → 关云游戏浏览器」正常退出"
                             "（让 cookie 落盘），再跑任务；浏览器开着会按分钟计费。"}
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


def run_task(序号, dry):
    with state_lock:
        if state["running"]:
            return False
        state.update(running=True, task=表.按号[序号]["名"], code=None,
                     started=time.time(), proc=None)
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


def 有外部任务():
    """跑任务.py 的文件锁被占用 → 有任务在跑（可能不是这个页面启动的，比如重启过）。"""
    import fcntl
    lock = HERE / ".运行锁"
    try:
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def 外部任务信息():
    """从锁文件里的 pid 反查正在跑的任务（重启过控制台也能显示）。"""
    try:
        pid = (HERE / ".运行锁").read_text(encoding="utf-8").strip()
        argv = [x.decode("utf-8", "replace") for x in
                Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0") if x]
    except (OSError, ValueError):
        return None
    if not any("跑任务.py" in a for a in argv):
        return None
    参数 = argv[-1] if argv else ""
    定位 = 表.定位(参数)
    名 = 定位[0] if 定位 else 参数
    try:
        started = float(Path(f"/proc/{pid}").stat().st_mtime)
    except OSError:
        started = None
    return {"task": 名, "started": started}


def stop_task():
    # 刚点「跑」的头几百毫秒里 proc 还没赋值，等一下别直接说「没有在跑」
    for _ in range(30):
        with state_lock:
            p = state.get("proc")
            running = state["running"]
        if p or not running:
            break
        time.sleep(0.1)
    if not p or p.poll() is not None:
        return False
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except OSError:
        return False
    return True


# ---------- 页面 ----------
STYLE = """<style>
:root{
  --bg:#0b0e14;--panel:#12161f;--fg:#e6e9ef;--muted:#7d8590;
  --line:#1e2430;--accent:#4c8dff;--accent-fg:#fff;
  --err:#ff6b6b;--warn:#e3b341;--ok:#3fb950;--info:#58a6ff;--term:#080a0f;
}
html[data-theme="light"]{
  --bg:#f7f8fa;--panel:#fff;--fg:#1f2328;--muted:#6e7781;
  --line:#e4e7ec;--accent:#0969da;--accent-fg:#fff;
  --err:#cf222e;--warn:#9a6700;--ok:#1a7f37;--info:#0969da;--term:#fbfcfd;
}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--fg);
  font:15px/1.5 -apple-system,system-ui,"PingFang SC",sans-serif;
  -webkit-font-smoothing:antialiased;display:flex;flex-direction:column}
header{display:flex;align-items:center;gap:8px;padding:10px 14px 0}
h1{font-size:15px;font-weight:600;margin:0;flex:1;letter-spacing:.2px}
.muted{color:var(--muted)}
.iconbtn{background:none;border:0;color:var(--muted);font-size:15px;padding:6px;
  border-radius:8px;cursor:pointer}
.iconbtn:active{background:var(--line)}
nav{display:flex;gap:2px;padding:8px 10px 0}
nav button{flex:1;background:none;border:0;color:var(--muted);font:14px/1 inherit;
  padding:9px 0;border-radius:9px;cursor:pointer}
nav button.on{color:var(--fg);background:var(--panel);font-weight:600;
  box-shadow:0 0 0 1px var(--line)}
#pulse{display:none;align-items:center;gap:8px;margin:8px 10px 0;padding:8px 12px;
  border-radius:9px;background:color-mix(in srgb,var(--accent) 14%,transparent);
  color:var(--fg);font-size:13px;border:1px solid color-mix(in srgb,var(--accent) 35%,transparent)}
#pulse.on{display:flex}
#pulse .b{width:8px;height:8px;border-radius:50%;background:var(--accent);
  animation:blink 1.4s ease-in-out infinite;flex:none}
@keyframes blink{0%,100%{opacity:1}50%{opacity:.25}}
#pulse b{font-weight:600}
#pulse span{color:var(--muted)}
main{flex:1;min-height:0;display:flex;flex-direction:column;padding:10px}
.view{display:none;flex:1;min-height:0;flex-direction:column}
.view.on{display:flex}
#bar{font-size:13px;color:var(--muted);padding:2px 2px 8px;display:flex;
  align-items:center;gap:8px}
#bar b{color:var(--fg);font-weight:600}
#stop{margin-left:auto;background:var(--err);color:#fff;border:0;border-radius:7px;
  padding:5px 12px;font:12px/1 inherit;cursor:pointer}
#stop[hidden]{display:none}
ul.tasks{list-style:none;margin:0;padding:0;overflow:auto;flex:1;-webkit-overflow-scrolling:touch}
ul.tasks li{display:flex;align-items:center;gap:10px;padding:11px 2px;
  border-bottom:1px solid var(--line)}
ul.tasks li:last-child{border-bottom:0}
.num{color:var(--muted);font-variant-numeric:tabular-nums;font-size:13px;width:18px;flex:none}
.tname{font-weight:500}
.tmeta{color:var(--muted);font-size:12px;margin-top:1px}
.lock{color:var(--warn);font-size:12px;margin-top:2px}
li.disabled .tname,li.disabled .tmeta{color:var(--muted);opacity:.6}
.run{margin-left:auto;flex:none;background:var(--panel);color:var(--fg);border:1px solid var(--line);
  border-radius:9px;padding:8px 14px;font:14px/1 inherit;cursor:pointer}
.run:active{background:var(--line)}
.run:disabled{opacity:.4}
#term{flex:1;overflow:auto;margin:0;padding:10px;border-radius:10px;background:var(--term);
  border:1px solid var(--line);font:12px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace;
  white-space:pre-wrap;word-break:break-all;-webkit-overflow-scrolling:touch}
#term div{min-height:1.55em}
.err{color:var(--err)}.warn{color:var(--warn)}.ok{color:var(--ok)}
.info{color:var(--info)}.dim{color:var(--muted)}
#v-view{align-items:center}
#v-view .view-title{font-size:13px;color:var(--muted);padding:2px 2px 8px}
#screen{position:relative;width:100%;max-width:1000px;aspect-ratio:16/9;
  max-height:max(200px,calc(100vh - 230px));background:var(--term);border:1px solid var(--line);
  border-radius:12px;overflow:hidden;line-height:0;display:grid;place-items:center;
  margin:0 auto;box-shadow:0 10px 30px rgba(0,0,0,.16)}
#screen img{width:100%;height:100%;object-fit:contain;display:block}
#screen .hint{line-height:1.5;color:var(--muted)}

.vkeys{display:flex;gap:6px;margin-top:8px}
.vkey{flex:1;height:34px;border-radius:9px;border:1px solid var(--line);
  background:color-mix(in srgb,var(--fg) 3%,transparent);
  color:var(--muted);font:12px/1 ui-monospace,SFMono-Regular,Menlo,monospace;
  letter-spacing:.05em;cursor:pointer;
  transition:background .15s,color .15s,transform .1s}
.vkey:active,.vkey.hit{background:color-mix(in srgb,var(--accent) 18%,var(--panel));
  color:var(--fg);border-color:color-mix(in srgb,var(--accent) 40%,var(--line));
  transform:scale(.96)}
#vcap{font-size:12px;color:var(--muted);padding:8px 2px;display:flex;gap:6px;
  align-items:center;justify-content:center}
.vbar{display:flex;gap:10px;align-items:center;justify-content:center;
  padding:0 2px 8px;flex-wrap:wrap}
.vact{border:1px solid var(--line);background:color-mix(in srgb,var(--fg) 4%,var(--panel));
  color:var(--fg);border-radius:999px;padding:8px 16px;font:13px/1 inherit;cursor:pointer;
  transition:background .15s,border-color .15s,color .15s}
.vact.on{background:color-mix(in srgb,var(--warn) 18%,var(--panel));
  border-color:color-mix(in srgb,var(--warn) 55%,var(--line));color:var(--warn);font-weight:600}
#screen.act{cursor:crosshair;border-color:color-mix(in srgb,var(--warn) 60%,var(--line));
  box-shadow:0 0 0 3px color-mix(in srgb,var(--warn) 18%,transparent)}
.ripple{position:absolute;width:26px;height:26px;margin:-13px 0 0 -13px;border-radius:50%;
  border:2px solid var(--warn);pointer-events:none;animation:rip .6s ease-out forwards}
@keyframes rip{from{opacity:.9;transform:scale(.4)}to{opacity:0;transform:scale(1.6)}}
@media (min-width:640px){
  #screen{max-height:max(240px,calc(100vh - 210px))}
}
.dot{width:6px;height:6px;border-radius:50%;background:var(--ok);display:inline-block}
.hint{color:var(--muted);font-size:13px;text-align:center;padding:20px}
.small{font-size:12px}
[hidden]{display:none!important}

/* —— 登录页：卡片式 —— */
#v-login{gap:10px;overflow:hidden}
#v-login .lscroll{flex:1;min-height:0;overflow-y:auto;-webkit-overflow-scrolling:touch;
  display:flex;flex-direction:column;gap:10px;padding:2px 2px 10px}
.lhero{display:flex;align-items:center;gap:12px;padding:14px;border-radius:16px;
  border:1px solid color-mix(in srgb,var(--accent) 26%,var(--line));
  background:radial-gradient(140% 160% at 0% 0%,
    color-mix(in srgb,var(--accent) 18%,transparent),transparent 62%),var(--panel);
  box-shadow:0 1px 2px rgba(0,0,0,.05)}
.lavatar{width:42px;height:42px;flex:none;border-radius:13px;display:grid;place-items:center;
  color:#fff;background:linear-gradient(140deg,var(--accent),
    color-mix(in srgb,var(--accent) 50%,#8b5cf6));
  box-shadow:0 6px 16px color-mix(in srgb,var(--accent) 38%,transparent)}
.lavatar svg{width:23px;height:23px;display:block}
.lhead{min-width:0;flex:1}
.lhead b{display:block;font-size:15px;letter-spacing:.2px}
#lstate{font-size:12.5px;color:var(--muted);margin-top:3px;line-height:1.45;
  display:flex;align-items:flex-start;gap:6px}
#lstate::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--muted);
  flex:none;margin-top:6px;transition:background .2s,box-shadow .2s}
#lstate[data-state="ready"]::before{background:var(--ok);
  box-shadow:0 0 0 3px color-mix(in srgb,var(--ok) 22%,transparent)}

.lcard{border:1px solid var(--line);border-radius:16px;background:var(--panel);
  padding:14px;display:flex;flex-direction:column;gap:10px}
.lcardhead{display:flex;align-items:center;gap:8px;min-width:0}
.lnum{width:20px;height:20px;flex:none;border-radius:7px;display:grid;place-items:center;
  font:600 11px/1 ui-monospace,SFMono-Regular,monospace;color:var(--accent);
  background:color-mix(in srgb,var(--accent) 13%,transparent);
  border:1px solid color-mix(in srgb,var(--accent) 28%,transparent)}
.lcardtitle{font-weight:600;font-size:14px;flex:1;min-width:0}
.ltag{flex:none;font-size:11px;color:var(--muted);border:1px solid var(--line);
  border-radius:999px;padding:2px 8px;white-space:nowrap}
.lsub{font-size:12px;color:var(--muted);line-height:1.55}
.lsub.center{text-align:center}
.lrow{display:flex;gap:8px;flex-wrap:wrap;align-items:center}

.qrbtn,.chip{appearance:none;-webkit-appearance:none;border:1px solid var(--line);
  background:color-mix(in srgb,var(--fg) 3.5%,var(--panel));
  color:var(--fg);border-radius:11px;padding:11px 15px;font:13px/1.1 inherit;
  cursor:pointer;transition:background .15s,border-color .15s,transform .06s,filter .15s}
.qrbtn:active,.chip:active{background:var(--line);transform:scale(.985)}
.qrbtn:focus-visible,.chip:focus-visible,.finput:focus-visible,
  #tapimg:focus-visible{outline:2px solid color-mix(in srgb,var(--accent) 60%,transparent);
  outline-offset:2px}
.qrbtn.primary{flex:1;min-width:150px;border-color:transparent;background:var(--accent);
  color:var(--accent-fg);font-weight:600;
  box-shadow:0 8px 18px color-mix(in srgb,var(--accent) 30%,transparent)}
.qrbtn.primary:active{background:var(--accent);filter:brightness(.93);transform:scale(.985)}

#lfields{display:flex;flex-direction:column;gap:9px}
.fld{display:grid;grid-template-columns:1fr auto;gap:6px 8px;align-items:center}
.flabel{grid-column:1/-1;font-size:11.5px;color:var(--muted);overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap;letter-spacing:.2px}
.finput{grid-column:1;width:100%;min-width:0;height:44px;background:var(--bg);color:var(--fg);
  border:1px solid var(--line);border-radius:11px;padding:0 12px;
  font:14px/1.2 ui-monospace,SFMono-Regular,monospace;
  transition:border-color .15s,box-shadow .15s}
.finput::placeholder{color:var(--muted);opacity:.7}
.finput:focus{outline:none;border-color:color-mix(in srgb,var(--accent) 70%,transparent);
  box-shadow:0 0 0 3px color-mix(in srgb,var(--accent) 16%,transparent)}
.fld .chip{grid-column:2;height:44px;padding:0 14px;display:flex;align-items:center}
#lbtnrow{display:flex;flex-wrap:wrap;gap:8px}
#lbtnrow .chip{flex:1;min-width:120px}
#lbtnrow:empty{display:none}
#lfields:empty::before{content:"检测到登录框后，这里会出现输入框";
  font-size:12px;color:var(--muted);padding:2px 0}

#qrwrap{display:flex;flex-direction:column;gap:9px;align-items:center;padding-top:2px}
.lqrbox{width:min(300px,100%);background:#fff;border-radius:18px;padding:12px;
  box-shadow:0 12px 30px rgba(0,0,0,.18),0 0 0 1px rgba(0,0,0,.04)}
#qrimg{width:100%;display:block;border-radius:8px;image-rendering:pixelated}
#qrtxt{font-size:12px;color:var(--muted);text-align:center;line-height:1.5}

#tapwrap{display:flex;flex-direction:column;gap:8px}
#tapimg{width:100%;display:block;border-radius:12px;border:1px solid var(--line);
  touch-action:manipulation;background:var(--term)}

#lmsg{flex:none;margin-top:2px;font-size:12.5px;color:var(--muted);text-align:center;
  padding:9px 12px;border-radius:11px;
  background:color-mix(in srgb,var(--accent) 8%,var(--panel));
  border:1px solid color-mix(in srgb,var(--accent) 16%,var(--line))}
#lmsg:empty{display:none}
#lmsg.ok{background:color-mix(in srgb,var(--ok) 10%,var(--panel));
  border-color:color-mix(in srgb,var(--ok) 26%,var(--line));color:var(--ok)}
#lmsg.warn{background:color-mix(in srgb,var(--warn) 10%,var(--panel));
  border-color:color-mix(in srgb,var(--warn) 26%,var(--line));color:var(--warn)}
#lmsg.err{background:color-mix(in srgb,var(--err) 10%,var(--panel));
  border-color:color-mix(in srgb,var(--err) 26%,var(--line));color:var(--err)}

/* —— 登录页：页签与操作 —— */
.ltabs{display:flex;gap:4px;padding:3px;border-radius:12px;border:1px solid var(--line);
  background:color-mix(in srgb,var(--fg) 5%,var(--panel))}
.ltab{flex:1;border:0;background:none;color:var(--muted);font:13px/1 inherit;
  padding:10px 0;border-radius:9px;cursor:pointer;transition:background .15s,color .15s}
.ltab.on{background:var(--panel);color:var(--fg);font-weight:600;
  box-shadow:0 1px 2px rgba(0,0,0,.14)}
.lreload{flex:none;width:34px;height:34px;border-radius:10px;border:1px solid var(--line);
  background:color-mix(in srgb,var(--fg) 4%,var(--panel));color:var(--muted);
  font:15px/1 inherit;cursor:pointer}
.lreload:active{background:var(--line)}
.lsep{height:1px;background:var(--line);margin:2px 0}
.lcenter{justify-content:center}
#taptip{text-align:center;margin-top:6px}
@media (min-width:640px){
  #v-login .lhero,#v-login .ltabs,#v-login .lscroll,#v-login #lmsg{width:100%;
    max-width:720px;margin-left:auto;margin-right:auto}
}
@media (max-height:560px) and (min-width:640px){
  #v-login .lhero{padding:10px 12px}
  #v-login .lscroll{gap:8px}
  .lcard{padding:12px}
  .lqrbox{width:min(220px,100%)}
}
ul.files{list-style:none;margin:0;padding:0;overflow:auto;flex:1}
ul.files li{padding:12px 2px;border-bottom:1px solid var(--line)}
ul.files a{color:var(--fg);text-decoration:none;font-weight:500}
</style>"""

COLORIZE = """
const P=[
 [/ERROR|错误|失败|Exception|Traceback|❌|没跑起来/i,'err'],
 [/WARNING|警告|超时|重试|⚠/,'warn'],
 [/已领取|完成|成功|就绪|正常|OK\\b/i,'ok'],
 [/当前界面|切换到|进入云游戏|排队|开始/,'info'],
];
function paint(line){
  for(const [re,cls] of P) if(re.test(line)) return cls;
  return '';
}
"""

PAGE = """<!doctype html><html lang="zh" data-theme="dark"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>dsh-go-march7th</title>__STYLE__
<header>
  <h1>dsh-go-march7th</h1>
  <button class="iconbtn" onclick="toggleTheme()" id="themeBtn" title="切换主题">◐</button>
</header>
<nav>
  <button class="on" data-view="tasks" onclick="show('tasks')">任务</button>
  <button data-view="logs" onclick="show('logs')">日志</button>
  <button data-view="view" onclick="show('view')">画面</button>
  <button data-view="login" onclick="show('login')">登录</button>
</nav>
<div id="pulse"><span class="b"></span><b id="pulseName">任务</b>
<span id="pulseTime">运行中</span>
<button id="stop" onclick="stopIt()">停止</button></div>
<main>
  <section class="view on" id="v-tasks">
    <div id="bar">加载中…</div>
    <ul class="tasks">__ROWS__</ul>
  </section>
  <section class="view" id="v-logs">
    <div id="bar2" class="muted" style="font-size:12px">每 2 秒刷新</div>
    <pre id="term"></pre>
  </section>
  <section class="view" id="v-view">
    <div class="vbar">
      <button id="actBtn" class="vact" onclick="toggleAct()" aria-pressed="false">主动介入</button>
      <span id="actTip" class="muted small">关：只看画面；开：点/按/拖画面 = 操作游戏</span>
    </div>
    <div id="screen"><div class="hint" id="vhint">连接游戏画面…</div></div>
    <div class="vkeys" id="vkeys">
      <button class="vkey" data-key="Escape">ESC</button>
      <button class="vkey" data-key="Enter">回车</button>
      <button class="vkey" data-key="Space">空格</button>
      <button class="vkey" data-key="F">F</button>
    </div>
    <div id="vcap"><span class="dot"></span><span id="vcaptxt">实时画面 · 约 2 帧/秒 · 长按=按住，拖动=拖</span></div>
  </section>
  <section class="view" id="v-login">
    <div class="lhero">
      <span class="lavatar" aria-hidden="true">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"
          stroke-linecap="round" stroke-linejoin="round">
          <path d="M7.5 7.5h9a4.5 4.5 0 0 1 4.45 5.17l-.5 2.9a2.1 2.1 0 0 1-3.7 1.03L15.4 15H8.6l-1.35 1.6a2.1 2.1 0 0 1-3.7-1.03l-.5-2.9A4.5 4.5 0 0 1 7.5 7.5Z"/>
          <path d="M7 10.5v3M5.5 12h3"/><path d="M15.5 11h.01M17.5 14h.01"/>
        </svg>
      </span>
      <span class="lhead"><b>登录米哈游云游戏</b>
        <span id="lstate">正在读登录框…</span></span>
      <button class="lreload" onclick="pollLogin()" title="重新检测登录框" aria-label="重新检测">⟳</button>
    </div>
    <div class="ltabs" role="tablist">
      <button class="ltab on" data-tab="qr" onclick="switchTab('qr')">扫码登录</button>
      <button class="ltab" data-tab="phone" onclick="switchTab('phone')">手机号 / 点图</button>
    </div>
    <div class="lscroll">
      <div class="lcard" id="tab-qr">
        <div class="lcardhead"><span class="lnum">1</span><span class="lcardtitle">扫码登录</span>
          <span class="ltag">推荐 · 另一台设备</span></div>
        <div class="lsub">用另一台设备的米游社 App 扫；二维码只在本机显示，别贴进对话。</div>
        <div class="lrow" id="lqrbar"><button class="qrbtn primary" onclick="loadQr()">显示登录二维码</button></div>
        <div id="qrwrap" hidden>
          <div class="lqrbox"><img id="qrimg" alt="登录二维码"></div>
          <div id="qrtxt">登录成功后自动收起</div>
          <div class="lrow lcenter">
            <button class="qrbtn" onclick="refreshQr(true)">换一张</button>
            <button class="qrbtn" onclick="hideQr('已收起二维码。')">收起</button>
          </div>
        </div>
      </div>
      <div class="lcard" id="tab-phone" hidden>
        <div class="lcardhead"><span class="lnum">2</span><span class="lcardtitle">手机号 + 短信验证码</span>
          <span class="ltag">只有一台设备</span></div>
        <div class="lsub">填号码 → 获取验证码 → 点「登录」。内容不回显、不进对话。</div>
        <div id="lfields"></div>
        <div id="lbtnrow"></div>
        <div class="lsep"></div>
        <div class="lcardhead"><span class="lnum">3</span><span class="lcardtitle">人机验证点图</span></div>
        <div class="lsub">人看人点，不做识别；点完会自动刷新一次看结果。</div>
        <div class="lrow" id="ltapbar">
          <button class="qrbtn" onclick="toggleTap()">打开点图</button>
          <button class="qrbtn" onclick="toggleTap(true)">刷新</button>
        </div>
        <div id="tapwrap" hidden><img id="tapimg" alt="登录页">
          <div class="lsub" id="taptip">点图里的位置 = 点页面那个位置</div></div>
      </div>
    </div>
    <div id="lmsg"></div>
  </section>
</main>
<script>
__COLORIZE__
// 访问码只用于换 cookie，换完从地址栏抹掉，避免被书签/截图带出去。
(()=>{const u=new URL(location.href); if(u.searchParams.has('t')){u.searchParams.delete('t'); history.replaceState(null,'',u.pathname+u.hash);}})();

// —— 主题 ——
function applyTheme(t){
  document.documentElement.dataset.theme=t;
  localStorage.setItem('theme',t);
}
document.documentElement.dataset.theme=new URLSearchParams(location.search).get('theme')
  || localStorage.getItem('theme')
  || (matchMedia('(prefers-color-scheme: light)').matches?'light':'dark');
function toggleTheme(){
  applyTheme(document.documentElement.dataset.theme==='dark'?'light':'dark');
}

// —— 视图切换 ——
let cur='tasks';
let screenImg=null;
function stopScreen(){
  if(screenImg){ screenImg.src=''; screenImg=null; }
  document.getElementById('screen').innerHTML='<div class="hint">已暂停（回到本页会继续）</div>';
}
const 页=['tasks','logs','view','login'];
function applyView(v){
  cur=v;
  document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b.dataset.view===v));
  document.querySelectorAll('.view').forEach(s=>s.classList.toggle('on',s.id==='v-'+v));
  if(v==='view') startScreen();
  else { if(screenOn) stopScreen(); if(v!=='login') hideQr(); }
  if(v==='login') pollLogin();
}
// 切页用 hash 留一条历史：返回键 / 浏览器后退回上一个页签，而不是直接退出。
function show(v){
  if(location.hash.slice(1)===v){ applyView(v); return; }
  location.hash=v;
}
function esc(s){return s.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}

// —— 任务状态 ——
let lastLog='';
async function poll(){
  try{
    const s=await (await fetch('/status')).json();
    const pz=document.getElementById('pulse');
    const 在跑 = s.running || s.external;
    pz.classList.toggle('on', 在跑);
    if(在跑){
      document.getElementById('pulseName').textContent = s.task || '任务';
      document.getElementById('pulseTime').textContent =
        (s.external?'后台 · ':'') + Math.round(s.elapsed) + ' 秒';
      document.getElementById('stop').hidden = !!s.external;   // 外部的停不了

      document.title = '⏺ ' + (s.task||'运行中') + ' · dsh-go-march7th';
    }else{
      document.title = 'dsh-go-march7th';
    }
    const bar=document.getElementById('bar');
    bar.innerHTML = 在跑 ? ''
      : (s.code===null?'<span>空闲 · 点右边的「跑」开始</span>'
        : `<span>上次：${esc(s.task)} · ${esc(s.verdict)}</span>`);
    document.querySelectorAll('.run').forEach(b=>{ b.disabled = s.running || b.dataset.locked==='1'; });
    if(s.log && s.log!==lastLog){ lastLog=s.log; renderLog(s.log); }
  }catch(e){}
}
function renderLog(text){
  const el=document.getElementById('term');
  const atBottom = el.scrollTop+el.clientHeight >= el.scrollHeight-40;
  el.innerHTML = text.split('\\n').map(l=>
    `<div class="${paint(l)}">${esc(l)||'&nbsp;'}</div>`).join('');
  if(atBottom) el.scrollTop = el.scrollHeight;
}
async function go(n){
  if(!confirm('确定要跑这个任务？云游戏按时长计费。')) return;
  const r=await fetch('/run?n='+n,{method:'POST'});
  if(!r.ok){ let m='失败'; try{m=(await r.json()).error||m}catch(e){}
    document.getElementById('bar').textContent='没能启动：'+m; show('tasks'); }
  poll();
}
async function stopIt(){
  if(!confirm('确定停止？会整组结束子进程。')) return;
  await fetch('/stop',{method:'POST'}); poll();
}

// —— 登录页签 ——
let 登录页签='qr';
function switchTab(t){
  登录页签=t;
  document.querySelectorAll('.ltab').forEach(b=>b.classList.toggle('on',b.dataset.tab===t));
  const qr=document.getElementById('tab-qr'), ph=document.getElementById('tab-phone');
  if(qr) qr.hidden = t!=='qr';
  if(ph) ph.hidden = t!=='phone';
}

// —— 登录消息与二维码 ——
let qrTimer=null, qrUntil=0, qrNext=0;
function setLoginMsg(t, kind){
  const el=document.getElementById('lmsg'); if(!el) return;
  el.textContent=t||'';
  el.className = kind || '';
}
let qrBusy=false;
function hideQr(msg, kind){
  const box=document.getElementById('qrwrap');
  if(box) box.hidden=true;
  const bar=document.getElementById('lqrbar'); if(bar) bar.hidden=false;
  if(qrTimer){ clearInterval(qrTimer); qrTimer=null; }
  qrBusy=false; qrUntil=0; qrNext=0;
  if(msg) setLoginMsg(msg, kind);
}
function refreshQr(manual){
  const img=document.getElementById('qrimg');
  if(!img||qrBusy) return;
  qrBusy=true;
  img.onload=()=>{ qrBusy=false; qrNext=Date.now()+15000; };
  img.onerror=()=>{ qrBusy=false;
    setLoginMsg('二维码暂时取不到：登录页可能变了，稍后再点一次。','warn'); };
  img.src='/qr?_'+Date.now();
  if(manual) setLoginMsg('已换一张，请重新扫。');
}
function loadQr(){
  const box=document.getElementById('qrwrap'), img=document.getElementById('qrimg');
  if(!box||!img) return;
  switchTab('qr');
  const bar=document.getElementById('lqrbar'); if(bar) bar.hidden=true;
  box.hidden=false;
  refreshQr();
  clearInterval(qrTimer);
  qrTimer=setInterval(refreshQr,15000);
  qrUntil=Date.now()+10*60*1000;   // 兜底：人走开了也不会一直亮着
  setLoginMsg('没扫会自动换新码；登录成功后自动收起。');
}
setInterval(()=>{
  const el=document.getElementById('qrtxt'), box=document.getElementById('qrwrap');
  if(!el||!box||box.hidden) return;
  const left=Math.max(0, Math.ceil((qrNext-Date.now())/1000));
  el.textContent = left ? `每 15 秒自动换新码 · ${left}s` : '正在换新码…';
},1000);

// —— 登录输入：手机号/验证码/点图（凭证不经过对话） ——
let tapOn=false, 曾见登录框=false, 上次步骤='';
async function postJSON(url, body){
  const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body)});
  let d={}; try{ d=await r.json(); }catch(e){}
  if(!r.ok) throw new Error(d.error||('HTTP '+r.status));
  return d;
}
async function pollLogin(){
  if(cur!=='login') return;
  let s;
  try{ s=await (await fetch('/login')).json(); }catch(e){ return; }
  const st=document.getElementById('lstate');
  st.dataset.state = s.open ? 'ready' : 'idle';
  if(!s.open){
    const 刚才有 = 曾见登录框;
    曾见登录框=false; 上次步骤='';
    hideQr();
    st.textContent = s.error || s.hint || '没检测到登录框。';
    document.getElementById('lfields').innerHTML='';
    document.getElementById('lbtnrow').innerHTML='';
    if(tapOn) toggleTap(false);
    if(刚才有 && !s.error)
      setLoginMsg('已登录成功。回面板「维护 → 关云游戏浏览器」正常退出（让 cookie 落盘），再跑任务。','ok');
    return;
  }
  曾见登录框=true;
  st.textContent = s.hint || '';
  const qrShown = !document.getElementById('qrwrap').hidden;
  if(s.qr==='scanned'){ hideQr('已扫码，请在手机上点「确认登录」。'); return; }
  if(qrShown && s.qr==='expired'){ refreshQr(); }
  if(qrUntil && Date.now()>qrUntil) hideQr('二维码已收起，需要再点一次。','warn');
  // 只有出现人机验证时才自动切到「手机号 / 点图」并打开点图，别打断正在扫码的人
  if(s.step==='captcha' && 上次步骤!=='captcha'){ switchTab('phone'); toggleTap(true); }
  上次步骤=s.step||'';
  renderLogin(s);
}
function renderLogin(s){
  const wrap=document.getElementById('lfields');
  const key=JSON.stringify(s.inputs||[]);
  if(wrap.dataset.key!==key){
    wrap.dataset.key=key; wrap.innerHTML='';
    (s.inputs||[]).forEach((x,i)=>{
      const row=document.createElement('div'); row.className='fld';
      const lb=document.createElement('span'); lb.className='flabel';
      lb.textContent=(x.p||('输入框 '+(i+1)))+(x.v?' · 已填':'');
      const ip=document.createElement('input'); ip.className='finput';
      ip.type='text'; ip.maxLength=40; ip.autocomplete='off';
      ip.inputMode=/^(tel|number)$/.test(x.t)?'tel':'text';
      ip.placeholder=x.p||'输入内容';
      const bt=document.createElement('button'); bt.className='chip'; bt.textContent='填入';
      bt.onclick=()=>fillField(i, ip, bt);
      ip.addEventListener('keydown', ev=>{
        if(ev.key==='Enter'){ ev.preventDefault(); fillField(i, ip, bt); }
      });
      row.append(lb,ip,bt); wrap.appendChild(row);
    });
  }else{
    (s.inputs||[]).forEach((x,i)=>{
      const lb=wrap.children[i]&&wrap.children[i].querySelector('.flabel');
      if(lb) lb.textContent=(x.p||('输入框 '+(i+1)))+(x.v?' · 已填':'');
    });
  }
  const row=document.getElementById('lbtnrow');
  const bkey=(s.buttons||[]).join('|');
  if(row.dataset.key!==bkey){
    row.dataset.key=bkey; row.innerHTML='';
    (s.buttons||[]).forEach((t,i)=>{
      const b=document.createElement('button'); b.className='chip'; b.textContent=t;
      b.onclick=()=>clickBtn(i,t,b); row.appendChild(b);
    });
  }
}
async function fillField(i, ip, bt){
  const v=(ip.value||'').trim();
  if(!v){ setLoginMsg('先填内容。','warn'); return; }
  if(bt) bt.disabled=true;
  try{
    await postJSON('/login/fill',{i,v});
    ip.value=''; ip.blur();
    setLoginMsg('已填入（不回显内容）。');
    pollLogin();
  }catch(e){ setLoginMsg('没填进去：'+e.message,'err'); }
  finally{ if(bt) bt.disabled=false; }
}
async function clickBtn(i, t, b){
  if(/同意|接受|已知晓/.test(t) && !confirm('「'+t+'」是协议类按钮，确认是你本人同意？')) return;
  if(b) b.disabled=true;
  try{ await postJSON('/login/click',{i}); setLoginMsg('已点「'+t+'」。'); pollLogin(); }
  catch(e){ setLoginMsg('没点成：'+e.message,'err'); }
  finally{ if(b) b.disabled=false; }
}
function toggleTap(force){
  tapOn = force===undefined ? !tapOn : !!force;
  document.getElementById('tapwrap').hidden=!tapOn;
  if(tapOn) document.getElementById('tapimg').src='/login/shot?_'+Date.now();
}
document.getElementById('tapimg').addEventListener('click', async ev=>{
  const im=ev.currentTarget, r=im.getBoundingClientRect();
  if(!im.naturalWidth) return;
  const x=Math.round((ev.clientX-r.left)/r.width*im.naturalWidth);
  const y=Math.round((ev.clientY-r.top)/r.height*im.naturalHeight);
  try{
    await postJSON('/login/tap',{x,y});
    setLoginMsg('点了 ('+x+','+y+')，正在刷新截图…');
    setTimeout(()=>{ im.src='/login/shot?_'+Date.now(); },1200);
  }catch(e){ setLoginMsg('没点成：'+e.message,'err'); }
});


// —— 画面（MJPEG 推流） ——
let screenOn=false;
function startScreen(){
  hideQr();
  if(screenOn && screenImg) return; screenOn=true;
  const box=document.getElementById('screen');
  const img=new Image(); screenImg=img;
  img.onload=()=>{ if(screenImg!==img) return; box.innerHTML=''; box.appendChild(img); };
  img.onerror=()=>{ if(screenImg!==img) return;
    setTimeout(()=>{ if(screenImg===img) img.src='/frame?_' + Date.now(); }, 2000); };
  img.src='/frame?_'+Date.now();
}

// —— 主动介入：点/长按/拖动画面 = 操作游戏；ESC/回车/空格 = 按键 ——
let actOn=false;
function toggleAct(){
  actOn=!actOn;
  const b=document.getElementById('actBtn'), s=document.getElementById('screen');
  b.classList.toggle('on',actOn);
  b.setAttribute('aria-pressed',actOn?'true':'false');
  b.textContent = actOn ? '介入中 · 操作画面' : '主动介入';
  s.classList.toggle('act',actOn);
  document.getElementById('actTip').textContent = actOn
    ? '已开启：点=点游戏，长按=按住，拖动=拖；下面三个键也发到游戏'
    : '关：只看画面；开：点/按/拖画面 = 操作游戏';
}
function 画面比例(ev){
  const box=document.getElementById('screen'), im=box.querySelector('img');
  if(!im || !im.naturalWidth) return null;
  const r=im.getBoundingClientRect();
  const scale=Math.min(r.width/im.naturalWidth, r.height/im.naturalHeight);
  const dw=im.naturalWidth*scale, dh=im.naturalHeight*scale;
  const ox=r.left+(r.width-dw)/2, oy=r.top+(r.height-dh)/2;
  return {fx:(ev.clientX-ox)/dw, fy:(ev.clientY-oy)/dh, br:box.getBoundingClientRect()};
}
let 按下=null;
const 画布=document.getElementById('screen');
画布.addEventListener('pointerdown', ev=>{
  if(!actOn) return;
  if(!画面比例(ev)) return;
  按下={p:画面比例(ev), x:ev.clientX, y:ev.clientY, t:Date.now()};
  画布.setPointerCapture?.(ev.pointerId);
  ev.preventDefault();
});
画布.addEventListener('pointerup', async ev=>{
  if(!actOn || !按下) return;
  const 起=按下; 按下=null;
  const p=画面比例(ev); if(!p) return;
  if(起.p.fx<0||起.p.fx>1||起.p.fy<0||起.p.fy>1) return;
  if(p.fx<0||p.fx>1||p.fy<0||p.fy>1) return;
  const 按住=Date.now()-起.t, 位移=Math.hypot(ev.clientX-起.x, ev.clientY-起.y);
  const body={fx:起.p.fx, fy:起.p.fy};
  let 说明='点';
  if(位移>10){ body.toFx=p.fx; body.toFy=p.fy; 说明='拖动'; }
  else if(按住>450){ body.hold=按住; 说明='长按'; }
  try{
    const res=await postJSON('/screen/click', body);
    if(!res || res.ok!==true) throw new Error('浏览器没响应');
    const br=p.br, dot=document.createElement('div');
    dot.className='ripple';
    dot.style.left=(ev.clientX-br.left)+'px';
    dot.style.top=(ev.clientY-br.top)+'px';
    画布.appendChild(dot); setTimeout(()=>dot.remove(),700);
  }catch(e){
    document.getElementById('actTip').textContent=说明+'没生效：'+(e.message||e);
  }
});
画布.addEventListener('pointercancel', ()=>{ 按下=null; });
document.querySelectorAll('.vkey').forEach(b=>{
  b.addEventListener('click', async ()=>{
    if(!actOn){ document.getElementById('actTip').textContent='先点「主动介入」再按键'; return; }
    try{
      const res=await postJSON('/screen/key',{key:b.dataset.key});
      if(!res || res.ok!==true) throw new Error('浏览器没响应');
      b.classList.add('hit'); setTimeout(()=>b.classList.remove('hit'),150);
    }catch(e){
      document.getElementById('actTip').textContent='按键没生效：'+(e.message||e);
    }
  });
});

// 支持 #logs / #view 直达（方便书签和截图）
function fromHash(){
  const h=location.hash.slice(1);
  applyView(页.includes(h)?h:'tasks');
}
window.addEventListener('hashchange', fromHash);
poll(); setInterval(poll,2000); setInterval(pollLogin,2500); fromHash();
</script></html>"""

NEED_TOKEN_PAGE = """<!doctype html><html lang="zh"><meta charset="utf-8">
<title>需要访问码</title><body style="font:16px/1.7 system-ui;padding:24px;max-width:40em">
<h1>需要访问码</h1>
<p>请用启动时打印的完整地址打开（形如 <code>http://127.0.0.1:8099/?t=…</code>）。</p>
<p style="color:#888">访问码只在启动它的终端/插件里；这个页面不会把它写进 URL 历史。</p>
"""

LOGS_PAGE = """<!doctype html><html lang="zh" data-theme="dark"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>日志 · dsh-go-march7th</title>__STYLE__
<header><h1><a href="/" style="color:inherit;text-decoration:none">‹ dsh-go-march7th</a></h1>
<button class="iconbtn" onclick="toggleTheme()">◐</button></header>
<main><ul class="files">__ITEMS__</ul></main>
<script>
function toggleTheme(){
  const t=document.documentElement.dataset.theme==='dark'?'light':'dark';
  document.documentElement.dataset.theme=t; localStorage.setItem('theme',t);
}
document.documentElement.dataset.theme=new URLSearchParams(location.search).get('theme')
  || localStorage.getItem('theme')
  || (matchMedia('(prefers-color-scheme: light)').matches?'light':'dark');
</script></html>"""

LOG_VIEW = """<!doctype html><html lang="zh" data-theme="dark"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__NAME__</title>__STYLE__
<header><h1><a href="/logs" style="color:inherit;text-decoration:none">‹ 日志</a></h1>
<span class="muted" id="meta" style="font-size:12px">…</span>
<button class="iconbtn" onclick="toggleTheme()">◐</button></header>
<main><pre id="term"></pre></main>
<script>
const f=new URLSearchParams(location.search).get('f');
__COLORIZE__
function esc(s){return s.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
function toggleTheme(){
  const t=document.documentElement.dataset.theme==='dark'?'light':'dark';
  document.documentElement.dataset.theme=t; localStorage.setItem('theme',t);
}
document.documentElement.dataset.theme=new URLSearchParams(location.search).get('theme')
  || localStorage.getItem('theme')
  || (matchMedia('(prefers-color-scheme: light)').matches?'light':'dark');
async function tick(){
  try{
    const t=await (await fetch('/logtail?f='+encodeURIComponent(f)+'&n=400')).text();
    const el=document.getElementById('term');
    const atBottom=el.scrollTop+el.clientHeight>=el.scrollHeight-40;
    el.innerHTML=t.split('\\n').map(l=>`<div class="${paint(l)}">${esc(l)||'&nbsp;'}</div>`).join('');
    if(atBottom) el.scrollTop=el.scrollHeight;
    document.getElementById('meta').textContent=t.split('\\n').length+' 行';
  }catch(e){}
}
tick(); setInterval(tick,2000);
</script></html>"""


def render_rows():
    out = []
    for t in 表.任务:
        锁 = t["锁"]
        out.append(
            f'<li class="{"disabled" if 锁 else ""}">'
            f'<span class="num">{t["号"]}</span>'
            f'<span><div class="tname">{t["名"]}</div>'
            f'<div class="tmeta">{t["说明"]} · {t["耗时"]}'
            f'{(chr(32) + chr(183) + chr(32) + html_lib.escape(t["备注"])) if t.get("备注") else ""}</div>'
            f'{f"<div class=lock>{html_lib.escape(锁)}</div>" if 锁 else ""}</span>'
            f'<button class="run" data-locked="{1 if 锁 else 0}" onclick="go({t["号"]})"'
            f'{" disabled" if 锁 else ""}>跑</button></li>')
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
                         "default-src 'self'; img-src 'self' data:; style-src 'unsafe-inline'; "
                         "script-src 'unsafe-inline'; connect-src 'self'")
        if getattr(self, "_auth_grant", False):
            self.send_header("Set-Cookie", f"{COOKIE_NAME}={TOKEN}; Path=/; HttpOnly; SameSite=Strict")
            self._auth_grant = False
        self.end_headers()
        self.wfile.write(data)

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
                return self._send(403, NEED_TOKEN_PAGE, "text/html; charset=utf-8")
            return self._send(403, "需要访问码", "text/plain; charset=utf-8")
        if q.get("t", [""])[0]:
            self._auth_grant = True
        if path == "/":
            page = (PAGE.replace("__STYLE__", STYLE)
                        .replace("__COLORIZE__", COLORIZE)
                        .replace("__ROWS__", render_rows()))
            self._send(200, page, "text/html; charset=utf-8")
        elif path == "/logs":
            items = "".join(
                f'<li><a href="/log?f={urllib.parse.quote(x.name)}">{html_lib.escape(x.name)}</a>'
                f'<div class="tmeta">{time.strftime("%m-%d %H:%M", time.localtime(x.stat().st_mtime))}'
                f' · {x.stat().st_size // 1024} KB</div></li>'
                for x in log_files()) or '<li class="hint">还没有日志</li>'
            self._send(200, LOGS_PAGE.replace("__ITEMS__", items).replace("__STYLE__", STYLE),
                       "text/html; charset=utf-8")
        elif path == "/log":
            name = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("f", [""])[0]
            if not _safe_log(name):
                return self._send(404, "{}")
            self._send(200, LOG_VIEW.replace("__NAME__", html_lib.escape(name))
                       .replace("__STYLE__", STYLE).replace("__COLORIZE__", COLORIZE),
                       "text/html; charset=utf-8")
        elif path == "/logtail":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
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
                with 登录输入.会话() as s:
                    data, w, h = s.截图()
                self._send(200, data, "image/png")
            except Exception:  # noqa: BLE001
                self._send(503, b"", "image/png")
        elif path == "/frame":
            self._stream()
        elif path == "/frame.jpg":
            data = one_frame()
            if not data:
                return self._send(503, b"", "image/jpeg")
            self._send(200, data, "image/jpeg")
        elif path == "/status":
            with state_lock:
                s = dict(state)
                s.pop("proc", None)
            s["elapsed"] = time.time() - s["started"] if s["started"] else 0
            s["log"] = tail()
            外部 = (not s["running"]) and 有外部任务()
            s["external"] = 外部
            info = 外部任务信息() if 外部 else None
            if info:
                s["task"] = info["task"]
                if info["started"]:
                    s["elapsed"] = time.time() - info["started"]
            s["verdict"] = ("成功" if s["code"] == 0 else
                            "被停止" if s["code"] in (-15, 130, 143) else
                            f"失败（退出码 {s['code']}）" if s["code"] is not None else "")
            self._send(200, json.dumps(s, ensure_ascii=False))
        else:
            self._send(404, "{}")

    def _stream(self):
        """MJPEG：浏览器当视频渲染，比 img 定时刷新顺滑。"""
        ws = scr.连()
        if not ws:
            return self._send(503, "游戏没开", "text/plain; charset=utf-8")
        try:
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            while True:
                data = scr.抓帧(ws, 质量=55, 最宽=960)
                if data is None:      # 连接断了，重新连一次
                    try:
                        ws.close()
                    except Exception:
                        pass
                    ws = scr.连()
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
            ok, 原因 = scr.点击(fx, fy, 按住=按住, 到=到)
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
            ok, 原因 = scr.按键(键)
            if not ok:
                print(f"[画面按键] 没生效：{原因}", flush=True)
            return self._send(200 if ok else 409, json.dumps(
                {"ok": ok, "error": "" if ok else 原因}, ensure_ascii=False))
        if url.path in ("/login/fill", "/login/click", "/login/tap"):
            try:
                body = self._body()
            except (ValueError, TypeError):
                return self._send(400, '{"error":"请求体不对"}')
            try:
                if url.path == "/login/fill":
                    code, obj = 登录动作("填", body.get("i"), body.get("v"))
                elif url.path == "/login/click":
                    code, obj = 登录动作("点", body.get("i"))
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
        t = 表.按号.get(n)
        if not t:
            return self._send(400, '{"error":"没有这个序号"}')
        if t["锁"]:
            return self._send(409, json.dumps({"error": t["锁"]}, ensure_ascii=False))
        ok = run_task(n, self.dry)
        self._send(200 if ok else 409, json.dumps(
            {"ok": ok, "task": t["名"], "error": "" if ok else "已经有一个在跑"},
            ensure_ascii=False))


def main():
    global TOKEN
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--token", default=os.environ.get("M7A_CONSOLE_TOKEN", ""),
                    help="访问码；默认读环境变量 M7A_CONSOLE_TOKEN（插件用 env 传，避免进 argv），手动启动留空自动生成")
    ap.add_argument("--干跑", action="store_true", help="不真跑游戏，只验证界面和轮询")
    args = ap.parse_args()
    if args.token:
        TOKEN = args.token
    Handler.dry = getattr(args, "干跑")
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print("警告：控制台不在回环地址上，能访问这个端口的人可能看到任务、日志和游戏画面；"
              "访问码是唯一凭据。", flush=True)
    shown = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    if args.token:
        # 插件自己会复制完整地址；不要把访问码写进 runs/console.log
        print(f"控制台：http://{shown}:{args.port}/（访问码由启动方提供）", flush=True)
    else:
        print(f"控制台：http://{shown}:{args.port}/?t={TOKEN}", flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

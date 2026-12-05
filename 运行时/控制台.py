#!/usr/bin/env python3
"""控制台：手机浏览器里点按钮跑任务、看日志、看游戏画面。

三个界面：
  任务  点一下就跑，能停
  日志  终端风格，按内容着色（报错红、警告黄、成功绿）
  画面  实时看游戏（CDP 截图拼成 MJPEG 推流）

为什么是网页：Android 上的 Linux 容器都没有保证能用的图形界面，但都能开浏览器。
proot 共享 Android 网络命名空间，手机浏览器访问 127.0.0.1 就能打到这个服务。

用法:
    python3 运行时/控制台.py                 # 默认 127.0.0.1:8099
    python3 运行时/控制台.py --干跑           # 不真跑游戏，只验证界面
"""
import argparse
import base64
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
def 登录二维码():
    """导出当前登录框的二维码；没有登录框/浏览器返回 None。"""
    try:
        r = subprocess.run([sys.executable, str(HERE / "扫码登录.py")],
                           capture_output=True, text=True, timeout=25)
        if r.returncode != 0:
            return None
        p = LOG_DIR / "登录二维码.png"
        return p.read_bytes() if p.is_file() else None
    except Exception:
        return None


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
                       [sys.executable, str(HERE / "跑任务.py"), str(序号)])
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
#screen{flex:none;background:var(--term);border:1px solid var(--line);border-radius:10px;
  overflow:hidden;line-height:0}
#screen img{width:100%;height:auto;display:block}
#vcap{font-size:12px;color:var(--muted);padding:8px 2px;display:flex;gap:6px;align-items:center}
#qrbar{display:flex;gap:8px;align-items:center;padding:2px 0 8px}
.qrbtn{background:var(--panel);color:var(--fg);border:1px solid var(--line);
  border-radius:9px;padding:9px 14px;font:14px/1 inherit;cursor:pointer}
.qrbtn:active{background:var(--line)}
#qrwrap{display:flex;flex-direction:column;gap:6px;padding:4px 0 10px;align-items:center}
#qrimg{width:100%;max-width:340px;background:#fff;border-radius:12px;padding:10px;
  image-rendering:pixelated;display:block}
#qrtxt{font-size:12px;color:var(--muted);text-align:center}
.dot{width:6px;height:6px;border-radius:50%;background:var(--ok);display:inline-block}
.hint{color:var(--muted);font-size:13px;text-align:center;padding:20px}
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
    <div id="qrbar"><button class="qrbtn" onclick="loadQr()">登录二维码</button>
      <span id="qrtxt2" class="muted" style="font-size:12px">登录失效时点这里；画面只读</span></div>
    <div id="qrwrap" hidden><img id="qrimg" alt="登录二维码">
      <div id="qrtxt">用米游社 App 扫这张；过期会自动刷新</div></div>
    <div id="screen"><div class="hint" id="vhint">连接游戏画面…</div></div>
    <div id="vcap"><span class="dot"></span><span id="vcaptxt">实时画面 · 约 2 帧/秒</span></div>
  </section>
</main>
<script>
const TOKEN="__TOKEN__";
__COLORIZE__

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
function show(v){
  cur=v;
  document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b.dataset.view===v));
  document.querySelectorAll('.view').forEach(s=>s.classList.toggle('on',s.id==='v-'+v));
  if(v==='view') startScreen();
  else { if(screenOn) stopScreen(); hideQr(); }
  history.replaceState(null,'','#'+v);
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
  const r=await fetch('/run?n='+n+'&t='+TOKEN,{method:'POST'});
  if(!r.ok){ let m='失败'; try{m=(await r.json()).error||m}catch(e){}
    document.getElementById('bar').textContent='没能启动：'+m; show('tasks'); }
  poll();
}
async function stopIt(){
  if(!confirm('确定停止？会整组结束子进程。')) return;
  await fetch('/stop?t='+TOKEN,{method:'POST'}); poll();
}

// —— 登录二维码 ——
let qrTimer=null;
function hideQr(){
  const box=document.getElementById('qrwrap');
  if(box) box.hidden=true;
  if(qrTimer){ clearInterval(qrTimer); qrTimer=null; }
  const scr=document.getElementById('screen'); if(scr) scr.hidden=false;
}
function loadQr(){
  if(screenOn) stopScreen();
  const box=document.getElementById('qrwrap'), img=document.getElementById('qrimg'),
        scr=document.getElementById('screen');
  box.hidden=false; scr.hidden=true;
  img.src='/qr?t='+TOKEN+'&_'+Date.now();
  clearInterval(qrTimer);
  qrTimer=setInterval(()=>{ img.src='/qr?t='+TOKEN+'&_'+Date.now(); },15000);
}
function startScreen(){
  hideQr();
}

// —— 画面（MJPEG 推流） ——
let screenOn=false;
function startScreen(){
  if(screenOn && screenImg) return; screenOn=true;
  const box=document.getElementById('screen');
  const img=new Image(); screenImg=img;
  img.onload=()=>{ if(screenImg!==img) return; box.innerHTML=''; box.appendChild(img); };
  img.onerror=()=>{ if(screenImg!==img) return;
    setTimeout(()=>{ if(screenImg===img) img.src='/frame?t='+TOKEN+'&_' + Date.now(); }, 2000); };
  img.src='/frame?t='+TOKEN+'&_'+Date.now();
}

// 支持 #logs / #view 直达（方便书签和截图）
function fromHash(){ const h=location.hash.replace('#',''); if(['tasks','logs','view'].includes(h)) show(h); }
window.addEventListener('hashchange', fromHash);
poll(); setInterval(poll,2000); fromHash();
</script></html>"""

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
        self.end_headers()
        self.wfile.write(data)

    def _cross_site(self):
        """只放行「同源」的浏览器请求；命令行没有 Origin，靠 token 兜。"""
        origin = self.headers.get("Origin")
        if not origin or origin == "null":
            return False
        host = self.headers.get("Host", "")
        return origin not in (f"http://{host}", f"https://{host}")

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            page = (PAGE.replace("__STYLE__", STYLE)
                        .replace("__COLORIZE__", COLORIZE)
                        .replace("__ROWS__", render_rows())
                        .replace("__TOKEN__", TOKEN))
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
        elif path == "/frame":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("t", [""])[0] != TOKEN:
                return self._send(403, "token 不对", "text/plain; charset=utf-8")
            self._stream()
        elif path == "/qr":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("t", [""])[0] != TOKEN:
                return self._send(403, b"", "text/plain; charset=utf-8")
            data = 登录二维码()
            if not data:
                return self._send(503, b"", "image/png")
            self._send(200, data, "image/png")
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
        if q.get("t", [""])[0] != TOKEN:
            return self._send(403, '{"error":"token 不对，刷新页面重来"}')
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--干跑", action="store_true", help="不真跑游戏，只验证界面和轮询")
    args = ap.parse_args()
    Handler.dry = getattr(args, "干跑")
    print(f"控制台：http://{args.host}:{args.port}/")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

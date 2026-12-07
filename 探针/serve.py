#!/usr/bin/env python3
"""本地点图页：把截图渲染成网页，用户在手机上点位置，页面输出原图像素坐标。

**声明（详细版见 真机怎么验证.md）**：
  它不是验证码识别器、不是破解工具、不自动点任何东西——只把「人看屏幕点」换成
  「人看手机点」，全程有真人参与，没有任何算法识别。只监听 127.0.0.1、不联网、
  不上传、无遥测。通过人机验证去跑自动化脚本很可能违反用户协议，风险由使用者自负。

用途：
  1. 短信登录时的人机验证（点选图）——**控制台「登录」页已内置点图，优先用那个**
  2. 任何需要人工指坐标的场合（命令行/应急）

用法:
    SHOT=<截图路径> PORT=8098 python3 探针/serve.py   # 别用 8099，那是控制台
手机浏览器打开 http://127.0.0.1:8098 ，点图案，把底部那行坐标复制回来。
"""
import http.server
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent / "运行时") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "运行时"))

from m7a import paths  # noqa: E402

SHOT = os.environ.get("SHOT") or str(paths.default().probe_shots / "当前.png")
PORT = int(os.environ.get("PORT", "8098"))  # 和 控制台.py 的 8099 错开

HTML = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>点图取坐标</title>
<style>
  body { margin:0; background:#111; color:#eee; font:14px/1.5 system-ui,sans-serif; }
  header { padding:10px 12px; background:#1b1b1b; position:sticky; top:0; z-index:9; }
  header b { color:#ffd166; }
  #wrap { position:relative; margin:8px; }
  #shot { width:100%; display:block; border-radius:6px; touch-action:manipulation; }
  .dot { position:absolute; transform:translate(-50%,-50%); width:26px; height:26px;
         border-radius:50%; background:#e53935; color:#fff; border:2px solid #fff;
         font:bold 14px/22px system-ui; text-align:center; pointer-events:none; }
  #out { margin:10px 12px; padding:10px; background:#222; border-radius:6px;
         word-break:break-all; font-family:ui-monospace,monospace; color:#8ef; }
  #bar { display:flex; gap:8px; margin:0 12px 20px; }
  button { flex:1; padding:12px; border:0; border-radius:8px; font-size:15px;
           background:#2d6cdf; color:#fff; }
  button.ghost { background:#444; }
</style>
</head>
<body>
<header>点图中的图案，按你看到的顺序点。<b id="cnt">0</b> 个</header>
<div id="wrap"><img id="shot" src="/shot.png" alt=""></div>
<div id="out">尚未点击</div>
<div id="bar">
  <button class="ghost" onclick="reset()">重来</button>
  <button onclick="copyOut()">复制结果</button>
</div>
<script>
const img = document.getElementById('shot');
const wrap = document.getElementById('wrap');
const out = document.getElementById('out');
const cnt = document.getElementById('cnt');
let pts = [];

function draw() {
  wrap.querySelectorAll('.dot').forEach(e => e.remove());
  pts.forEach((p, i) => {
    const d = document.createElement('div');
    d.className = 'dot';
    d.textContent = i + 1;
    d.style.left = (p.x / img.naturalWidth * 100) + '%';
    d.style.top  = (p.y / img.naturalHeight * 100) + '%';
    wrap.appendChild(d);
  });
  cnt.textContent = pts.length;
  out.textContent = pts.length ? pts.map((p,i) => (i+1)+': '+p.x+','+p.y).join(' | ') : '尚未点击';
}

img.addEventListener('click', e => {
  const r = img.getBoundingClientRect();
  const x = Math.round((e.clientX - r.left) * img.naturalWidth / r.width);
  const y = Math.round((e.clientY - r.top) * img.naturalHeight / r.height);
  if (pts.length >= 6) return;
  pts.push({x, y});
  draw();
});

function reset() { pts = []; draw(); }
async function copyOut() {
  const t = pts.map((p,i) => (i+1)+': '+p.x+','+p.y).join(' | ');
  try { await navigator.clipboard.writeText(t); out.textContent = t + '  (已复制)'; }
  catch(e) { out.textContent = t + '  (长按选择复制)'; }
}
window.addEventListener('load', () => { img.src = '/shot.png?t=' + Date.now(); draw(); });
</script>
</body>
</html>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/shot.png"):
            try:
                with open(SHOT, "rb") as f:
                    data = f.read()
            except OSError:
                self.send_error(404, "no shot")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        body = HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return
    if not os.path.exists(SHOT):
        print(f"提示：{SHOT} 还不存在，刷新后会出现", file=sys.stderr)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"READY http://127.0.0.1:{PORT}  shot={SHOT}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""通用 CDP 小工具：连到已运行的 chrome，执行 JS / 截图 / 点击。

用法:
  CDP_PORT=9223 python3 探针/cdp.py js  '<js 表达式>'
  python3 探针/cdp.py shot <输出.png>
  python3 探针/cdp.py click '<文本>'      # 点击 innerText 匹配且可见的元素
  python3 探针/cdp.py clickxy <x> <y>    # 按坐标点（配合 探针/serve.py 的人工点图）
  python3 探针/cdp.py keys 'Esc'

端口默认 9222（预热用），小助手接管时可能退到 9223，用 CDP_PORT 指定。
人工点图取坐标的用途与声明见 真机怎么验证.md。
"""
import base64
import json
import os
import sys
import urllib.request

import websocket

PORT = int(os.environ.get("CDP_PORT", "9222"))


def page_ws(port=None):
    port = port or PORT
    tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5))
    pages = [t for t in tabs if t.get("type") == "page"]
    if not pages:
        raise SystemExit("no page target")
    return websocket.create_connection(pages[0]["webSocketDebuggerUrl"], timeout=30,
                                       suppress_origin=True, max_size=200 * 1024 * 1024)


def call(ws, mid, method, params=None):
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(ws.recv())
        if msg.get("id") == mid:
            if "error" in msg:
                raise SystemExit(f"CDP error: {msg['error']}")
            return msg.get("result", {})


def evaluate(ws, expr):
    r = call(ws, 100, "Runtime.evaluate",
             {"expression": expr, "returnByValue": True, "awaitPromise": True})
    return r.get("result", {}).get("value")


# 白名单：游戏里常用的键；键名沿用 CDP 的 key（与 运行时/画面.py 的 _按键表 同步）
_键位 = {"Escape": ("Escape", 27), "Enter": ("Enter", 13), "Space": ("Space", 32),
        "Tab": ("Tab", 9), "F": ("KeyF", 70), "W": ("KeyW", 87), "A": ("KeyA", 65),
        "S": ("KeyS", 83), "D": ("KeyD", 68), "1": ("Digit1", 49),
        "2": ("Digit2", 50), "3": ("Digit3", 51)}


def _mouse(ws, x, y):
    base = {"x": x, "y": y, "button": "left", "clickCount": 1,
            "pointerType": "mouse"}
    call(ws, 40, "Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y,
                                             "button": "none", "buttons": 0,
                                             "pointerType": "mouse"})
    call(ws, 41, "Input.dispatchMouseEvent", dict(base, type="mousePressed", buttons=1))
    call(ws, 42, "Input.dispatchMouseEvent", dict(base, type="mouseReleased", buttons=0))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "shot"
    arg = sys.argv[2] if len(sys.argv) > 2 else ""
    ws = page_ws()
    try:
        _dispatch(ws, cmd, arg)
    finally:
        try:
            ws.close()
        except Exception:
            pass


def _dispatch(ws, cmd, arg):
    if cmd == "js":
        print(json.dumps(evaluate(ws, arg), ensure_ascii=False, indent=1))
    elif cmd == "shot":
        r = call(ws, 1, "Page.captureScreenshot", {"format": "png"})
        open(arg or str(__import__("pathlib").Path(__file__).resolve().parent / "截图" / "cdp.png"), "wb").write(base64.b64decode(r["data"]))
        print("saved", arg)
    elif cmd == "click":
        print(json.dumps(evaluate(ws, """
          (()=>{const t=%s;
            const cand=Array.from(document.querySelectorAll('div,button,a,span'))
              .filter(e=>e.innerText && e.innerText.trim()===t && e.getClientRects().length);
            if(!cand.length) return 'not found';
            const e=cand[cand.length-1]; e.click(); return 'clicked '+e.tagName;})()
        """ % json.dumps(arg)), ensure_ascii=False))
    elif cmd == "clickxy":
        x, y = int(sys.argv[2]), int(sys.argv[3])
        _mouse(ws, x, y)
        print("clicked", x, y)
    elif cmd == "viewport":
        w, h = int(sys.argv[2]), int(sys.argv[3])
        call(ws, 30, "Emulation.setDeviceMetricsOverride",
             {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": False})
        print("viewport", w, h)
    elif cmd == "keys":
        # 云游戏只认完整按键（key + code + 虚拟键码）；只发 key 时游戏没反应。
        for k in (arg or "Escape").split(","):
            code, vk = _键位.get(k, (k, 0))
            for t in ("rawKeyDown", "keyUp"):
                call(ws, 2, "Input.dispatchKeyEvent",
                     {"type": t, "key": k, "code": code,
                      "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk})
        print("sent", arg)
    else:
        raise SystemExit(f"unknown cmd {cmd}")


if __name__ == "__main__":
    main()

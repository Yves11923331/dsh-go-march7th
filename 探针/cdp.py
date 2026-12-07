#!/usr/bin/env python3
"""通用 CDP 小工具：连到已运行的 chrome，执行 JS / 截图 / 点击。

用法:
  CDP_PORT=9223 python3 探针/cdp.py js  '<js 表达式>'
  python3 探针/cdp.py shot <输出.png>
  python3 探针/cdp.py click '<文本>'      # 点击 innerText 匹配且可见的元素
  python3 探针/cdp.py clickxy <x> <y>    # 按坐标点（配合 探针/serve.py 的人工点图）
  python3 探针/cdp.py key Escape         # 也认 keys（逗号分隔可连发）
  python3 探针/cdp.py viewport <w> <h>

端口默认 9222（预热用），小助手接管时可能退到 9223，用 CDP_PORT 指定。
这是调试工具：连接/收发包复用 `m7a.cdp`，页面原语（JS、按键、坐标点）自己保留。
人工点图取坐标的用途与声明见 真机怎么验证.md。
"""
import base64
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parent / "运行时") not in sys.path:
    sys.path.insert(0, str(HERE.parent / "运行时"))

from m7a import cdp, paths  # noqa: E402

PORT = int(os.environ.get("CDP_PORT", "9222"))

# 白名单：游戏里常用的键；键名沿用 CDP 的 key（与 运行时/画面.py 的 _按键表 同步）。
_键位 = dict(cdp.KEYS)


def page_session(port=None):
    """连到指定端口；没有页面标签时给出和以前一样的报错。"""
    session = cdp.connect([port or PORT], timeout=5.0, recv_timeout=30.0)
    if session is None:
        raise SystemExit("no page target")
    return session


def evaluate(session, expr):
    r = session.call("Runtime.evaluate",
                     {"expression": expr, "returnByValue": True, "awaitPromise": True})
    return (r.get("result") or {}).get("value")


def _dispatch(session, cmd, arg):
    if cmd == "js":
        print(json.dumps(evaluate(session, arg), ensure_ascii=False, indent=1))
    elif cmd == "shot":
        r = session.call("Page.captureScreenshot", {"format": "png"}, timeout=30.0)
        out = Path(arg) if arg else paths.default().probe_shots / "cdp.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(base64.b64decode(r["data"]))
        print("saved", out)
    elif cmd == "click":
        print(json.dumps(evaluate(session, """
          (()=>{const t=%s;
            const cand=Array.from(document.querySelectorAll('div,button,a,span'))
              .filter(e=>e.innerText && e.innerText.trim()===t && e.getClientRects().length);
            if(!cand.length) return 'not found';
            const e=cand[cand.length-1]; e.click(); return 'clicked '+e.tagName;})()
        """ % json.dumps(arg)), ensure_ascii=False))
    elif cmd == "clickxy":
        x, y = int(sys.argv[2]), int(sys.argv[3])
        session.click_point(float(x), float(y))
        print("clicked", x, y)
    elif cmd == "viewport":
        w, h = int(sys.argv[2]), int(sys.argv[3])
        session.call("Emulation.setDeviceMetricsOverride",
                     {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": False})
        print("viewport", w, h)
    elif cmd in ("keys", "key"):
        # 云游戏只认完整按键（key + code + 虚拟键码）；只发 key 时游戏没反应。
        for k in (arg or "Escape").split(","):
            code, vk = _键位.get(k, (k, 0))
            for t in ("rawKeyDown", "keyUp"):
                session.call("Input.dispatchKeyEvent",
                             {"type": t, "key": k, "code": code,
                              "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk})
        print("sent", arg)
    else:
        raise SystemExit(f"unknown cmd {cmd}")


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return
    cmd = sys.argv[1] if len(sys.argv) > 1 else "shot"
    arg = sys.argv[2] if len(sys.argv) > 2 else ""
    session = page_session()
    try:
        _dispatch(session, cmd, arg)
    finally:
        session.close()


if __name__ == "__main__":
    main()

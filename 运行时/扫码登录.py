#!/usr/bin/env python3
"""把云游戏登录框切到扫码，导出二维码图片给用户扫。

登录页的二维码藏在一个「图标按钮」里（div.qr-login-btn，无文字），
点一下才会出现 img.qr-loaded。图片本身是 data URI PNG，原样存出来最清晰，
不要用整页截图（会糊）。

用法:
  python3 运行时/扫码登录.py            # 切扫码、存图、打印路径后退出
  python3 运行时/扫码登录.py --等待      # 存图后继续等扫码/确认/过期刷新
  python3 运行时/扫码登录.py --等待 --超时 300

退出码: 0 已登录或成功导出；4 需要扫码（等待超时）；3 没找到浏览器/登录框。
"""
import argparse
import base64
import io
import json
import os
import sys
import time
import urllib.request

import websocket

端口 = (9222, 9223)
根 = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
默认图 = os.path.join(根, "运行时", "日志", "登录二维码.png")


def 连():
    for port in 端口:
        try:
            tabs = json.load(urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json", timeout=2))
            pages = [t for t in tabs if t.get("type") == "page"]
            if pages:
                return websocket.create_connection(
                    pages[0]["webSocketDebuggerUrl"], timeout=15,
                    suppress_origin=True, max_size=32 * 1024 * 1024)
        except Exception:
            continue
    return None


class Cdp:
    def __init__(self, ws):
        self.ws = ws
        self.n = 0

    def call(self, method, params=None):
        self.n += 1
        i = self.n
        self.ws.send(json.dumps({"id": i, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == i:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result", {})

    def 登录框(self):
        """返回 (frameId, contextId)；没有登录框返回 (None, None)。"""
        tree = self.call("Page.getFrameTree")["frameTree"]
        栈 = [tree]
        while 栈:
            f = 栈.pop()
            fr = f.get("frame", {})
            if "login-platform" in (fr.get("url") or ""):
                ctx = self.call("Page.createIsolatedWorld",
                                {"frameId": fr["id"], "worldName": "qr"})["executionContextId"]
                return fr["id"], ctx
            栈.extend(f.get("childFrames") or [])
        return None, None

    def ev(self, ctx, expr):
        r = self.call("Runtime.evaluate", {"expression": expr, "contextId": ctx,
                                           "returnByValue": True, "awaitPromise": True})
        return r.get("result", {}).get("value")

    def 点(self, x, y):
        for t, extra in (("mouseMoved", {}),
                         ("mousePressed", {"button": "left", "clickCount": 1}),
                         ("mouseReleased", {"button": "left", "clickCount": 1})):
            p = {"type": t, "x": x, "y": y}
            p.update(extra)
            self.call("Input.dispatchMouseEvent", p)


def 取二维码(cdp, ctx, 等=15):
    """确保二维码可见并返回 data URI；过期会点一下刷新；超时返回 None。"""
    for _ in range(int(等 / 0.5)):
        if cdp.ev(ctx, "(()=>{const e=document.querySelector('div.qr-expired');"
                       "return !!(e&&e.offsetParent)})()"):
            box = cdp.ev(ctx, "(()=>{const b=document.querySelector('div.qr-wrap');"
                              "if(!b)return null;const r=b.getBoundingClientRect();"
                              "return {x:r.x+r.width/2,y:r.y+r.height/2}})()")
            if box:
                cdp.点(box["x"], box["y"])
        src = cdp.ev(ctx, "(()=>{const im=document.querySelector('img.qr-loaded');"
                          "return im?im.getAttribute('src'):''})()")
        if src:
            return src
        box = cdp.ev(ctx, "(()=>{const b=document.querySelector('div.qr-login-btn');"
                          "if(!b)return null;const s=getComputedStyle(b);"
                          "if(s.display==='none')return null;const r=b.getBoundingClientRect();"
                          "if(!r.width)return null;return {x:r.x+r.width/2,y:r.y+r.height/2}})()")
        if box:
            cdp.点(box["x"], box["y"])
        time.sleep(0.5)
    return None


def 存图(src, 路径):
    head, _, body = src.partition(",")
    raw = base64.b64decode(body if head.startswith("data:") else src)
    os.makedirs(os.path.dirname(路径), exist_ok=True)
    try:  # 补白边（静区），手机扫得更稳
        from PIL import Image
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        pad = max(8, im.width // 10)
        画布 = Image.new("RGB", (im.width + pad * 2, im.height + pad * 2), "white")
        画布.paste(im, (pad, pad))
        画布.save(路径)
    except Exception:
        with open(路径, "wb") as f:
            f.write(raw)
    try:  # 二维码等于一次登录凭据，只给当前用户读
        os.chmod(路径, 0o600)
    except OSError:
        pass
    return 路径


def 等待(cdp, ctx, 图, 超时):
    """等扫码/确认；过期自动刷新并重存。返回 True 表示已登录。"""
    t0 = time.time()
    已提示 = False
    while time.time() - t0 < 超时:
        time.sleep(2)
        fid, ctx = cdp.登录框()
        if ctx is None:
            return True
        if cdp.ev(ctx, "(()=>{const e=document.querySelector('div.qr-expired');"
                       "return !!(e&&e.offsetParent)})()"):
            print("二维码过期，正在刷新…", flush=True)
            box = cdp.ev(ctx, "(()=>{const b=document.querySelector('div.qr-wrap');"
                              "if(!b)return null;const r=b.getBoundingClientRect();"
                              "return {x:r.x+r.width/2,y:r.y+r.height/2}})()")
            if box:
                cdp.点(box["x"], box["y"])
            src = 取二维码(cdp, ctx)
            if src:
                存图(src, 图)
                已提示 = False
                print(f"新二维码: {图}", flush=True)
            continue
        text = cdp.ev(ctx, "(document.body.innerText||'')") or ""
        if not 已提示 and "扫码成功" in text:
            print("扫码成功，请在手机上点【确认登录】", flush=True)
            已提示 = True
    return cdp.登录框()[1] is None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--等待", action="store_true", dest="等待")
    ap.add_argument("--超时", type=int, default=300)
    ap.add_argument("--图", default=默认图)
    a = ap.parse_args()

    ws = 连()
    if not ws:
        print("没找到运行中的浏览器（9222/9223），先启动云游戏", file=sys.stderr)
        return 3
    cdp = Cdp(ws)
    try:
        fid, ctx = cdp.登录框()
        if ctx is None:
            print("当前页面没有登录框（可能已登录或不在登录页）", file=sys.stderr)
            return 3
        src = 取二维码(cdp, ctx)
        if not src:
            print("没等到二维码图片", file=sys.stderr)
            return 3
        存图(src, a.图)
        print(f"二维码: {a.图}", flush=True)
        if not a.等待:
            return 0
        ok = 等待(cdp, ctx, a.图, a.超时)
        print("已登录" if ok else "等待超时，仍需要扫码", flush=True)
        return 0 if ok else 4
    finally:
        try:
            ws.close()
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())

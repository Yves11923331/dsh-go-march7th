#!/usr/bin/env python3
"""把云游戏登录框切到扫码，导出二维码图片给用户扫。

登录页的二维码藏在一个「图标按钮」里（div.qr-login-btn，无文字），
点一下才会出现 img.qr-loaded。图片本身是 data URI PNG，原样存出来最清晰，
不要用整页截图（会糊）。

CDP 连接与收发包交给 `m7a.cdp`（这里只保留「登录框在哪、二维码怎么取」这些页面知识）。

用法:
  python3 运行时/扫码登录.py            # 切扫码、存图、打印路径后退出
  python3 运行时/扫码登录.py --等待      # 存图后继续等扫码/确认/过期刷新
  python3 运行时/扫码登录.py --等待 --超时 300

退出码: 0 已登录或成功导出；4 需要扫码（等待超时）；3 没找到浏览器/登录框。
"""
import argparse
import base64
import io
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from m7a import cdp, paths  # noqa: E402

端口 = (9222, 9223)


def _paths(p: paths.Paths | None = None) -> paths.Paths:
    return p or paths.default()


def 默认图(p: paths.Paths | None = None) -> Path:
    return _paths(p).logs / "登录二维码.png"


def 连(timeout: float = 15.0):
    """连到已运行的浏览器；没有返回 None。"""
    return cdp.connect(端口, recv_timeout=timeout)


def 登录框(session):
    """返回 (frameId, contextId)；没有登录框返回 (None, None)。"""
    tree = session.call("Page.getFrameTree")["frameTree"]
    栈 = [tree]
    while 栈:
        f = 栈.pop()
        fr = f.get("frame", {})
        if "login-platform" in (fr.get("url") or ""):
            ctx = session.call("Page.createIsolatedWorld",
                               {"frameId": fr["id"], "worldName": "qr"})["executionContextId"]
            return fr["id"], ctx
        栈.extend(f.get("childFrames") or [])
    return None, None


def 求值(session, ctx, expr):
    r = session.call("Runtime.evaluate", {"expression": expr, "contextId": ctx,
                                          "returnByValue": True, "awaitPromise": True})
    return (r.get("result") or {}).get("value")


def 点(session, x, y):
    session.click_point(float(x), float(y))


def 取二维码(session, ctx, 等=15):
    """确保二维码可见并返回 data URI；过期会点一下刷新；超时返回 None。"""
    for _ in range(int(等 / 0.5)):
        if 求值(session, ctx, "(()=>{const e=document.querySelector('div.qr-expired');"
                              "return !!(e&&e.offsetParent)})()"):
            box = 求值(session, ctx, "(()=>{const b=document.querySelector('div.qr-wrap');"
                                     "if(!b)return null;const r=b.getBoundingClientRect();"
                                     "return {x:r.x+r.width/2,y:r.y+r.height/2}})()")
            if box:
                点(session, box["x"], box["y"])
        src = 求值(session, ctx, "(()=>{const im=document.querySelector('img.qr-loaded');"
                                 "return im?im.getAttribute('src'):''})()")
        if src:
            return src
        box = 求值(session, ctx, "(()=>{const b=document.querySelector('div.qr-login-btn');"
                                 "if(!b)return null;const s=getComputedStyle(b);"
                                 "if(s.display==='none')return null;const r=b.getBoundingClientRect();"
                                 "if(!r.width)return null;return {x:r.x+r.width/2,y:r.y+r.height/2}})()")
        if box:
            点(session, box["x"], box["y"])
        time.sleep(0.5)
    return None


def 存图(src, 路径):
    head, _, body = src.partition(",")
    raw = base64.b64decode(body if head.startswith("data:") else src)
    路径 = Path(路径)
    路径.parent.mkdir(parents=True, exist_ok=True)
    try:  # 补白边（静区），手机扫得更稳
        from PIL import Image
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        pad = max(8, im.width // 10)
        画布 = Image.new("RGB", (im.width + pad * 2, im.height + pad * 2), "white")
        画布.paste(im, (pad, pad))
        画布.save(路径)
    except Exception:                    # noqa: BLE001 —— 没有 PIL/图像坏了就存原图
        with open(路径, "wb") as f:
            f.write(raw)
    try:  # 二维码等于一次登录凭据，只给当前用户读
        os.chmod(路径, 0o600)
    except OSError:
        pass
    return 路径


def 等待(session, ctx, 图, 超时):
    """等扫码/确认；过期自动刷新并重存。返回 True 表示已登录。"""
    t0 = time.time()
    已提示 = False
    while time.time() - t0 < 超时:
        time.sleep(2)
        _fid, ctx = 登录框(session)
        if ctx is None:
            return True
        if 求值(session, ctx, "(()=>{const e=document.querySelector('div.qr-expired');"
                              "return !!(e&&e.offsetParent)})()"):
            print("二维码过期，正在刷新…", flush=True)
            box = 求值(session, ctx, "(()=>{const b=document.querySelector('div.qr-wrap');"
                                     "if(!b)return null;const r=b.getBoundingClientRect();"
                                     "return {x:r.x+r.width/2,y:r.y+r.height/2}})()")
            if box:
                点(session, box["x"], box["y"])
            src = 取二维码(session, ctx)
            if src:
                存图(src, 图)
                已提示 = False
                print(f"新二维码: {图}", flush=True)
            continue
        text = 求值(session, ctx, "(document.body.innerText||'')") or ""
        if not 已提示 and "扫码成功" in text:
            print("扫码成功，请在手机上点【确认登录】", flush=True)
            已提示 = True
    return 登录框(session)[1] is None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--等待", action="store_true", dest="等待")
    ap.add_argument("--超时", type=int, default=300)
    ap.add_argument("--图", default=None, help="默认 运行时/日志/登录二维码.png")
    a = ap.parse_args()
    图 = Path(a.图) if a.图 else 默认图()

    session = 连()
    if session is None:
        print("没找到运行中的浏览器（9222/9223），先启动云游戏", file=sys.stderr)
        return 3
    try:
        _fid, ctx = 登录框(session)
        if ctx is None:
            print("当前页面没有登录框（可能已登录或不在登录页）", file=sys.stderr)
            return 3
        src = 取二维码(session, ctx)
        if not src:
            print("没等到二维码图片", file=sys.stderr)
            return 3
        存图(src, 图)
        print(f"二维码: {图}", flush=True)
        if not a.等待:
            return 0
        ok = 等待(session, ctx, 图, a.超时)
        print("已登录" if ok else "等待超时，仍需要扫码", flush=True)
        if ok:
            import 登录态
            登录态.标记已验证("qr")
        return 0 if ok else 4
    finally:
        try:
            session.close()
        except Exception:                # noqa: BLE001 —— 关不上不影响结果
            pass


if __name__ == "__main__":
    sys.exit(main())

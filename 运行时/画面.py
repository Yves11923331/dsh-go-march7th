#!/usr/bin/env python3
"""抓云游戏画面：按 <video> 元素的实际矩形裁剪，避免把白边一起抓进来。

以前写死 clip 1920×1080，但小助手会改视口、云客户端也会重排，
结果抓出来一半是白的。这里先问页面 video 在哪，再按它的矩形截。

被 控制台.py（推流）和 报告.py（截图）共用。
"""
import base64
import json
import urllib.request

CDP_PORTS = (9222, 9223)


def 连():
    """连到正在跑的浏览器；没有就返回 None。"""
    import websocket
    for port in CDP_PORTS:
        try:
            tabs = json.load(urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json", timeout=2))
            pages = [t for t in tabs if t.get("type") == "page"]
            if not pages:
                continue
            return websocket.create_connection(pages[0]["webSocketDebuggerUrl"],
                                               timeout=10, suppress_origin=True,
                                               max_size=32 * 1024 * 1024)
        except Exception:
            continue
    return None


def _call(ws, mid, method, params=None):
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(ws.recv())
        if msg.get("id") == mid:
            if "error" in msg:
                raise RuntimeError(msg["error"])
            return msg.get("result", {})


_矩形 = {"ts": 0.0, "v": None}


def _视频矩形(ws, mid=90):
    """video 元素在视口里的位置；没有 video 就返回 None。缓存 5 秒。"""
    import time
    if time.time() - _矩形["ts"] < 5:
        return _矩形["v"]
    expr = ("(()=>{const v=document.querySelector('video');"
            "if(!v)return null;const r=v.getBoundingClientRect();"
            "if(r.width<10||r.height<10)return null;"
            "return {x:Math.floor(r.x),y:Math.floor(r.y),"
            "w:Math.floor(r.width),h:Math.floor(r.height)}})()")
    try:
        r = _call(ws, mid, "Runtime.evaluate",
                  {"expression": expr, "returnByValue": True})
        val = r.get("result", {}).get("value")
    except Exception:
        val = None
    _矩形.update(ts=time.time(), v=val)
    return val


def 抓帧(ws, 质量=55, 最宽=960):
    """抓一帧 JPEG bytes；失败返回 None。"""
    rect = _视频矩形(ws)
    if rect:
        w = max(rect["w"], 1)
        clip = {"x": rect["x"], "y": rect["y"], "width": w, "height": max(rect["h"], 1),
                "scale": min(1.0, 最宽 / w)}
    else:
        clip = {"x": 0, "y": 0, "width": 1920, "height": 1080, "scale": 0.5}
    try:
        r = _call(ws, 91, "Page.captureScreenshot",
                  {"format": "jpeg", "quality": 质量, "clip": clip})
        return base64.b64decode(r["data"])
    except Exception:
        return None


def 点击(fx, fy):
    """按画面比例点一下：fx/fy 是 0~1，相对 video 矩形；返回是否成功。

    给控制台「主动介入」用：用户自己看画面点，坐标由人决定，不做任何识别。
    """
    ws = 连()
    if not ws:
        return False
    try:
        rect = _视频矩形(ws)
        if not rect or rect["w"] < 10 or rect["h"] < 10:
            return False
        x = rect["x"] + max(0.0, min(1.0, float(fx))) * rect["w"]
        y = rect["y"] + max(0.0, min(1.0, float(fy))) * rect["h"]
        base = {"x": x, "y": y, "button": "left", "clickCount": 1,
                "pointerType": "mouse"}
        mid = 92
        for kind, extra in (("mouseMoved", {"buttons": 0}),
                            ("mousePressed", {"buttons": 1}),
                            ("mouseReleased", {"buttons": 0})):
            _call(ws, mid, "Input.dispatchMouseEvent", dict(base, type=kind, **extra))
            mid += 1
        return True
    except Exception:
        return False
    finally:
        try:
            ws.close()
        except Exception:
            pass


def 单帧(质量=60, 最宽=960):
    ws = 连()
    if not ws:
        return None
    try:
        return 抓帧(ws, 质量, 最宽)
    finally:
        try:
            ws.close()
        except Exception:
            pass

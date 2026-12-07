#!/usr/bin/env python3
"""抓云游戏画面：按 <video> 元素的实际矩形裁剪，避免把白边一起抓进来。

以前写死 clip 1920×1080，但小助手会改视口、云客户端也会重排，
结果抓出来一半是白的。这里先问页面 video 在哪，再按它的矩形截。

被 控制台.py（推流）和 报告.py（截图）共用。
"""
import base64
import json
import time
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


def _视频矩形(ws, mid=90, 强制=False):
    """video 元素在视口里的位置；没有 video 就返回 None。缓存 5 秒（强制时现问）。"""
    import time
    if not 强制 and time.time() - _矩形["ts"] < 5:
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


def _视口(ws, mid=93):
    """视口矩形（CSS 像素）。没有 video 时抓帧和点击都按它算，坐标才对得上。"""
    try:
        r = _call(ws, mid, "Runtime.evaluate",
                  {"expression": "({x:0,y:0,w:innerWidth,h:innerHeight})",
                   "returnByValue": True})
        v = r.get("result", {}).get("value")
        if v and float(v.get("w") or 0) >= 100 and float(v.get("h") or 0) >= 100:
            return v
    except Exception:
        pass
    return None


def _画面区域(ws, 强制=False):
    """点击和抓帧共用：优先 video 实际矩形，没有 video 退回视口。

    以前点击只认 video，读不到就 409：画面能看（抓帧有全屏兜底）却点不动。
    """
    rect = _视频矩形(ws, 强制=强制)
    if rect and rect.get("w", 0) >= 10 and rect.get("h", 0) >= 10:
        return rect
    return _视口(ws)


def 抓帧(ws, 质量=55, 最宽=960):
    """抓一帧 JPEG bytes；失败返回 None。"""
    rect = _画面区域(ws)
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


def 点击(fx, fy, 按住=0, 到=None):
    """按画面比例点一下：fx/fy 是 0~1，相对 video 矩形（没有 video 就相对视口）。

    给控制台「主动介入」用：用户自己看画面点，坐标由人决定，不做任何识别。
    按住：毫秒，按住再松（开菜单/长按交互）。
    到：(fx, fy)，从起点拖到终点（转视角/拖进度条）。
    返回 (是否点到, 说明)：说明会写进控制台日志，失败时也回给页面显示。
    """
    ws = 连()
    if not ws:
        return False, "连不上浏览器（9222/9223 都没响应）"
    try:
        # 后台标签页收不到输入事件，先拉到前台；老版本不支持也不致命。
        try:
            _call(ws, 88, "Page.bringToFront")
        except Exception:
            pass
        rect = _画面区域(ws, 强制=True)
        if not rect:
            return False, "读不到画面区域（没有 video，视口也没读出来）"

        def 位置(比例x, 比例y):
            return (rect["x"] + max(0.0, min(1.0, float(比例x))) * rect["w"],
                    rect["y"] + max(0.0, min(1.0, float(比例y))) * rect["h"])

        x, y = 位置(fx, fy)

        def 发(mid, 类型, px, py, 键="left", 按下=0):
            _call(ws, mid, "Input.dispatchMouseEvent", {
                "type": 类型, "x": px, "y": py, "button": 键, "buttons": 按下,
                "clickCount": 0 if 类型 == "mouseMoved" else 1,
                "pointerType": "mouse",
            })

        if 到 is not None:
            tx, ty = 位置(到[0], 到[1])
            发(92, "mouseMoved", x, y, "none", 0)
            发(93, "mousePressed", x, y, "left", 1)
            for i in range(1, 9):          # 分步移动，游戏才认得出是拖动
                发(93 + i, "mouseMoved", x + (tx - x) * i / 8, y + (ty - y) * i / 8, "left", 1)
                time.sleep(0.02)
            发(102, "mouseReleased", tx, ty, "left", 0)
            return True, f"拖 {x:.0f},{y:.0f} → {tx:.0f},{ty:.0f}"

        发(92, "mouseMoved", x, y, "none", 0)
        发(93, "mousePressed", x, y, "left", 1)
        if 按住:
            time.sleep(min(float(按住), 5000) / 1000)   # 长按
        发(94, "mouseReleased", x, y, "left", 0)
        说明 = f"按 {按住}ms" if 按住 else "点一下"
        return True, f"{说明} {x:.0f},{y:.0f}（区域 {rect['w']}×{rect['h']}）"
    except Exception as e:
        return False, f"CDP 失败：{type(e).__name__}: {e}"
    finally:
        try:
            ws.close()
        except Exception:
            pass


# 只开放游戏里常用的几个键；不发任意键，避免这里变成键盘输入器。
_按键表 = {
    "Escape": ("Escape", 27), "Enter": ("Enter", 13), "Space": ("Space", 32),
    "Tab": ("Tab", 9), "F": ("KeyF", 70), "W": ("KeyW", 87), "A": ("KeyA", 65),
    "S": ("KeyS", 83), "D": ("KeyD", 68), "1": ("Digit1", 49),
    "2": ("Digit2", 50), "3": ("Digit3", 51),
}


def 按键(名称):
    """给画面发一个按键（白名单）。返回 (是否发出, 说明)。

    云游戏客户端只认 video/canvas 上的键盘，所以先把焦点给它。
    """
    if 名称 not in _按键表:
        return False, f"不支持的键：{名称}"
    ws = 连()
    if not ws:
        return False, "连不上浏览器（9222/9223 都没响应）"
    try:
        try:
            _call(ws, 86, "Runtime.evaluate", {
                "expression": "(()=>{const v=document.querySelector('video')||"
                              "document.querySelector('canvas');"
                              "if(v){v.tabIndex=-1;v.focus();}return 1})()",
                "returnByValue": True})
        except Exception:
            pass
        code, vk = _按键表[名称]
        for 类型 in ("rawKeyDown", "keyUp"):
            _call(ws, 87, "Input.dispatchKeyEvent", {
                "type": 类型, "key": 名称, "code": code,
                "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk,
            })
        return True, f"按键 {名称}"
    except Exception as e:
        return False, f"CDP 失败：{type(e).__name__}: {e}"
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

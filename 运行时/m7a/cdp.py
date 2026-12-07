"""CDP（Chrome DevTools Protocol）客户端：连一次浏览器，按需发命令。

旧代码在 6 个文件里各写一遍 `urllib /json → websocket.create_connection →
send/recv 等 id`，超时、异常、关闭的写法各不相同。这里只有一份。

坐标有两种语义，不要混：
- `click_area_ratio`：相对 <video> 实际矩形（没有 video 就退回视口）——控制台点图用；
- `click_viewport_ratio`：相对 innerWidth/innerHeight——跑任务.py 的画面兜底用。
"""
from __future__ import annotations

import base64
import json
import socket
import time
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterable, Protocol, Sequence

DEFAULT_PORTS: tuple[int, ...] = (9222, 9223)
# 抓帧是 base64 大包，默认 1MB 上限会直接断线。
MAX_FRAME = 32 * 1024 * 1024


class CdpError(RuntimeError):
    """连不上、命令报错、连接中断。"""


class Transport(Protocol):
    def send(self, payload: str) -> None: ...
    def recv(self) -> str | bytes: ...
    def settimeout(self, value: float | None) -> None: ...
    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def usable(self) -> bool:
        return self.w >= 10 and self.h >= 10

    def point(self, fx: float, fy: float) -> tuple[float, float]:
        fx = max(0.0, min(1.0, float(fx)))
        fy = max(0.0, min(1.0, float(fy)))
        return self.x + fx * self.w, self.y + fy * self.h

    @classmethod
    def from_value(cls, value: Any) -> "Rect | None":
        if not isinstance(value, dict):
            return None
        try:
            rect = cls(float(value.get("x") or 0), float(value.get("y") or 0),
                       float(value.get("w") or 0), float(value.get("h") or 0))
        except (TypeError, ValueError):
            return None
        return rect if rect.usable else None


KEYS: dict[str, tuple[str, int]] = {
    "Escape": ("Escape", 27), "Enter": ("Enter", 13), "Space": ("Space", 32),
    "Tab": ("Tab", 9), "F": ("KeyF", 70), "W": ("KeyW", 87), "A": ("KeyA", 65),
    "S": ("KeyS", 83), "D": ("KeyD", 68), "1": ("Digit1", 49),
    "2": ("Digit2", 50), "3": ("Digit3", 51),
}


class Session:
    """一个页面连接。所有命令同步发、按 id 收。"""

    def __init__(self, transport: Transport) -> None:
        self._t = transport
        self._id = 0
        self._rect: tuple[float, Rect | None] = (0.0, None)

    # -- 基础 --
    def call(self, method: str, params: dict[str, Any] | None = None, *,
             timeout: float = 10.0) -> dict[str, Any]:
        self._id += 1
        mid = self._id
        try:
            self._t.settimeout(timeout)
            self._t.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            while True:
                raw = self._t.recv()
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", "replace")
                msg = json.loads(raw)
                if msg.get("id") != mid:
                    continue                      # 别的事件/旧响应
                if "error" in msg:
                    raise CdpError(str(msg["error"]))
                return msg.get("result", {}) or {}
        except CdpError:
            raise
        except socket.timeout as exc:
            raise CdpError(f"{method} 超时：{exc}") from exc
        except Exception as exc:          # websocket 自己的异常不继承 OSError，统一折成 CdpError
            raise CdpError(f"{method} 失败：{type(exc).__name__}: {exc}") from exc

    def evaluate(self, expression: str, *, timeout: float = 10.0) -> Any:
        result = self.call("Runtime.evaluate",
                           {"expression": expression, "returnByValue": True}, timeout=timeout)
        if result.get("exceptionDetails"):
            raise CdpError(str(result["exceptionDetails"])[:200])
        return (result.get("result") or {}).get("value")

    def close(self) -> None:
        try:
            self._t.close()
        except Exception:                          # noqa: BLE001 —— 关不上也不影响流程
            pass

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # -- 画面区域 --
    def viewport(self) -> Rect | None:
        try:
            value = self.evaluate("({x:0,y:0,w:innerWidth,h:innerHeight})")
        except CdpError:
            return None
        return Rect.from_value(value)

    def video_rect(self, *, force: bool = False) -> Rect | None:
        ts, cached = self._rect
        if not force and time.time() - ts < 5:
            return cached
        expr = ("(()=>{const v=document.querySelector('video');"
                "if(!v)return null;const r=v.getBoundingClientRect();"
                "return {x:Math.floor(r.x),y:Math.floor(r.y),"
                "w:Math.floor(r.width),h:Math.floor(r.height)}})()")
        try:
            rect = Rect.from_value(self.evaluate(expr))
        except CdpError:
            rect = None
        self._rect = (time.time(), rect)
        return rect

    def area(self, *, force: bool = False) -> Rect | None:
        """点击/抓帧的区域：video 优先，没有就视口。"""
        return self.video_rect(force=force) or self.viewport()

    def bring_to_front(self) -> None:
        try:
            self.call("Page.bringToFront", timeout=2.0)
        except CdpError:
            pass

    # -- 输入 --
    def _mouse(self, kind: str, x: float, y: float, *, button: str = "left",
               buttons: int = 0, click_count: int = 1) -> None:
        self.call("Input.dispatchMouseEvent", {
            "type": kind, "x": x, "y": y, "button": button, "buttons": buttons,
            "clickCount": click_count, "pointerType": "mouse",
        })

    def click_point(self, x: float, y: float, *, hold_ms: int = 0) -> None:
        self._mouse("mouseMoved", x, y, button="none", buttons=0, click_count=0)
        self._mouse("mousePressed", x, y, buttons=1)
        if hold_ms:
            time.sleep(min(int(hold_ms), 5000) / 1000)
        self._mouse("mouseReleased", x, y, buttons=0)

    def drag_point(self, x: float, y: float, tx: float, ty: float, *,
                   steps: int = 8, step_sleep: float = 0.02) -> None:
        self._mouse("mouseMoved", x, y, button="none", buttons=0, click_count=0)
        self._mouse("mousePressed", x, y, buttons=1)
        for i in range(1, max(2, steps) + 1):
            self._mouse("mouseMoved", x + (tx - x) * i / steps,
                        y + (ty - y) * i / steps, buttons=1)
            time.sleep(step_sleep)
        self._mouse("mouseReleased", tx, ty, buttons=0)

    def click_area_ratio(self, fx: float, fy: float, *, hold_ms: int = 0,
                         drag_to: tuple[float, float] | None = None,
                         rect: Rect | None = None) -> tuple[bool, str]:
        """点/拖：比例相对画面区域。返回 (成功, 人话)。"""
        area = rect or self.area(force=True)
        if area is None:
            return False, "读不到画面区域（没有 video，视口也没读出来）"
        self.bring_to_front()
        x, y = area.point(fx, fy)
        try:
            if drag_to is not None:
                tx, ty = area.point(*drag_to)
                self.drag_point(x, y, tx, ty)
                return True, f"拖 {x:.0f},{y:.0f} → {tx:.0f},{ty:.0f}"
            self.click_point(x, y, hold_ms=hold_ms)
            verb = f"按住 {hold_ms}ms" if hold_ms else "点一下"
            return True, f"{verb} {x:.0f},{y:.0f}（区域 {area.w:.0f}×{area.h:.0f}）"
        except CdpError as exc:
            return False, f"CDP 失败：{exc}"

    def click_viewport_ratio(self, points: Sequence[tuple[float, float]], *,
                             gap: float = 0.3) -> bool:
        """按视口比例点一串位置（画面兜底用，和点击比例坐标不是一回事）。"""
        viewport = self.viewport()
        if viewport is None:
            return False
        try:
            for fx, fy in points:
                x, y = fx * viewport.w, fy * viewport.h
                self.click_point(x, y)
                time.sleep(gap)
            return True
        except CdpError:
            return False

    def press_key(self, name: str) -> tuple[bool, str]:
        """只发白名单里的游戏键；先把焦点给 video/canvas。"""
        if name not in KEYS:
            return False, f"不支持的键：{name}"
        try:
            self.evaluate(
                "(()=>{const v=document.querySelector('video')||"
                "document.querySelector('canvas');if(v){v.tabIndex=-1;v.focus();}return 1})()")
            code, vk = KEYS[name]
            for kind in ("rawKeyDown", "keyUp"):
                self.call("Input.dispatchKeyEvent", {
                    "type": kind, "key": name, "code": code,
                    "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk,
                })
            return True, f"按键 {name}"
        except CdpError as exc:
            return False, f"CDP 失败：{exc}"

    # -- 抓帧 --
    def screenshot_jpeg(self, *, quality: int = 55, max_width: int = 960) -> bytes | None:
        area = self.area()
        if area is not None:
            clip = {"x": area.x, "y": area.y, "width": max(area.w, 1),
                    "height": max(area.h, 1), "scale": min(1.0, max_width / max(area.w, 1))}
        else:
            clip = {"x": 0, "y": 0, "width": 1920, "height": 1080, "scale": 0.5}
        try:
            result = self.call("Page.captureScreenshot",
                               {"format": "jpeg", "quality": quality, "clip": clip},
                               timeout=15.0)
            return base64.b64decode(result["data"])
        except (CdpError, KeyError, ValueError):
            return None


def _ws_transport(url: str, timeout: float) -> Transport:
    import websocket
    return websocket.create_connection(
        url, timeout=timeout, suppress_origin=True, max_size=MAX_FRAME)


def has_page(ports: Iterable[int] = DEFAULT_PORTS, *, timeout: float = 2.0) -> bool:
    """浏览器开着且有页面标签（只看 HTTP 探活，不建 WebSocket）。"""
    for port in ports:
        try:
            tabs = json.load(urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json", timeout=timeout))
        except (OSError, ValueError):
            continue
        if any(isinstance(t, dict) and t.get("type") == "page" for t in tabs):
            return True
    return False


def connect(ports: Iterable[int] = DEFAULT_PORTS, *, timeout: float = 2.0,
            recv_timeout: float = 10.0) -> Session | None:
    """连到第一个有页面标签的端口；都没有返回 None。"""
    for port in ports:
        try:
            tabs = json.load(urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json", timeout=timeout))
        except (OSError, ValueError):
            continue
        pages = [t for t in tabs if isinstance(t, dict) and t.get("type") == "page"]
        if not pages or not pages[0].get("webSocketDebuggerUrl"):
            continue
        try:
            return Session(_ws_transport(pages[0]["webSocketDebuggerUrl"], recv_timeout))
        except Exception:                          # noqa: BLE001 —— 换下一个端口
            continue
    return None

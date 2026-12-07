#!/usr/bin/env python3
"""抓云游戏画面：兼容入口，实现在 `m7a/cdp.py`。

保留这些旧名字，是因为控制台、报告、陪跑、探针都按它们调用：
  `连()` → Session；`抓帧(ws)` / `点击(fx, fy)` / `按键(名称)` / `单帧()`

新代码直接用 `m7a.cdp`。坐标语义：这里的比例相对 <video> 矩形（没有就退回视口）。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from m7a import cdp  # noqa: E402


def 连():
    return cdp.connect()


def _call(ws, _mid, method, params=None):
    """旧签名（带自增 id）；新 Session 自己管 id。"""
    return ws.call(method, params or {})


def 抓帧(ws, 质量=55, 最宽=960):
    return ws.screenshot_jpeg(quality=质量, max_width=最宽)


def 单帧(质量=60, 最宽=960):
    ws = cdp.connect()
    if ws is None:
        return None
    try:
        return ws.screenshot_jpeg(quality=质量, max_width=最宽)
    finally:
        ws.close()


def 点击(fx, fy, 按住=0, 到=None):
    ws = cdp.connect()
    if ws is None:
        return False, "连不上浏览器（9222/9223 都没响应）"
    try:
        return ws.click_area_ratio(fx, fy, hold_ms=按住, drag_to=到)
    finally:
        ws.close()


def 按键(名称):
    ws = cdp.connect()
    if ws is None:
        return False, "连不上浏览器（9222/9223 都没响应）"
    try:
        return ws.press_key(名称)
    finally:
        ws.close()


if __name__ == "__main__":
    data = 单帧()
    print(f"{len(data)} bytes" if data else "抓不到画面")

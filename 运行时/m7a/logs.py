"""日志：找最新一份、读尾巴、从上次位置继续读。

面板、控制台、报告、陪跑以前各写一份「只读尾部 N KB」的实现，阈值还不一样。
这里收成一份，参数显式传。
"""
from __future__ import annotations

import os
from pathlib import Path

# 面板/控制台看到「需要人动手」的标记。顺序有意义：同一条日志里
# 先匹配越具体的状态（协议 > 扫码 > 失败 > 完成）。
ATTENTION_MARKERS: tuple[tuple[str, str], ...] = (
    ("需要你本人确认协议", "consent"),
    ("登录态失效：需要扫码", "login"),
    ("[没跑起来]", "failed"),
    ("结束：", "done"),
)


def latest(log_dir: str | Path, *, exclude: tuple[str, ...] = ("控制台.log",)) -> Path | None:
    """目录里最新的任务日志；没有就 None。"""
    d = Path(log_dir)
    if not d.is_dir():
        return None
    try:
        files = [p for p in d.glob("*.log") if p.name not in exclude]
        return max(files, key=lambda p: p.stat().st_mtime) if files else None
    except OSError:
        return None


def tail(path: str | Path | None, *, lines: int = 60, max_bytes: int = 256 * 1024,
         width: int = 200) -> list[str]:
    """读文件尾部：不把几十 MB 的日志整份读进来。

    从中间截断时丢掉第一行（它可能只读到半行）；空行不要。
    """
    if path is None:
        return []
    p = Path(path)
    try:
        with p.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - max_bytes))
            data = fh.read()
    except OSError:
        return []
    text_lines = data.decode("utf-8", "replace").splitlines()
    if size > max_bytes and text_lines:
        text_lines = text_lines[1:]
    return [line.rstrip("\r")[:width] for line in text_lines if line.strip()][-lines:]


def attention(lines: list[str]) -> str:
    """从尾巴判断用户要不要动手：consent / login / failed / done / ''。"""
    for line in reversed(lines):
        for marker, value in ATTENTION_MARKERS:
            if marker in line:
                return value
    return ""


class Follower:
    """按偏移增量读一个正在写的日志文件。

    文件被截断/轮转（size 小于偏移）时自动回到开头，不会卡死。
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.offset = 0

    def skip_to_end(self) -> None:
        """从「现在」开始跟：把偏移移到文件末尾（不把旧内容当成新事件）。"""
        try:
            with self.path.open("r", encoding="utf-8", errors="replace") as fh:
                fh.seek(0, os.SEEK_END)
                self.offset = fh.tell()
        except OSError:
            self.offset = 0

    def read_new(self) -> list[str]:
        try:
            with self.path.open("r", encoding="utf-8", errors="replace") as fh:
                size = fh.seek(0, os.SEEK_END)
                if size < self.offset:
                    self.offset = 0
                fh.seek(self.offset)
                chunk = fh.read()
                self.offset = fh.tell()
        except OSError:
            return []
        return [line for line in chunk.splitlines() if line.strip()]

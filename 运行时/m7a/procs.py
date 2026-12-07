"""进程与端口：找带标记的浏览器、判断端口、按进程组优雅结束。

`/proc` 扫描在旧代码里出现了 5 次（跑任务、预热、清理、报告、插件 JS），
标记字符串也各写一遍。这里收成一处。
"""
from __future__ import annotations

import os
import signal
import socket
import time
from pathlib import Path
from typing import Protocol

BROWSER_TAG = "--march-7th-assistant-sr-cloud-game"


class _Process(Protocol):
    pid: int
    def poll(self) -> int | None: ...


def pids_matching(needle: str, *, proc_root: str | Path = "/proc") -> list[int]:
    """命令行里包含 needle 的进程（按 pid 排序，结果稳定）。"""
    root = Path(proc_root)
    hits: list[int] = []
    try:
        names = os.listdir(root)
    except OSError:
        return hits
    for name in names:
        if not name.isdigit():
            continue
        try:
            cmd = (root / name / "cmdline").read_bytes().replace(b"\0", b" ")
        except OSError:
            continue
        if needle.encode() in cmd:
            hits.append(int(name))
    return sorted(hits)


def tagged_browser_pids(*, proc_root: str | Path = "/proc") -> list[int]:
    return pids_matching(BROWSER_TAG, proc_root=proc_root)


def port_free(port: int, host: str = "127.0.0.1") -> bool:
    """能不能 bind。

    必须开 SO_REUSEADDR：上一个 chrome 刚退时端口还在 TIME_WAIT，
    以前会把这几十秒误判成「被占着」，导致跑完一次第二次起不来。
    """
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def wait_gone(pids_fn, *, timeout: float = 10.0, interval: float = 0.5) -> list[int]:
    """等一批进程自己退（最多 timeout 秒），返回还活着的。"""
    end = time.time() + timeout
    hits = pids_fn()
    while hits and time.time() < end:
        time.sleep(interval)
        hits = pids_fn()
    return hits


def terminate_group(proc: _Process | None, *, grace: float = 30.0) -> bool:
    """先 SIGTERM 整个进程组，等 grace 秒；还不退才 SIGKILL。

    返回是否真的走到硬杀。浏览器和小助手都会在 SIGTERM 时落盘 cookie，
    所以硬杀必须留日志、并且只作为最后手段。
    """
    if proc is None or proc.poll() is not None:
        return False
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        return False
    end = time.time() + grace
    while time.time() < end:
        if proc.poll() is not None:
            return False
        time.sleep(0.5)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        return False
    return True

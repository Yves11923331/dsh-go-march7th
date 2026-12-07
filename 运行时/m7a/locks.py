"""单实例锁：`flock` 是「在不在跑」的唯一真相。

锁文件里的 pid 只是给人看的；抢得到锁 = 空闲，抢不到 = 真在跑。
以前有过「用 w 打开先清空、再抢锁」的写法，第二个进程被拒的同时把
正在跑的 pid 抹了，面板就显示空闲——这里用 O_RDWR 打开、抢到之后再截断。
"""
from __future__ import annotations

import fcntl
import os
from dataclasses import dataclass
from pathlib import Path


class LockHeld(RuntimeError):
    def __init__(self, path: Path, pid: int | None = None) -> None:
        self.path = path
        self.pid = pid
        detail = f"（pid {pid}）" if pid else ""
        super().__init__(
            f"已经有一个任务在跑了{detail}。同一账号同时只能一个云会话，否则报 -1034。\n"
            f"要是确定没在跑，删掉锁文件：{path}")


class RunLock:
    """拿锁；拿不到抛 `LockHeld`。用 with 或显式 release。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._fd: int | None = None

    def acquire(self) -> "RunLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise LockHeld(self.path, holder_pid(self.path))
        self._fd = fd
        try:
            os.ftruncate(fd, 0)
            os.write(fd, str(os.getpid()).encode())
            os.fsync(fd)
        except OSError:
            pass
        return self

    def release(self) -> None:
        if self._fd is None:
            return
        try:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(self._fd)
        except OSError:
            pass
        self._fd = None

    def __enter__(self) -> "RunLock":
        return self.acquire()

    def __exit__(self, *_exc: object) -> None:
        self.release()


@dataclass(frozen=True, slots=True)
class Probe:
    running: bool
    pid: int | None = None


def probe(path: str | Path) -> Probe:
    """只读探测：不建文件、不改内容、不抢锁留下来。"""
    p = Path(path)
    if not p.exists():
        return Probe(False, None)
    try:
        fd = os.open(p, os.O_RDONLY)
    except OSError:
        return Probe(False, None)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return Probe(False, None)
    except OSError:
        return Probe(True, holder_pid(p))
    finally:
        os.close(fd)


def holder_pid(path: str | Path) -> int | None:
    """锁文件里的 pid；读不出/不是跑任务进程就当没有。"""
    try:
        pid = int(Path(path).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    if pid <= 0:
        return None
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
    except OSError:
        return None
    return pid if "跑任务.py" in cmd.decode(errors="replace") else None

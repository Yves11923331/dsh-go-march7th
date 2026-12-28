"""运行状态文件：原子读写，坏文件不炸流程。

`.当前任务.json`、`.功耗.json`、`.陪跑.json` 都是「写一半断电也不能坏」的小文件。
旧代码每处各写一遍 `tmp.write_text(...); tmp.replace(...)`，有的没建父目录，
有的没有 fsync；现在只有这里一处。
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Mapping


def read_json(path: str | Path, default: Any = None) -> Any:
    """读 JSON；不存在/损坏/不是对象都返回 default。"""
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return value


def read_object(path: str | Path) -> dict[str, Any]:
    value = read_json(path, {})
    return value if isinstance(value, dict) else {}


def write_json(path: str | Path, value: Any, *, strict: bool = False) -> bool:
    """同目录临时文件 → fsync → os.replace。返回是否写成功。

    strict=False 时吞掉异常：状态写坏了不该让任务失败（跑任务.py 的旧行为）。
    """
    target = Path(path)
    tmp_name = ""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(value, fh, ensure_ascii=False, separators=(",", ":"))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
        return True
    except (OSError, TypeError, ValueError):
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        if strict:
            raise
        return False


class JsonStore:
    """一个小 JSON 文件的门面；`update` 是「读-改-写」的合并语义。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def read(self) -> dict[str, Any]:
        return read_object(self.path)

    def write(self, value: Mapping[str, Any]) -> bool:
        return write_json(self.path, dict(value))

    def update(self, **patch: Any) -> dict[str, Any]:
        current = self.read()
        current.update(patch)
        self.write(current)
        return current

    def clear(self) -> bool:
        try:
            self.path.unlink()
            return True
        except FileNotFoundError:
            return True
        except OSError:
            return False


class TaskState(JsonStore):
    """`运行时/.当前任务.json`：谁在跑、跑的是哪个、上次结果。

    字段名保持中文，插件和旧版本都按这些键读（改名 = 破坏契约）。
    """

    def begin(self, *, no: int | None, name: str, task_id: str, pid: int,
              started: int, source: str, log: str, argv: list[str]) -> dict[str, Any]:
        # 新任务不能继承上一轮的结束时间、退出码或登录预热进程。
        data = dict(号=no, 名=name, id=task_id, pid=pid, 开始=started,
                    来源=source, 日志=log, 参数=list(argv))
        self.write(data)
        return data

    def finish(self, code: int | None, at: int) -> dict[str, Any]:
        return self.update(结束=at, 码=code)


class PowerMode(JsonStore):
    """画质偏好：面板写，跑任务.py 读。"""

    def get(self) -> str:
        data = self.read()
        return "low" if data.get("mode") == "low" else "standard"

    def set(self, mode: str) -> str:
        value = "low" if mode == "low" else "standard"
        self.write({"mode": value})
        return value

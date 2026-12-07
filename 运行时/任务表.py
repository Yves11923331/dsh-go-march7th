#!/usr/bin/env python3
"""任务表（兼容入口）：真正的数据在 `m7a/tasks.py`。

命令行仍然可用：`python3 运行时/任务表.py` 打印序号表。
旧脚本如果还在 `import 任务表`，也能拿到原来的字典结构；新代码请直接用 `m7a.tasks`。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from m7a import tasks as _tasks  # noqa: E402

# 旧形状：中文键，列表 + 三个索引。只读，别在这里改任务。
任务 = [{"号": t.no, "名": t.name, "id": t.task_id, "说明": t.desc,
       "耗时": t.duration, "锁": t.lock} for t in _tasks.TASKS]
额外 = dict(_tasks.EXTRA)
额外锁 = dict(_tasks.EXTRA_LOCKS)
按名 = {t["名"]: t for t in 任务}
按号 = {t["号"]: t for t in 任务}
按id = {t["id"]: t for t in 任务}


def 定位(参数):
    t = _tasks.resolve(参数)
    return (t.name, t.task_id, t.lock) if t else None


def 相近(参数):
    return _tasks.near(参数)


def 列表文本():
    return _tasks.listing()


if __name__ == "__main__":
    print(列表文本())

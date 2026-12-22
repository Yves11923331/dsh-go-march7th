"""仓库内路径的唯一计算口。

以前每个脚本各自拼 `HERE / "本机路径.yaml"`、`HERE.parent / "探针"`，
改目录结构要全仓库搜字符串。现在只有这里知道布局，脚本拿 `Paths`。

`M7A_HOME` 可以覆盖仓库根目录：插件、测试、换机器时不用改代码。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

_PACKAGE_DIR = Path(__file__).resolve().parent
_DEFAULT_REPO = _PACKAGE_DIR.parents[1]          # 运行时/m7a/paths.py → 仓库根


@dataclass(frozen=True, slots=True)
class Paths:
    """一个仓库实例的所有路径。传入的根会被展开、解析成绝对路径。"""

    repo: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "repo", Path(self.repo).expanduser().resolve())

    # -- 运行时目录 --
    @property
    def runtime(self) -> Path:
        return self.repo / "运行时"

    @property
    def config(self) -> Path:
        return self.runtime / "本机路径.yaml"

    @property
    def config_example(self) -> Path:
        return self.runtime / "本机路径.example.yaml"

    @property
    def lock(self) -> Path:
        return self.runtime / ".运行锁"

    @property
    def task_state(self) -> Path:
        return self.runtime / ".当前任务.json"

    @property
    def power(self) -> Path:
        return self.runtime / ".功耗.json"

    @property
    def companion(self) -> Path:
        return self.runtime / ".陪跑.json"

    @property
    def login_verified(self) -> Path:
        """最近一次确认「页面已登录」的时间（只存时间，不存凭证）。"""
        return self.runtime / ".登录验证.json"

    @property
    def source(self) -> Path:
        return self.runtime / ".源.json"

    @property
    def logs(self) -> Path:
        return self.runtime / "日志"

    @property
    def shots(self) -> Path:
        return self.runtime / "截图"

    @property
    def probe_shots(self) -> Path:
        return self.repo / "探针" / "截图"

    @property
    def session_backup(self) -> Path:
        return self.repo / ".session-backup"

    @property
    def private(self) -> Path:
        return self.repo / "私人"

    @property
    def scripts(self) -> Path:
        return self.repo / "脚本"

    @property
    def plugin(self) -> Path:
        return self.repo / "插件" / "dsh-go-march7th"

    def ensure_runtime(self) -> Path:
        """运行时目录不存在就建（日志、截图都写在这里）。"""
        self.runtime.mkdir(parents=True, exist_ok=True)
        return self.runtime


def default() -> Paths:
    """当前仓库：优先 `M7A_HOME`，否则按本文件位置推。"""
    override = os.environ.get("M7A_HOME", "").strip()
    return Paths(Path(override) if override else _DEFAULT_REPO)


def resolve(root: str | os.PathLike[str] | None = None) -> Paths:
    return Paths(Path(root)) if root is not None else default()

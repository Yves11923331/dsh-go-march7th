"""版本号的唯一来源。

发布版本写在 `插件/dsh-go-march7th/package.json`（npm 必须就地有它），
仓库其他位置（面板、体检、任务日志、发版脚本）都从这里读，不手抄第二份。

为什么单独一个模块：以前版本只存在于 git tag 和 package.json 里，
`运行时/` 完全没有版本概念，于是出现过「tag 打了、package.json 还是上一个」
和「面板/体检说不清装的是哪一版」两件事。

约定：只读文件、只调 `git rev-parse`；任何一步失败都返回 `unknown`，不抛异常
（体检、面板要能在一个没有 git、没有 package.json 的环境里照常跑）。
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from . import paths as paths_mod

UNKNOWN = "unknown"

PLUGIN_DIR = "插件"
PACKAGE = "dsh-go-march7th"


def package_file(repo: str | Path | None = None) -> Path:
    """插件 package.json 的位置：仓库里版本的存放处。"""
    base = Path(repo) if repo is not None else paths_mod.default().repo
    return base / PLUGIN_DIR / PACKAGE / "package.json"


def version(repo: str | Path | None = None) -> str:
    """读 package.json 的 version；文件缺失或坏掉返回 `unknown`。"""
    try:
        data = json.loads(package_file(repo).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return UNKNOWN
    v = data.get("version")
    return v if isinstance(v, str) and v else UNKNOWN


def label(repo: str | Path | None = None) -> str:
    """界面上的版本串：`v0.5.1`；读不到就空串——界面上宁可不显示，也不要 `vunknown`。"""
    v = version(repo)
    return "" if v == UNKNOWN else f"v{v}"


def commit(repo: str | Path | None = None) -> str:
    """当前提交的短 sha；不是 git 仓库、没装 git、都返回空串。"""
    base = Path(repo) if repo is not None else paths_mod.default().repo
    try:
        out = subprocess.run(
            ["git", "-C", str(base), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def describe(repo: str | Path | None = None) -> str:
    """给人看的一行：`0.5.0-beta.5 (413dcd2)`；拿不到提交就只给版本号。"""
    v = version(repo)
    c = commit(repo)
    return f"{v} ({c})" if c else v


def is_prerelease(v: str) -> bool:
    """带 `-` 的算试验版：决定 tag 前缀发 Release 勾哪个框、npm 用哪个 tag。"""
    return "-" in v

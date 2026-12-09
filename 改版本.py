#!/usr/bin/env python3
"""改版本号：只在本地改文件，不提交、不推、不发版。

版本号只有一个来源：`插件/dsh-go-march7th/package.json` 的 `version`
（面板、体检、任务日志、网页控制台都从它读，见 `运行时/m7a/version.py`）。
这个脚本只做两件事，顺序固定：

  1) 就地改 package.json 的 version（只动那一行，保留缩进和键顺序）
  2) 在 CHANGELOG.md 的标记行下面插一节

发版（commit / tag / push / Release / npm）仍然走 `发版.sh`；
它第 3 步调的就是这个脚本，别在两处各写一份。

    python3 改版本.py 0.5.1                  # 变更说明取上次 tag 到 HEAD 的提交标题
    python3 改版本.py 0.5.1 --正文=notes.md  # 稳定版：用人写的说明
    python3 改版本.py 0.5.1 --干跑           # 只打印打算改什么

`--发版中` 是给 `发版.sh` 用的：那时已经在发版流程里，不能再提示
「没有提交、没有打 tag，要发版再跑 发版.sh」——那是给手动升版本的人看的。

改完要不要提交由人决定：发版前正式升一次版，或本地先升着看效果，都行。
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
PKG_JSON = REPO / "插件" / "dsh-go-march7th" / "package.json"
CHANGELOG = REPO / "CHANGELOG.md"
MARKER = "<!-- 新版本插入到这里 -->"
SEMVER = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z][0-9A-Za-z.]*)?$")


def 当前版本(path: Path) -> str:
    """读 package.json 的 version；文件坏了直接报错，别猜。"""
    try:
        return str(json.loads(path.read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError) as exc:
        raise SystemExit(f"读不了 {path} 的 version：{exc}")


def 改版本号(新: str, path: Path) -> None:
    """只替换 version 那一行：整份 json 重写会打乱缩进和键顺序，diff 会很难看。"""
    原文 = path.read_text(encoding="utf-8")
    改后, 次数 = re.subn(r'("version"\s*:\s*")[^"]*(")', rf"\g<1>{新}\g<2>", 原文, count=1)
    if 次数 != 1:
        raise SystemExit(f"{path} 里没找到唯一的 version 字段")
    json.loads(改后)        # 改完必须是合法 JSON，否则别往下走
    path.write_text(改后, encoding="utf-8")


def 取正文(正文文件: str | None) -> str:
    """有手写正文就用它；没给就取上次 tag 到 HEAD 的提交标题。"""
    if 正文文件:
        p = Path(正文文件)
        if not p.is_file():
            raise SystemExit(f"找不到正文文件：{正文文件}")
        return p.read_text(encoding="utf-8").strip()
    上次 = subprocess.run(
        ["git", "-C", str(REPO), "describe", "--tags", "--abbrev=0", "--match", "v*"],
        capture_output=True, text=True, check=False,
    ).stdout.strip()
    范围 = f"{上次}..HEAD" if 上次 else "HEAD"
    out = subprocess.run(
        ["git", "-C", str(REPO), "log", "--no-merges", "--format=- %s", 范围],
        capture_output=True, text=True, check=False,
    )
    return out.stdout.strip() if out.returncode == 0 else ""


def 写变更(版本: str, 正文: str, path: Path) -> None:
    """在标记行下面插一节；同一版已经写过就停，别插两份。"""
    原文 = path.read_text(encoding="utf-8")
    if MARKER not in 原文:
        raise SystemExit(f"{path} 里找不到标记行：{MARKER}")
    if re.search(rf"^## v{re.escape(版本)} ", 原文, re.M):
        raise SystemExit(f"{path} 里已经有 v{版本} 这一节了")
    节 = f"## v{版本} · {datetime.date.today().isoformat()}\n\n"
    节 += (正文 if 正文 else "- （这一版没有新提交）") + "\n"
    前半, 后半 = 原文.split(MARKER, 1)
    path.write_text(前半 + MARKER + "\n\n" + 节 + "\n" + 后半.lstrip("\n"), encoding="utf-8")


def 显示(path: Path) -> str:
    """打印用的路径：仓库内的给相对路径，临时目录（单测）给绝对路径。"""
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description="改本地版本号（不提交、不推）")
    p.add_argument("版本", help="新版本，如 0.5.1 或 0.5.1-beta.1")
    p.add_argument("--正文", dest="正文", default=None, help="手写变更说明文件；不给就自动取提交标题")
    p.add_argument("--干跑", action="store_true", help="只打印计划，不改文件")
    p.add_argument("--发版中", dest="发版中", action="store_true",
                   help="被 发版.sh 调用：只报结果，不打印「没提交，去发版」那套提示")
    a = p.parse_args(argv)

    if not SEMVER.match(a.版本):
        raise SystemExit(f"版本号格式不对：{a.版本}（要 1.2.3 或 1.2.3-beta.1 这种）")
    # 路径在调用时读模块变量，不在函数默认值里绑死：单测可以指到临时目录，
    # 不会误改真仓库（初版就是这么把 0.5.1 改回 0.5.0 的）。
    旧 = 当前版本(PKG_JSON)
    if 旧 == a.版本:
        raise SystemExit(f"版本没变，还是 {旧}")

    正文 = 取正文(a.正文)
    print(f"==> {旧} → {a.版本}")
    print(f"  · {显示(PKG_JSON)}：version = {a.版本}")
    print(f"  · {显示(CHANGELOG)}：在标记行下面插 v{a.版本}（{'手写正文' if a.正文 else '提交标题'}）")
    for 行 in (正文 or "- （这一版没有新提交）").splitlines()[:8]:
        print(f"      {行}")
    if a.干跑:
        print("==> 干跑：什么都没改")
        return 0

    改版本号(a.版本, PKG_JSON)
    写变更(a.版本, 正文, CHANGELOG)
    print(f"==> 已改：{旧} → {a.版本}")
    if not a.发版中:
        print("  · 没有提交、没有打 tag、没有推；要发版再跑 bash 发版.sh " + a.版本)
        print("  · 面板/网页控制台/任务日志都从这里读版本，不用别处再改")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

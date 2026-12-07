#!/usr/bin/env python3
"""查上游漂移：小助手换了提交、依赖出了新版本。

长期维护最怕的不是自己坏，是**外面变了没人知道**：任务 id、配置键、注入参数
都跟着小助手走。这个脚本只做一件事——把「我们记的」和「上游现在的」摆在一起。

    python3 运行时/查上游.py           # 给人看
    python3 运行时/查上游.py --json    # 给 CI / 定时任务用
    python3 运行时/查上游.py --离线    # 只解析本地文件，不联网

它不是体检：**不判断谁对谁错，不改任何东西**。漂移只说明
「该按 改代码前必读.md 第 8 节重核一遍假设了」。

退出码恒为 0（报告工具）；有没有漂移看 JSON 里的 `drift`。
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

from m7a import paths  # noqa: E402

清单文件 = "依赖清单.yaml"
小助手版本文件 = "运行时/小助手版本.yaml"
UA = "dsh-go-march7th-upstream-check"

_PIN = re.compile(r'^\s*-\s*"?([A-Za-z0-9_.\-]+)(?:\[[^\]]+\])?"?==([^"\s#]+)"?')


@dataclass(frozen=True, slots=True)
class Pin:
    name: str
    version: str


def 读pip清单(text: str) -> list[Pin]:
    """只取 `packages: pip:` 这一段里的 `名字==版本`。

    不进这一段去 grep 全文件：`browser:` 里也有 version 字段，混进来会误报。
    """
    out: list[Pin] = []
    在段内 = False
    for line in text.splitlines():
        if re.match(r"^\s{2}pip:\s*$", line):
            在段内 = True
            continue
        if not 在段内:
            continue
        if line.strip() == "" or line.lstrip().startswith("#"):
            continue
        # 段结束：回到 2 空格缩进的键（`  check:` 之类）
        if line.startswith("  ") and not line.startswith("    "):
            break
        m = _PIN.match(line)
        if m:
            out.append(Pin(m.group(1), m.group(2)))
    return out


def 读小助手版本(text: str) -> dict:
    """`运行时/小助手版本.yaml` 只有两个键，手写解析比引 YAML 依赖划算。"""
    data: dict[str, str] = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if ":" not in line or line.startswith("-"):
            continue
        k, v = line.split(":", 1)
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def 漂移(记录: str, 最新: str) -> bool:
    """记录的是短 sha，和上游全长 sha 比前缀；任一边为空视为「不知道」，不算漂移。"""
    if not 记录 or not 最新:
        return False
    return not 最新.lower().startswith(记录.lower())


def _取json(url: str, timeout: float = 20.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Acceptable": "application/json",
                                              "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def 上游最新提交(仓库url: str, 取json=_取json) -> str:
    """取默认分支最新提交的 sha；`https://github.com/owner/name` 形式。"""
    m = re.search(r"github\.com/([^/]+/[^/#?]+)", 仓库url)
    if not m:
        raise ValueError(f"看不懂的上游地址：{仓库url}")
    data = 取json(f"https://api.github.com/repos/{m.group(1)}/commits?per_page=1")
    return str(data[0]["sha"]) if data else ""


def pypi最新(name: str, 取json=_取json) -> str:
    return str(取json(f"https://pypi.org/pypi/{name}/json").get("info", {}).get("version", ""))


def 报告(repo: Path | None = None, *, 取json=_取json, 联网: bool = True) -> dict:
    repo = Path(repo) if repo else paths.default().repo
    清单原文 = (repo / 清单文件).read_text(encoding="utf-8")
    版本原文 = (repo / 小助手版本文件).read_text(encoding="utf-8")
    记录 = 读小助手版本(版本原文)
    上游地址 = "https://github.com/moesnow/March7thAssistant"
    找地址 = re.search(r"^upstream:.*?repo:\s*(\S+)", 清单原文, re.S | re.M)
    if 找地址:
        上游地址 = 找地址.group(1)

    结果: dict = {
        "upstream": {"repo": 上游地址, "recorded": 记录.get("commit", ""),
                     "recordedDate": 记录.get("date", ""), "latest": ""},
        "pins": [],
        "drift": False,
        "errors": [],
    }

    最新提交 = ""
    if 联网:
        try:
            最新提交 = 上游最新提交(上游地址, 取json)
        except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError) as e:
            结果["errors"].append(f"取上游提交失败：{type(e).__name__}: {e}"[:160])
    结果["upstream"]["latest"] = 最新提交
    结果["upstream"]["drifted"] = 漂移(结果["upstream"]["recorded"], 最新提交)

    for pin in 读pip清单(清单原文):
        行 = {"name": pin.name, "recorded": pin.version, "latest": "", "drifted": False}
        if 联网:
            try:
                行["latest"] = pypi最新(pin.name, 取json)
            except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
                结果["errors"].append(f"{pin.name}：{type(e).__name__}"[:160])
        行["drifted"] = bool(行["latest"]) and 行["latest"] != pin.version
        结果["pins"].append(行)

    结果["drift"] = 结果["upstream"]["drifted"] or any(p["drifted"] for p in 结果["pins"])
    return 结果


def 打印(结果: dict) -> None:
    up = 结果["upstream"]
    print(f"上游小助手：{up['repo']}")
    记录 = up["recorded"] or "（没记）"
    最新 = up["latest"][:7] if up["latest"] else "（没取到）"
    print(f"  本仓库验证过：{记录}（{up['recordedDate'] or '无日期'}）")
    print(f"  上游现在：    {最新}" + ("   ← 变了，重核任务表/配置键/接管契约" if up["drifted"] else ""))

    print(f"\n依赖 pin：{len(结果['pins'])} 个" + ("" if 结果["pins"] else "（清单里没解析到）"))
    for p in 结果["pins"]:
        if p["latest"] and p["drifted"]:
            print(f"  {p['name']:<24} {p['recorded']:<10} → {p['latest']}")
    if not any(p["drifted"] for p in 结果["pins"]):
        print("  （都还是记的那个版本，或离线没查）")

    if 结果["errors"]:
        print("\n没取到的（不影响结论）：")
        for e in 结果["errors"][:10]:
            print(f"  · {e}")

    print("\n结论：" + ("有漂移，按 改代码前必读.md 第 8 节逐项重核" if 结果["drift"]
                       else "没发现漂移"))


def 正文(结果: dict) -> str:
    """把一份 --json 报告渲染成 GitHub issue 正文（markdown）。

    放在这里而不是 workflow 里：heredoc 进了 YAML 块就要求缩进对齐，
    很容易写成解析不了的 YAML；纯函数还能被单测覆盖。
    """
    up = 结果["upstream"]
    行 = [f"## {datetime.date.today().isoformat()} 周检", ""]
    行.append(f"- 小助手：本仓库验证过 `{up['recorded'] or '未记录'}`，上游当前 "
              f"`{(up['latest'] or '?')[:7]}`" + ("（**变了**）" if up["drifted"] else "（没变）"))
    变 = [p for p in 结果["pins"] if p["drifted"]]
    行.append(f"- 依赖：{len(变)}/{len(结果['pins'])} 个有新版本")
    行.append("")
    if 变:
        行 += ["| 依赖 | 记的 | 最新 |", "|---|---|---|"]
        行 += [f"| {p['name']} | {p['recorded']} | {p['latest']} |" for p in 变]
        行.append("")
    行.append("处理方式：按 `改代码前必读.md` 第 8 节**逐项重核**"
              "（任务表 / 配置键 / 接管契约 / 注入键），复验通过后再更新 "
              "`运行时/小助手版本.yaml` 与 `依赖清单.yaml`。"
              "**不要为了「跟上版本」直接升依赖**——先确认它没破坏云游戏那条链路。")
    return "\n".join(行)


def main() -> int:
    ap = argparse.ArgumentParser(description="查小助手与依赖的上游漂移（只报告，不改东西）")
    ap.add_argument("--json", action="store_true", help="输出 JSON，给 CI 用")
    ap.add_argument("--离线", dest="离线", action="store_true", help="只解析本地文件，不联网")
    ap.add_argument("--仓库", default=None, help="仓库根目录，默认就是本仓库")
    ap.add_argument("--正文", metavar="报告.json", default=None,
                    help="把某份 --json 报告渲染成 issue 正文，不走网络")
    args = ap.parse_args()

    if args.正文:
        print(正文(json.loads(Path(args.正文).read_text(encoding="utf-8"))))
        return 0

    结果 = 报告(Path(args.仓库) if args.仓库 else None, 联网=not args.离线)
    if args.json:
        print(json.dumps(结果, ensure_ascii=False, indent=1))
    else:
        打印(结果)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

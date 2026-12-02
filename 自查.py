#!/usr/bin/env python3
"""提交前自查：只扫「将要进仓库的文件」，查凭证值 / 手机号 / UID / 宿主品牌。

为什么不用一行 grep：
  以前那条命令要整份排除文档，结果文档里埋了真凭证也报「干净」。
  这里改成扫 `git ls-files -c -o --exclude-standard`——正好等于「下次 commit 会带上」
  的文件集合，规则文档一起扫，不用排除谁。
  字段名照写（`ltoken` 这种），只有**字段名后面跟着值**才算命中。

用法:
    python3 自查.py          # 有硬命中就退出码 1
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SELF = Path(__file__).resolve().name

# (说明, 正则, 是否阻断)
规则 = [
    ("凭证字段被赋了值",
     re.compile(r"(ltoken|ltoken_v2|ltuid_v2|cookie_token|account_mid_v2)"
                r"\s*[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9+/=_\-]{8,}"), True),
    ("疑似手机号",
     re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), True),
    ("疑似 UID",
     re.compile(r"UID\s*[:：=]?\s*\d{6,}"), True),
    ("API Key / 令牌",
     re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"
                r"|Bearer\s+[A-Za-z0-9_\-\.]{16,}"
                r"|(api[_-]?key|apikey|access[_-]?token)\s*[\"']?\s*[:=]\s*\S{8,}",
                re.I), True),
    ("Authorization 头",
     # 认证方案关键字单独也算命中（Bearer/Basic/Digest 后面的令牌可能很短）
     re.compile(r"Authorization\s*:\s*(Basic|Bearer|Digest|Token\s+\w+|\S{8,})", re.I), True),
    ("密码/口令被赋了值",
     re.compile(r"\b(password|passwd|pwd|secret)\s*[\"']?\s*[:=]\s*[\"']?[^\s\"']{6,}", re.I), True),
    ("邮箱地址",
     re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), True),
    ("URL 里带账号密码",
     re.compile(r"https?://[^/\s:@]+:[^/\s@]+@"), True),
    ("宿主品牌残留",
     re.compile(r"DSH[-\s]?GO\b|DSHA\b|dsh-go\b", re.I), True),
    ("个人绝对路径（提醒，不一定错）",
     re.compile(r"/root/(?!\.cache/ms-playwright/)[A-Za-z]"), False),
]


def 待提交文件():
    """已跟踪 + 已暂存 + 未忽略的新文件 = 下次 commit 的实际内容。"""
    out = subprocess.run(["git", "ls-files", "-z", "-c", "-o", "--exclude-standard"],
                         cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        print("不是 git 仓库？先 git init / git add。", file=sys.stderr)
        raise SystemExit(2)
    names = [n for n in out.stdout.split("\0") if n]
    return [n for n in dict.fromkeys(names) if n != SELF]


def 读文件(p):
    try:
        data = (ROOT / p).read_bytes()
    except OSError:
        return None
    if b"\0" in data[:4096]:      # 二进制（图片/压缩包）跳过
        return None
    return data.decode("utf-8", errors="replace")


def main():
    文件 = 待提交文件()
    if not 文件:
        print("没有待提交文件（先 git add）。", file=sys.stderr)
        return 2
    内容 = {}
    for p in 文件:
        t = 读文件(p)
        if t is not None:
            内容[p] = t

    硬命中 = 0
    for 说明, 正则, 阻断 in 规则:
        命中 = []
        for p, 文本 in 内容.items():
            for i, 行 in enumerate(文本.splitlines(), 1):
                if 正则.search(行):
                    命中.append(f"  {p}:{i}: {行.strip()[:120]}")
        if 命中:
            print(f"✗ {说明}（{len(命中)} 处）")
            print("\n".join(命中[:20]))
            硬命中 += 阻断
        else:
            print(f"✓ {说明}")

    print(f"\n扫描 {len(内容)} 个文件"
          f"（另有 {len(文件) - len(内容)} 个二进制跳过）；"
          f"{'有阻断项，别提交' if 硬命中 else '可以提交'}")
    return 1 if 硬命中 else 0


if __name__ == "__main__":
    raise SystemExit(main())

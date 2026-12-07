#!/usr/bin/env python3
"""介入：把陪跑记录整理成「能给人看、能提到 GitHub」的一份东西。

为什么单独一个脚本：
  记录里难免有本机路径、uid、手机号、cookie。上传前必须过一遍脱敏，
  而且要不要传由用户决定——所以这里只做三件事：列出来、看一条、生成
  GitHub issue 的预填链接。真正点「提交」的人在浏览器里，AI 不代点。

用法：
  python3 运行时/介入.py 列表                 # 最近几条记录
  python3 运行时/介入.py 看 <id>              # 时间线 + 结论
  python3 运行时/介入.py 链接 <id>            # 生成预填好的 issue 地址
  python3 运行时/介入.py 记 <id> "结论…"      # 把处理结果写回记录
  python3 运行时/介入.py 模板                 # 手填用的空白模板

规则：
  - 默认脱敏；加 --原样 才输出原文（只在本机看，别贴出去）
  - 链接里只有脱敏后的文字，不含截图；截图要附就自己拖进 issue
  - 谁都能提：不需要 token，浏览器打开链接就是 GitHub 的「新建 issue」页
  - 脱敏规则**只加不减**（改代码前必读.md）：宁可多替换，别漏
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from m7a import paths, state  # noqa: E402

默认仓库 = "Yves11923331/dsh-go-march7th"

# 脱敏：宁可多替换，别漏。老规则顺序不动；新增规则按依赖顺序插（URL 要先于邮箱）。
规则 = [
    (re.compile(r"/root/[^\s，。；、）)\]】\"'`]+"), "<本机路径>"),
    (re.compile(r"/sdcard/[^\s，。；、）)\]】\"'`]+"), "<手机路径>"),
    (re.compile(r"/tmp/[^\s，。；、）)\]】\"'`]+"), "<临时路径>"),
    (re.compile(r"1[3-9]\d{9}"), "<手机号>"),
    (re.compile(r"(?i)\buid[=:：\s]*\d+"), "uid=<uid>"),
    (re.compile(r"\b[1-9]\d{8}\b"), "<uid>"),
    (re.compile(r"(?i)\b(?:ltoken|ltuid|ltmid|cookie_token|stoken|session_id|csrf)[=:：]?\s*\S*"),
     "<凭证>"),
    (re.compile(r"\b[A-Za-z0-9+/=_-]{48,}\b"), "<长串>"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "<IP>"),
    # 带账号的 URL 要赶在邮箱规则前面，否则 `user:pass@host` 会先被邮箱规则拆掉。
    (re.compile(r"(?i)https?://[^/\s:@]+:[^/\s@]+@\S*"), "<带账号的URL>"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "<邮箱>"),
    # ---- 以下为后加的补充规则（老规则一条没删）----
    (re.compile(r"(?i)\b(?:authorization|proxy-authorization)\s*[:=]\s*[^\n]+"), "<凭证头>"),
    (re.compile(r"(?i)\b(?:set-)?cookie\s*[:=]\s*[^\n]+"), "<Cookie>"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer <凭证>"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"), "<API密钥>"),
    (re.compile(r"/(?:data|storage)/[^\s，。；、）)\]】\"'`]*"), "<手机路径>"),
]


def 脱敏(text):
    """把一条文本里的凭证/路径/手机号等换成占位符。纯函数：不读盘、不改全局。

    返回 `(脱敏后的文本, 替换了多少处)`。规则顺序固定，同一段不会来回替换。
    """
    n = 0
    for pat, 替换 in 规则:
        text, k = pat.subn(替换, text)
        n += k
    return text, n


def _paths(p: paths.Paths | None = None) -> paths.Paths:
    return p or paths.default()


def 记录目录(p: paths.Paths | None = None) -> Path:
    return _paths(p).private / "介入记录"


# ---------- 记录读写 ----------
def _安全id(记录id) -> bool:
    """id 只能是记录目录里的普通文件名，挡住 ../ 这种路径穿越。"""
    s = str(记录id).strip()
    if not s or s in (".", "..") or "\x00" in s:
        return False
    return "/" not in s and "\\" not in s


def _读jsonl(path: Path) -> list:
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def 读(id, p: paths.Paths | None = None):
    """返回 (摘要 dict, 文本)。摘要来自 .json，文本来自 .md。"""
    d = 记录目录(p)
    data = state.read_object(d / f"{id}.json")
    # 任务被强杀/陪跑还没收尾时只有 .jsonl：用事件拼一条，别让记录白丢。
    if not data:
        ev = _读jsonl(d / f"{id}.jsonl")
        if ev:
            data = {"id": id, "任务": "", "事件": ev, "自愈": [], "需介入": False,
                    "开始": ev[0].get("时间", ""), "结束": ev[-1].get("时间", "")}
    try:
        text = (d / f"{id}.md").read_text(encoding="utf-8")
    except OSError:
        text = ""
    return data, text


def 全部(p: paths.Paths | None = None) -> list:
    d = 记录目录(p)
    if not d.is_dir():
        return []
    条目 = []
    见过 = set()
    for f in sorted(d.glob("*.json"), reverse=True):
        item = state.read_object(f)
        if not item:
            continue
        条目.append(item)
        见过.add(item.get("id", f.stem))
    # 还没收尾的 .jsonl 也列出来，不然跑崩了反而看不到记录。
    for f in sorted(d.glob("*.jsonl"), reverse=True):
        if f.stem in 见过:
            continue
        item, _ = 读(f.stem, p)
        if item:
            条目.append(item)
    return 条目


def 小助手版本(p: paths.Paths | None = None) -> str:
    try:
        t = (_paths(p).runtime / "小助手版本.yaml").read_text(encoding="utf-8")
    except OSError:
        return "?"
    m = re.search(r"^commit:\s*(\S+)", t, re.M)
    d = re.search(r"^date:\s*(\S+)", t, re.M)
    return f"{m.group(1) if m else '?'}（{d.group(1) if d else '?'}）"


def 正文(data, text, 原文=False, p: paths.Paths | None = None):
    """拼 issue 正文：现象 + 时间线 + 已试过 + 环境。"""
    事件 = data.get("事件") or []
    现象 = ""
    for e in 事件:
        if not isinstance(e, dict):
            continue
        if e.get("类型") in ("界面卡住", "停滞", "待同意", "待登录", "会话冲突", "脚本异常"):
            现象 = f"{e.get('类型')}：{e.get('说明')}"
            break
    时间线 = "\n".join(
        f"- {str(e.get('时间') or '')[11:]} {e.get('类型')}：{e.get('说明')}"
        + (f"（{e.get('动作')}{e.get('结果')}）" if e.get("动作") else "")
        for e in 事件[-30:] if isinstance(e, dict)) or "（无）"
    自愈 = "、".join(str(x) for x in (data.get("自愈") or [])) or "无"
    行 = [
        "### 任务",
        f"{data.get('号', '?')} {data.get('任务', '?')}（来源 {data.get('来源', '?')}）",
        "",
        "### 现象",
        现象 or "（见时间线）",
        "",
        "### 时间线",
        时间线,
        "",
        "### 脚本自己试过",
        自愈,
        "",
        "### 环境",
        "- Android / proot Ubuntu 24.04（DSH 手机版）",
        f"- 三月七小助手：{小助手版本(p)}",
        "- 云游戏：云·星穹铁道 网页版",
        "",
        "### 脱敏确认",
        "- [ ] 我确认上面没有账号、手机号、cookie、二维码",
    ]
    body = "\n".join(行)
    if not 原文:
        body, n = 脱敏(body)
        body += f"\n\n<!-- 已自动脱敏，替换 {n} 处 -->"
    return body


# ---------- 子命令 ----------
def 命令列表(args):
    p = None                     # 路径由 m7a.paths 决定（M7A_HOME 可覆盖）
    条目 = 全部(p)
    if not 条目:
        print("还没有记录。AI 陪跑碰到问题时才会写。")
        return 0
    print(f"{'id':<28} {'时间':<17} {'任务':<10} 需介入")
    for d in 条目[:15]:
        print(f"{d.get('id', '?'):<28} {str(d.get('结束', d.get('开始', '?'))):<17} "
              f"{str(d.get('任务') or '?')[:10]:<10} {'是' if d.get('需介入') else ''}")
    print(f"\n共 {len(条目)} 条，在 {记录目录(p)}")
    return 0


def 命令看(args):
    p = None                     # 路径由 m7a.paths 决定（M7A_HOME 可覆盖）
    data, text = 读(args.id, p)
    if not data and not text:
        print(f"没有 {args.id} 这条记录。")
        return 1
    out = text or ""
    if not args.原样:
        out, n = 脱敏(out)
        out += f"\n（已脱敏，替换 {n} 处；要原文加 --原样）"
    print(out)
    return 0


def 命令链接(args):
    p = None                     # 路径由 m7a.paths 决定（M7A_HOME 可覆盖）
    data, text = 读(args.id, p)
    if not data:
        print(f"没有 {args.id} 这条记录（或者它还没收尾）。")
        return 1
    标题 = f"[介入] {data.get('任务', '任务')}：{data.get('id', '')}"
    body = 正文(data, text, 原文=args.原样, p=p)
    q = urllib.parse.urlencode({
        "title": 标题[:200],
        "body": body[:6000],
        "labels": "介入记录",
    })
    print(f"https://github.com/{args.仓库}/issues/new?{q}")
    # 记一笔：生成了提交链接，就当这条准备上传了；C5 清理只认这个标记。
    try:
        data["已生成链接"] = time.strftime("%F %T")
        state.write_json(记录目录(p) / f"{args.id}.json", data, strict=True)
    except (OSError, TypeError, ValueError):
        pass
    print("\n浏览器里确认一遍再点提交；截图要附就自己拖进去。AI 不代点。", file=sys.stderr)
    return 0


def 命令记(args):
    p = None                     # 路径由 m7a.paths 决定（M7A_HOME 可覆盖）
    data, text = 读(args.id, p)
    if not data:
        print(f"没有 {args.id} 这条记录。")
        return 1
    结论 = args.结论.strip()
    if len(结论) < 4:
        print("结论太短，写清楚「怎么处理的、结果如何」。")
        return 1
    行 = f"\n## 处理结果（{time.strftime('%F %T')}）\n\n{结论}\n"
    try:
        with (记录目录(p) / f"{args.id}.md").open("a", encoding="utf-8") as fh:
            fh.write(行)
    except OSError as e:
        print(f"写不进去：{e}")
        return 1
    data["结论"] = 结论
    state.write_json(记录目录(p) / f"{args.id}.json", data)
    清陪跑状态(args.id, p)
    print("已写回记录。")
    return 0


def 清陪跑状态(id, p: paths.Paths | None = None):
    """结论写回后，面板不该还停在黄色「需介入」。只动同一个 id 的状态文件。"""
    状态文件 = _paths(p).companion
    d = state.read_object(状态文件)
    if not d or str(d.get("id")) != str(id):
        return
    d["状态"] = "已处理"
    d["更新"] = time.time()
    state.write_json(状态文件, d)


def 命令模板(_):
    print("""# 介入记录

## 任务
（几号、什么任务、大概跑了多久）

## 现象
（卡在哪个界面 / 报了什么错 / 日志最后几行）

## 你试过什么
（点过什么、重启过什么、结果如何）

## 环境
- 安卓版本 / 手机型号：
- 启动器（dsh-go / 其他）：
- 三月七小助手版本（运行时/小助手版本.yaml 的 commit）：
- 云游戏画质档位：

## 脱敏确认
- [ ] 没有账号、手机号、cookie、二维码

> 提之前把 uid、路径、cookie 删掉。截图里也检查一下右上角的账号信息。
""")
    return 0


def main():
    ap = argparse.ArgumentParser(description="介入记录的查看、脱敏与上传准备")
    sub = ap.add_subparsers(dest="动作", required=True)
    sub.add_parser("列表", help="最近几条记录")
    p = sub.add_parser("看", help="看一条记录")
    p.add_argument("id")
    p.add_argument("--原样", action="store_true", help="不脱敏（只在本机看）")
    p = sub.add_parser("链接", help="生成 GitHub issue 预填地址")
    p.add_argument("id")
    p.add_argument("--仓库", default=默认仓库)
    p.add_argument("--原样", action="store_true", help="不脱敏（不建议）")
    p = sub.add_parser("记", help="把处理结论写回记录")
    p.add_argument("id")
    p.add_argument("结论")
    sub.add_parser("模板", help="手填用的空白模板")
    args = ap.parse_args()
    if args.动作 in ("看", "链接", "记") and not _安全id(args.id):
        print(f"id 不合法：{args.id!r}（只能是记录目录里的文件名）")
        return 1
    表 = {"列表": 命令列表, "看": 命令看, "链接": 命令链接, "记": 命令记, "模板": 命令模板}
    return 表[args.动作](args)


if __name__ == "__main__":
    raise SystemExit(main())

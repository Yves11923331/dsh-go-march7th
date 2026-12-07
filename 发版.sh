#!/usr/bin/env bash
# 发版一条命令：前置检查 → 全量检查 → 改版本 → 写 CHANGELOG → 提交 → tag
#              → push → GitHub Release → npm → 回读核对
#
#   bash 发版.sh 0.5.0-beta.6            # 真发
#   bash 发版.sh 0.5.0-beta.6 --干跑      # 只检查 + 打印计划，不改任何东西
#
# 为什么要有它：版本号只在 插件/dsh-go-march7th/package.json 里，靠人记就会漏。
# 2026-12-07 就漏过一次：beta.4 发布之后又改了代码，版本号没跟上，
# 结果 npm 上的 beta.4 和仓库里的代码不是一回事。
#
# 规矩（和 改代码前必读.md 第 7 节一致）：
#   - tag 只打在 main 上，且 tag == package.json 版本（CI 也会查）
#   - 带 `-` 的版本是试验版：Release 勾 pre-release，npm 发 beta 标签
#   - 正式版才动 latest；试验版不许覆盖 latest
set -euo pipefail

cd "$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "不在 git 仓库里" >&2; exit 1; }

包名="dsh-go-march7th"
包路径="插件/dsh-go-march7th"
清单="$包路径/package.json"
公示="https://registry.npmjs.org"
变更记录="CHANGELOG.md"
标记="<!-- 新版本插入到这里 -->"

用法() {
  sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
  exit "${1:-1}"
}

版本="${1:-}"
[ -z "$版本" ] && 用法 1
干跑=0
case "${2:-}" in
  --干跑|--dry-run) 干跑=1 ;;
  "") ;;
  *) echo "不认识的参数：$2" >&2; 用法 1 ;;
esac

标="==>"
小="  ·"

失败() { echo "✗ $*" >&2; exit 1; }
说明() { echo "$标 $*"; }

# ---------- 1. 前置检查：不该发的时候早停，别做到一半 ----------
说明 "1/8 前置检查"

[[ "$版本" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z][0-9A-Za-z.]*)?$ ]] \
  || 失败 "版本号格式不对：$版本（要 1.2.3 或 1.2.3-beta.1 这种）"
标签="v$版本"

当前分支=$(git rev-parse --abbrev-ref HEAD)
[ "$当前分支" = main ] || 失败 "tag 只打在 main 上，现在在 $当前分支（先合并再发）"

[ -z "$(git status --porcelain)" ] || 失败 "工作区不干净，先提交或清掉：
$(git status --short)"

git fetch origin main --quiet || 失败 "fetch origin 失败（网络或权限）"
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] \
  || 失败 "本地 main 和 origin/main 不一致，先 pull/push 对齐再发"

git rev-parse -q --verify "refs/tags/$标签" >/dev/null && 失败 "tag $标签 已存在"

旧版本=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$清单")
[ "$旧版本" != "$版本" ] || 失败 "版本没变，还是 $旧版本"

小 "当前版本 $旧版本 → $版本（tag $标签）"

# npm 上不能已经有这个版本；网络不通就别发（发布会失败，不如早说）
if npm view "$包名@$版本" version --registry="$公示" >/dev/null 2>&1; then
  失败 "npm 上已经有 $包名@$版本 了，换个版本号"
fi

# ---------- 2. 全量检查：和 CI 同一个入口 ----------
说明 "2/8 全量检查（编译 + 单测 + 插件测试 + 自查）"
bash 检查.sh >/tmp/发版检查.log 2>&1 || {
  tail -30 /tmp/发版检查.log >&2; 失败 "检查没过，日志在 /tmp/发版检查.log"; }
tail -3 /tmp/发版检查.log | sed 's/^/  │ /'

if [ "$干跑" = 1 ]; then
  echo
  echo "干跑结束：上面都通过就会做这些"
  echo "  · 改 $清单 的 version 为 $版本"
  echo "  · 在 $变更记录 插入新一节（提交列表自动生成）"
  echo "  · 提交、打 tag $标签、push main + tag"
  echo "  · gh release（$([ "${版本#*-}" != "$版本" ] && echo pre-release || echo 正式版)）"
  echo "  · npm publish --tag $([ "${版本#*-}" != "$版本" ] && echo beta || echo latest)"
  exit 0
fi

# ---------- 3. 改版本 + 写 CHANGELOG ----------
说明 "3/8 改版本号、写 CHANGELOG"
python3 - "$清单" "$版本" <<'PY'
import json, re, sys
路径, 新 = sys.argv[1], sys.argv[2]
原文 = open(路径, encoding="utf-8").read()
# 只替换 version 那一行，保留原文件的缩进和键顺序（整份 json 重写会打乱格式）
改后, 次数 = re.subn(r'("version"\s*:\s*")[^"]*(")', rf'\g<1>{新}\g<2>', 原文, count=1)
if 次数 != 1:
    sys.exit("package.json 里没找到唯一的 version 字段")
json.loads(改后)          # 改完必须是合法 JSON，否则别往下走
open(路径, "w", encoding="utf-8").write(改后)
PY
小 "$清单 → $版本"

上个标签=$(git describe --tags --abbrev=0 --match 'v*' 2>/dev/null || echo "")
范围="${上个标签:+$上个标签..}HEAD"
python3 - "$变更记录" "$版本" "$标记" "$范围" <<'PY'
import subprocess, sys, datetime, pathlib
路径, 版本, 标记, 范围 = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
提交 = subprocess.run(["git", "log", "--no-merges", "--format=- %s", 范围],
                    capture_output=True, text=True).stdout.strip()
节 = f"## v{版本} · {datetime.date.today().isoformat()}\n\n"
节 += (提交 if 提交 else "- （这一版没有新提交）") + "\n"
原文 = pathlib.Path(路径).read_text(encoding="utf-8")
if 标记 not in 原文:
    sys.exit(f"{路径} 里找不到标记行：{标记}")
前半, 后半 = 原文.split(标记, 1)
pathlib.Path(路径).write_text(
    前半 + 标记 + "\n\n" + 节 + "\n" + 后半.lstrip("\n"), encoding="utf-8")
PY
小 "$变更记录 已插入 v$版本"

# ---------- 4. 提交 + tag ----------
说明 "4/8 提交并打 tag"
git add -A
git commit -q -m "版本：$版本"
git tag -a "$标签" -m "v$版本"
小 "$(git log --oneline -1)"

# ---------- 5. push ----------
说明 "5/8 push main 与 tag"
git push origin main --quiet || 失败 "push main 失败"
git push origin "$标签" --quiet || 失败 "push tag 失败"
小 "origin/main = $(git rev-parse --short HEAD)，tag $标签 已推"

# ---------- 6. GitHub Release ----------
说明 "6/8 创建 GitHub Release"
python3 - "$变更记录" "$版本" >/tmp/发版正文.md <<'PY'
import pathlib, sys
路径, 版本 = sys.argv[1], sys.argv[2]
行 = pathlib.Path(路径).read_text(encoding="utf-8").splitlines()
开始 = None
for i, l in enumerate(行):
    if l.startswith(f"## v{版本} "):
        开始 = i
        break
if 开始 is None:
    sys.exit("CHANGELOG 里没找到刚写的那一节")
正文 = [行[开始]]
for l in 行[开始 + 1:]:
    if l.startswith("## v"):
        break
    正文.append(l)
print("\n".join(正文).strip())
PY
预发布=""
[ "${版本#*-}" != "$版本" ] && 预发布="--prerelease"
# shellcheck disable=SC2086
gh release create "$标签" --title "$标签" $预发布 --notes-file /tmp/发版正文.md \
  || 失败 "gh release 失败（tag 已经推上去了，处理完可以重试这一步）"
小 "Release: $(gh release view "$标签" --json url -q .url 2>/dev/null || echo "$标签")"

# ---------- 7. npm ----------
说明 "7/8 发布到 npm"
if [ "${版本#*-}" != "$版本" ]; then npm标签=beta; else npm标签=latest; fi
(cd "$包路径" && npm publish --tag "$npm标签" --registry="$公示" >/tmp/发版npm.log 2>&1) || {
  tail -15 /tmp/发版npm.log >&2; 失败 "npm publish 失败"; }
grep -E '^\+ ' /tmp/发版npm.log | sed 's/^/  │ /' || true
小 "npm tag: $npm标签"

# ---------- 8. 回读核对 ----------
# npm 审核后才会出现在 registry 上，可能要几分钟；对着 registry 轮询，不靠本地缓存。
说明 "8/8 回读核对（npm 可能要一两分钟）"
python3 - "$包名" "$版本" "$npm标签" "$公示" "$(git rev-parse HEAD)" <<'PY'
import json, sys, time, urllib.error, urllib.request
包名, 版本, 期望标签, 公示, 本地sha = sys.argv[1:6]
地址 = f"{公示}/{包名}"
最后错误 = ""
for 次 in range(40):
    try:
        数据 = json.loads(urllib.request.urlopen(地址, timeout=20).read())
        break
    except (urllib.error.URLError, OSError, ValueError) as e:
        最后错误 = f"{type(e).__name__}: {e}"
        数据 = None
        time.sleep(15)
if not 数据:
    sys.exit(f"读不到 npm 元数据：{最后错误}")
if 版本 not in 数据.get("versions", {}):
    sys.exit(f"npm 上还没有 {包名}@{版本}（发布可能仍在处理，稍后手动核对）")
信息 = 数据["versions"][版本]
标签现 = 数据.get("dist-tags", {})
print(f"  · 版本已上线，gitHead {信息.get('gitHead', '')[:7]}")
print(f"  · dist-tags: latest={标签现.get('latest')} beta={标签现.get('beta')}")
if 信息.get("gitHead") and 信息["gitHead"] != 本地sha:
    sys.exit(f"gitHead 和本地 HEAD 对不上：{信息['gitHead']} != {本地sha}")
if 标签现.get(期望标签) != 版本:
    sys.exit(f"dist-tags.{期望标签} 是 {标签现.get(期望标签)}，不是 {版本}")
print("  · 标签与提交都对得上")
PY

echo
echo "发版完成：$标签"
echo "  GitHub: $(gh release view "$标签" --json url -q .url 2>/dev/null || echo https://github.com/Yves11923331/dsh-go-march7th/releases/tag/$标签)"
echo "  npm:    $包名@$版本（$npm标签）"
echo "  别忘了：把这次发版记进 私人/工作记录.md（不入库）"

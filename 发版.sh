#!/usr/bin/env bash
# 发版一条命令：前置检查 → 全量检查 → 改版本 → 写 CHANGELOG → 提交 → tag
#              → push → GitHub Release → npm → 回读核对
#
#   bash 发版.sh 0.5.0-beta.6            # 真发（变更说明从提交标题自动生成）
#   bash 发版.sh 0.5.0-beta.6 --干跑      # 只检查 + 打印计划，不改任何东西
#   bash 发版.sh 0.5.0 --正文=notes.md   # 稳定版：手写变更说明，直接用这份
#                                        #   （自动生成只列提交标题，稳定版通常要人写）
#
# 为什么要有它：版本号只在 插件/dsh-go-march7th/package.json 里，靠人记就会漏。
# 2026-12-07 就漏过一次：beta.4 发布之后又改了代码，版本号没跟上，
# 结果 npm 上的 beta.4 和仓库里的代码不是一回事。
#
# 规矩（和 改代码前必读.md 第 7 节一致）：
#   - tag 只打在 main 上，且 tag == package.json 版本（CI 也会查）
#   - 带 `-` 的版本是试验版：Release 勾 pre-release，npm 发 beta 标签
#   - 正式版才动 latest；试验版不许覆盖 latest
#
# 变量名一律 ASCII：bash 不认中文标识符，`包名=xxx` 会被当成命令执行。
set -euo pipefail

cd "$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "不在 git 仓库里" >&2; exit 1; }

PKG="dsh-go-march7th"
PKG_DIR="插件/dsh-go-march7th"
PKG_JSON="$PKG_DIR/package.json"
REGISTRY="https://registry.npmjs.org"
CHANGELOG="CHANGELOG.md"

usage() {
  sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
  exit "${1:-1}"
}

die() { echo "✗ $*" >&2; exit 1; }
say() { echo "==> $*"; }
sub() { echo "  · $*"; }

VER=""
NOTES=""
DRY=0
for arg in "$@"; do
  case "$arg" in
    --干跑|--dry-run) DRY=1 ;;
    --正文=*) NOTES="${arg#--正文=}" ;;
    -*) echo "不认识的参数：$arg" >&2; usage 1 ;;
    *) if [ -z "$VER" ]; then VER="$arg"; else echo "多余的参数：$arg" >&2; usage 1; fi ;;
  esac
done
[ -z "$VER" ] && usage 1
if [ -n "$NOTES" ]; then
  [ -f "$NOTES" ] || die "找不到变更说明文件：$NOTES"
  NOTES=$(cd "$(dirname "$NOTES")" && pwd)/$(basename "$NOTES")
fi

# ---------- 1. 前置检查：不该发的时候早停，别做到一半 ----------
say "1/8 前置检查"

[[ "$VER" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z][0-9A-Za-z.]*)?$ ]] \
  || die "版本号格式不对：$VER（要 1.2.3 或 1.2.3-beta.1 这种）"
TAG="v$VER"

BRANCH=$(git rev-parse --abbrev-ref HEAD)
[ "$BRANCH" = main ] || die "tag 只打在 main 上，现在在 $BRANCH（先合并再发）"

[ -z "$(git status --porcelain)" ] || die "工作区不干净，先提交或清掉：
$(git status --short)"

git fetch origin main --quiet || die "fetch origin 失败（网络或权限）"
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] \
  || die "本地 main 和 origin/main 不一致，先 pull/push 对齐再发"

git rev-parse -q --verify "refs/tags/$TAG" >/dev/null && die "tag $TAG 已存在"

OLD=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$PKG_JSON")
[ "$OLD" != "$VER" ] || die "版本没变，还是 $OLD"
sub "当前版本 $OLD → $VER（tag $TAG）"

# 试验版判定：带 `-` 就是
PRE=0
case "$VER" in *-*) PRE=1 ;; esac

# npm 上不能已经有这个版本；网络不通就别发（发布会失败，不如早说）
if npm view "$PKG@$VER" version --registry="$REGISTRY" >/dev/null 2>&1; then
  die "npm 上已经有 $PKG@$VER 了，换个版本号"
fi

# ---------- 2. 全量检查：和 CI 同一个入口 ----------
say "2/8 全量检查（编译 + 单测 + 插件测试 + 自查）"
bash 检查.sh >/tmp/发版检查.log 2>&1 || {
  tail -30 /tmp/发版检查.log >&2; die "检查没过，日志在 /tmp/发版检查.log"; }
tail -3 /tmp/发版检查.log | sed 's/^/  │ /'

if [ "$DRY" = 1 ]; then
  echo
  echo "干跑结束：上面都通过就会做这些"
  echo "  · 改 $PKG_JSON 的 version 为 $VER"
  if [ -n "$NOTES" ]; then
    echo "  · 在 $CHANGELOG 插入新一节（用 $NOTES）"
  else
    echo "  · 在 $CHANGELOG 插入新一节（提交列表自动生成）"
  fi
  echo "  · 提交、打 tag $TAG、push main + tag"
  if [ "$PRE" = 1 ]; then
    echo "  · gh release（pre-release）+ npm publish --tag beta"
  else
    echo "  · gh release（正式版）+ npm publish --tag latest"
  fi
  exit 0
fi

# ---------- 3. 改版本 + 写 CHANGELOG ----------
say "3/8 改版本号、写 CHANGELOG"
# 实现在 改版本.py：本地只升版本（不提交、不推）时也跑同一个脚本，
# 两处各写一份迟早分叉。它只改 package.json + CHANGELOG，提交和 tag 留给下面几步。
# --发版中：这时已经在发版流程里，别再让它提示「没有提交，去发版」。
if [ -n "$NOTES" ]; then
  python3 改版本.py "$VER" --正文="$NOTES" --发版中 || die "改版本失败"
else
  python3 改版本.py "$VER" --发版中 || die "改版本失败"
fi

# ---------- 4. 提交 + tag ----------
say "4/8 提交并打 tag"
git add -A
git commit -q -m "版本：$VER"
git tag -a "$TAG" -m "v$VER"
sub "$(git log --oneline -1)"

# ---------- 5. push ----------
say "5/8 push main 与 tag"
git push origin main --quiet || die "push main 失败"
git push origin "$TAG" --quiet || die "push tag 失败"
sub "origin/main = $(git rev-parse --short HEAD)，tag $TAG 已推"

# ---------- 6. GitHub Release ----------
say "6/8 创建 GitHub Release"
if [ -n "$NOTES" ]; then
  cp "$NOTES" /tmp/发版正文.md
else
python3 - "$CHANGELOG" "$VER" >/tmp/发版正文.md <<'PY'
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
fi
RELEASE_FLAG=""
[ "$PRE" = 1 ] && RELEASE_FLAG="--prerelease"
# shellcheck disable=SC2086
gh release create "$TAG" --title "$TAG" $RELEASE_FLAG --notes-file /tmp/发版正文.md \
  || die "gh release 失败（tag 已经推上去了，处理完可以重试这一步）"
sub "Release: $(gh release view "$TAG" --json url -q .url 2>/dev/null || echo "$TAG")"

# 附一个 tgz：没有 npm 的环境也能从 Release「从本地导入」。
TGZ=$(cd "$PKG_DIR" && npm pack --silent 2>/dev/null | tail -1)
[ -n "$TGZ" ] && [ -f "$PKG_DIR/$TGZ" ] || die "npm pack 没打出包名"
gh release upload "$TAG" "$PKG_DIR/$TGZ" --clobber || die "上传 tgz 失败"
rm -f "$PKG_DIR/$TGZ"
sub "附了 $TGZ"

# ---------- 7. npm ----------
say "7/8 发布到 npm"
if [ "$PRE" = 1 ]; then NPM_TAG=beta; else NPM_TAG=latest; fi
(cd "$PKG_DIR" && npm publish --tag "$NPM_TAG" --registry="$REGISTRY" >/tmp/发版npm.log 2>&1) || {
  tail -15 /tmp/发版npm.log >&2; die "npm publish 失败"; }
grep -E '^\+ ' /tmp/发版npm.log | sed 's/^/  │ /' || true
sub "npm tag: $NPM_TAG"

# ---------- 8. 回读核对 ----------
# npm 审核后才会出现在 registry 上，可能要几分钟；对着 registry 轮询，不靠本地缓存。
say "8/8 回读核对（npm 可能要一两分钟）"
python3 - "$PKG" "$VER" "$NPM_TAG" "$REGISTRY" "$(git rev-parse HEAD)" <<'PY'
import json, sys, time, urllib.error, urllib.request
包名, 版本, 期望标签, 公示, 本地sha = sys.argv[1:6]
地址 = f"{公示}/{包名}"
数据 = None
最后错误 = ""
# 要等到**这个版本**出现在 packument 里，而不是「第一次请求成功」就停：
# npm 审核期间先返回的是旧元数据，那时读 dist-tags 只会得到上一版。
for _ in range(40):
    try:
        d = json.loads(urllib.request.urlopen(地址, timeout=20).read())
        if 版本 in d.get("versions", {}):
            数据 = d
            break
        最后错误 = f"元数据里还没有 {版本}"
    except (urllib.error.URLError, OSError, ValueError) as e:
        最后错误 = f"{type(e).__name__}: {e}"
    time.sleep(15)
if not 数据:
    sys.exit(f"npm 上还没有 {包名}@{版本}（{最后错误}）；发布可能仍在处理，稍后手动核对")
信息 = 数据["versions"][版本]
标签 = 数据.get("dist-tags", {})
print(f"  · 版本已上线，gitHead {str(信息.get('gitHead', ''))[:7]}")
print(f"  · dist-tags: latest={标签.get('latest')} beta={标签.get('beta')}")
if 信息.get("gitHead") and 信息["gitHead"] != 本地sha:
    sys.exit(f"gitHead 和本地 HEAD 对不上：{信息['gitHead']} != {本地sha}")
if 标签.get(期望标签) != 版本:
    sys.exit(f"dist-tags.{期望标签} 是 {标签.get(期望标签)}，不是 {版本}")
print("  · 标签与提交都对得上")
PY

echo
echo "发版完成：$TAG"
echo "  GitHub: $(gh release view "$TAG" --json url -q .url 2>/dev/null || echo "https://github.com/Yves11923331/dsh-go-march7th/releases/tag/$TAG")"
echo "  npm:    $PKG@$VER（$NPM_TAG）"
echo "  别忘了：把这次发版记进 私人/工作记录.md（不入库）"

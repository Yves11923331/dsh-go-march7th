#!/usr/bin/env bash
# 一键安装：基础工具 → venv → 依赖 → chromium/chromedriver → 三月七 → 配置 → 体检
#
#   bash 安装.sh                  # 正常装
#   bash 安装.sh --dry-run        # 只打印会做什么，不动系统
#   bash 安装.sh --忽略预检        # 环境预检没过也硬装（大概率白装）
#   bash 安装.sh --系统 Python     # 不用 venv，直接装到系统 Python（有 PEP 668 风险）
#   bash 安装.sh --cn             # 国内加速：pip 走清华、浏览器走 npmmirror
#   bash 安装.sh --mirror https://pypi.tuna.tsinghua.edu.cn/simple
#
# 幂等：已经装好的步骤会跳过；装失败会明确说卡在哪一步，不会假装成功。
set -uo pipefail
cd "$(dirname "$0")" || exit 1

DRYRUN=0
SYSPY=0
CN=0
SPEED=0
PREFLIGHT=1
MIRROR=""
VENV="${DSH_VENV:-$HOME/.venv-dsh-go-march7th}"

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run|--干跑) DRYRUN=1 ;;
    --系统|--sys)     SYSPY=1 ;;
    --mirror|--镜像)  MIRROR="${2:-}"; shift ;;
    --cn|--中国)      CN=1 ;;
    --测速|--speed)   SPEED=1 ;;
    --忽略预检)       PREFLIGHT=0 ;;
    --venv)           VENV="${2:-}"; shift ;;
    -h|--help)        sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "未知参数：$1（-h 看用法）"; exit 2 ;;
  esac
  shift
done

say()  { printf '%s\n' "$*"; }
step() { printf '\n== %s ==\n' "$*"; }
run()  { if [ "$DRYRUN" = 1 ]; then say "[干跑] $*"; else "$@"; fi; }
has()  { command -v "$1" >/dev/null 2>&1; }

# ── 0. python ────────────────────────────────────────────────
step "0/7 检查 python"
if ! has python3; then
  say "没有 python3，先装它"
  run apt-get update
  run apt-get install -y python3 python3-pip python3-venv
fi
run python3 -c 'import sys; assert sys.version_info >= (3,12), "需要 Python >= 3.12"' \
  || { say "Python 版本不够（需要 >= 3.12）"; [ "$DRYRUN" = 1 ] || exit 1; }
say "python3 $(python3 -c 'import sys;print(".".join(map(str,sys.version_info[:3])))' 2>/dev/null)"

# ── 1. 环境预检 ──────────────────────────────────────────────
step "1/7 环境预检（这台机器能不能跑 Chrome）"
if [ "$PREFLIGHT" = 1 ]; then
  if [ "$DRYRUN" = 1 ]; then
    say "[干跑] python3 运行时/环境预检.py"
  elif ! python3 运行时/环境预检.py; then
    say ""
    say "预检没过：这台机器大概率跑不了 Chrome（原因见上）。"
    say "继续装也可以，但跑任务会看到 SIGTRAP；确实要装就加 --忽略预检。"
    exit 1
  fi
else
  say "已按要求跳过"
fi

# ── 2. 基础工具 ──────────────────────────────────────────────
step "2/7 基础工具（git / pip / venv / unzip）"
PYVER="$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])' 2>/dev/null)"
MISSING=()
has git || MISSING+=(git)
has unzip || MISSING+=(unzip)
python3 -c "import venv" 2>/dev/null || MISSING+=(python3-venv)
# 关键：有 venv 模块不代表能建环境——Debian/Ubuntu 把 ensurepip 拆在 python3.X-venv 里
if ! python3 -c "import ensurepip" >/dev/null 2>&1; then
  MISSING+=(python3-venv)
  [ -n "$PYVER" ] && MISSING+=("python3.${PYVER}-venv")
fi
if [ ${#MISSING[@]} -gt 0 ]; then
  say "需要安装：${MISSING[*]}"
  run apt-get update
  # 版本号包名不一定存在，允许失败，再逐个补
  for pkg in "${MISSING[@]}"; do
    run apt-get install -y "$pkg" || say "（$pkg 装不上，跳过）"
  done
else
  say "都已具备"
fi

# ── 2. venv ─────────────────────────────────────────────────
step "3/7 Python 环境（先选个最快的源）"
if [ "$SPEED" = 1 ]; then
  run python3 运行时/测速.py --快 --挑选 || say "（测速失败，用默认源）"
fi
# 测速结果里有 pip 源就用它（--mirror 优先）
if [ -z "$MIRROR" ] && [ -f 运行时/.源.json ]; then
  MIRROR="$(python3 -c 'import json;print(json.load(open("运行时/.源.json")).get("pip",""))' 2>/dev/null)"
  [ -n "$MIRROR" ] && say "用测速选出的 pip 源：$MIRROR"
fi
if [ "$SYSPY" = 1 ]; then
  PY=python3
  say "用系统 Python（不建 venv）"
elif [ -x "$VENV/bin/python" ]; then
  PY="$VENV/bin/python"
  say "复用已有 venv：$VENV"
else
  PY="$VENV/bin/python"
  say "新建 venv：$VENV"
  run python3 -m venv "$VENV" || {
    say "venv 建失败：多半缺 python3-venv / python3.${PYVER}-venv"
    say "手动补：apt-get install -y python3-venv python3.${PYVER}-venv"
    exit 1
  }
fi

# venv 建出来也可能没有 pip（ensurepip 被拆包），这里先验一次
if [ "$DRYRUN" = 0 ]; then
  if ! "$VENV/bin/python" -m pip --version >/dev/null 2>&1; then
    say "venv 里没有 pip，尝试修复"
    run "$VENV/bin/python" -m ensurepip --upgrade || {
      say "ensurepip 不可用：apt-get install -y python3-venv python3.${PYVER}-venv 后重跑"
      exit 1
    }
  fi
fi

PIPARGS=()
if [ -z "$MIRROR" ] && [ "$CN" = 1 ]; then
  MIRROR="https://pypi.tuna.tsinghua.edu.cn/simple"
fi
[ -n "$MIRROR" ] && PIPARGS=(-i "$MIRROR")
say "装基础包 ruamel.yaml"
run "$PY" -m pip install -q "${PIPARGS[@]}" ruamel.yaml \
  || { say "pip 装不上，检查网络或加 --mirror"; exit 1; }

# ── 3~5. 其余交给 体检 --修复 ────────────────────────────────
step "4/7 依赖 / 浏览器 / 三月七（体检 --修复）"
FIXARGS=()
[ "$CN" = 1 ] && FIXARGS+=(--cn)
if [ "$DRYRUN" = 1 ]; then
  say "[干跑] $PY 运行时/体检.py --修复 ${FIXARGS[*]:-}"
else
  "$PY" 运行时/体检.py --修复 "${FIXARGS[@]}"
fi

# ── 6. 收尾体检 ─────────────────────────────────────────────
step "5/7 最终体检"
if [ "$DRYRUN" = 1 ]; then
  say "[干跑] $PY 运行时/体检.py"
  say "干跑结束，什么都没改。"
  exit 0
fi
"$PY" 运行时/体检.py
rc=$?

if [ $rc -eq 0 ]; then
  say ""
  say "装好了。接下来："
  say "  1) 每次新终端先激活环境：source \"$VENV/bin/activate\""
  say "  2) 列表：python3 运行时/跑任务.py --列表"
  say "  3) 跑日常：python3 运行时/跑任务.py 日常   （第一次会停在扫码，见 README）"
else
  say ""
  say "还有没就绪的项，看上面的「缺失」行。"
  say "路径不对就改 运行时/本机路径.yaml，再跑：$PY 运行时/体检.py"
fi
exit $rc

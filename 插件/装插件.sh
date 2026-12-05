#!/usr/bin/env bash
# 把本目录的「三月七控制台」装进 dsh-go：
#   1) 在 $DSH_HOME/dsh-go/plugins/ 下建一个软链，指向仓库里的这份源码
#   2) 让 dsh profile 收下它（engines 版本不符会在这里报错，照提示处理）
# 幂等：重复跑只是把软链指对一次。
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SRC="$HERE/dsh-go-march7th"
DEST="${DSH_HOME:-$HOME/.dsh}/dsh-go/plugins/dsh-go-march7th"

[ -f "$SRC/package.json" ] || { echo "找不到 $SRC/package.json"; exit 1; }

mkdir -p "$(dirname "$DEST")"
if [ -e "$DEST" ] && [ ! -L "$DEST" ]; then
  echo "已经有一个真目录占着：$DEST"
  echo "先把它挪走（或删掉），再重跑：mv \"$DEST\" \"$DEST.old\""
  exit 1
fi
ln -sfn "$SRC" "$DEST"
echo "软链好了：$DEST -> $SRC"

if ! command -v dsh >/dev/null 2>&1; then
  echo "这台机器上没有 dsh 命令，插件不会被加载。"
  echo "装好 DSH 后手动跑一次：dsh plugin --profile web add \"$DEST\""
  exit 0
fi

if dsh plugin --profile web add "$DEST" >/dev/null 2>&1; then
  echo "已装进 profile web"
else
  echo "装进取不到成功（可能已经装过）。想确认：dsh plugin --profile web list | grep dsh-go-march7th"
fi

echo
echo "下一步：打开 App →「引擎」页重启引擎 → 输入框上方出现「三月七」。"
echo "第一次点开面板如果显示「还差 N 项」，点「体检」，按提示补。"

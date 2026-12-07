#!/usr/bin/env bash
# 本地全量检查：编译 → Python 单测 → 插件 node 测试 → 敏感信息自查。
# 提交前跑这一个；CI（如果有）也跑同一个入口。
#
#   bash 检查.sh            # 全跑
#   bash 检查.sh --快       # 跳过 node（没装 node 时自动跳）
set -uo pipefail
cd "$(dirname "$0")" || exit 1

FAST=0
[ "${1:-}" = "--快" ] && FAST=1
FAIL=0

run() {
  local name="$1"; shift
  printf '\n== %s ==\n' "$name"
  if "$@"; then
    printf '✓ %s\n' "$name"
  else
    printf '✗ %s\n' "$name"
    FAIL=1
  fi
}

run "Python 编译" python3 -m compileall -q 运行时 探针 自查.py
run "Python 单测" python3 -m unittest discover -s tests -t .
if [ "$FAST" = 0 ] && command -v node >/dev/null 2>&1 \
   && [ -d 插件/dsh-go-march7th/test ]; then
  printf '\n== 插件 node 测试 ==\n'
  if (cd 插件/dsh-go-march7th && node --test); then
    printf '✓ 插件 node 测试\n'
  else
    printf '✗ 插件 node 测试\n'
    FAIL=1
  fi
fi
run "敏感信息自查" python3 自查.py

printf '\n'
if [ "$FAIL" = 0 ]; then
  echo "全部通过。"
else
  echo "有失败项，见上面。"
fi
exit "$FAIL"

#!/usr/bin/env bash
set -euo pipefail

ROOTS=("application" "core" "integrations" "tg_bot")

# 禁用模式（静态闸门）：防止已知坑位回归。
PATTERNS=(
  "\\.set_value\\s*\\("  # 历史接口：SafeContextResult 不应再出现 set_value
)

if command -v rg >/dev/null 2>&1; then
  for p in "${PATTERNS[@]}"; do
    if rg -n "$p" "${ROOTS[@]}"; then
      echo "❌ Forbidden pattern matched: $p"
      exit 1
    fi
  done
else
  for p in "${PATTERNS[@]}"; do
    if grep -RInE "$p" "${ROOTS[@]}"; then
      echo "❌ Forbidden pattern matched: $p"
      exit 1
    fi
  done
fi

# data 路径默认值必须用绝对 /data/...，禁止相对 "data/..."。
# 相对路径在容器内（非 git 仓库、降权 appuser）解析不出 /data 卷，会在
# 建库/建目录时因 /app 不可写而崩溃；绝对 /data/... 才落在挂载卷。
# 说明：fallback_name="dedup/..." 之类是相对名，属正常用法，不在禁用之列。
DATA_PATH_ROOTS=("services" "crawler")
# 用 POSIX 字符类（[[:space:]] / [A-Za-z_]），确保 rg 与 grep -E 两个引擎都能命中。
DATA_PATH_PATTERNS=(
  'resolve_file_with_data_fallback\([[:space:]]*["'\'']data/'  # 直接传相对 data/ 字面量
  'DEFAULT_[A-Za-z_]*PATH[[:space:]]*=[[:space:]]*["'\'']data/' # 相对 data/ 默认常量
)
for p in "${DATA_PATH_PATTERNS[@]}"; do
  if command -v rg >/dev/null 2>&1; then
    hits="$(rg -n "$p" "${DATA_PATH_ROOTS[@]}" 2>/dev/null || true)"
  else
    hits="$(grep -RInE "$p" "${DATA_PATH_ROOTS[@]}" 2>/dev/null || true)"
  fi
  if [[ -n "$hits" ]]; then
    echo "❌ Forbidden pattern matched (data 路径默认值须用绝对 /data/...): $p"
    echo "$hits"
    exit 1
  fi
done

PYTHONPATH=. python -m tools.check_human_readable_logs
PYTHONPATH=. python -m tools.check_local_only_paths

echo "✅ ban-patterns passed"

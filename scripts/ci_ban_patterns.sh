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

PYTHONPATH=. python -m tools.check_human_readable_logs
PYTHONPATH=. python -m tools.check_local_only_paths

echo "✅ ban-patterns passed"

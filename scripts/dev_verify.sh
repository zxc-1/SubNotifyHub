#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

PRIMARY_PY="./.venv/bin/python3.12"
COMMON_GIT_DIR="$(git -C "$ROOT_DIR" rev-parse --git-common-dir 2>/dev/null || true)"
FALLBACK_PY=""
PY="$PRIMARY_PY"

if [[ -n "$COMMON_GIT_DIR" ]]; then
  if [[ "$COMMON_GIT_DIR" = /* ]]; then
    COMMON_GIT_DIR_ABS="$COMMON_GIT_DIR"
  else
    COMMON_GIT_DIR_ABS="$ROOT_DIR/$COMMON_GIT_DIR"
  fi

  if [[ -d "$COMMON_GIT_DIR_ABS" ]]; then
    COMMON_ROOT="$(cd -- "$(dirname -- "$COMMON_GIT_DIR_ABS")" && pwd)"
    FALLBACK_PY="$COMMON_ROOT/.venv/bin/python3.12"
  fi
fi

if [[ ! -x "$PY" ]]; then
  if [[ -n "$FALLBACK_PY" && "$FALLBACK_PY" != "$ROOT_DIR/.venv/bin/python3.12" && -x "$FALLBACK_PY" ]]; then
    PY="$FALLBACK_PY"
  else
    echo "未找到 repo-local Python 3.12，请先恢复 .venv / bootstrap。" >&2
    if [[ -n "$FALLBACK_PY" ]]; then
      echo "尝试过：$PRIMARY_PY 和 $FALLBACK_PY" >&2
    else
      echo "尝试过：$PRIMARY_PY" >&2
    fi
    exit 1
  fi
fi

PYTHONPATH=. "$PY" -m tools.run_guardrails --mode local

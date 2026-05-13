#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [[ -z "$ROOT_DIR" ]]; then
  echo "ensure_worktree_venv: 当前目录不在 git 仓库中。" >&2
  exit 1
fi

cd "$ROOT_DIR"

if [[ -x ".venv/bin/python3.12" || -x ".venv/bin/python" ]]; then
  exit 0
fi

COMMON_GIT_DIR="$(git -C "$ROOT_DIR" rev-parse --git-common-dir 2>/dev/null || true)"
if [[ -z "$COMMON_GIT_DIR" ]]; then
  echo "ensure_worktree_venv: 无法解析 git common dir。" >&2
  exit 1
fi

if [[ "$COMMON_GIT_DIR" = /* ]]; then
  COMMON_GIT_DIR_ABS="$COMMON_GIT_DIR"
else
  COMMON_GIT_DIR_ABS="$ROOT_DIR/$COMMON_GIT_DIR"
fi

if [[ ! -d "$COMMON_GIT_DIR_ABS" ]]; then
  echo "ensure_worktree_venv: git common dir 不存在: $COMMON_GIT_DIR_ABS" >&2
  exit 1
fi

COMMON_ROOT="$(cd -- "$(dirname -- "$COMMON_GIT_DIR_ABS")" && pwd)"
COMMON_VENV="$COMMON_ROOT/.venv"

if [[ "$COMMON_ROOT" = "$ROOT_DIR" ]]; then
  echo "ensure_worktree_venv: 当前仓库根目录缺少可用的 .venv，请先 bootstrap。" >&2
  exit 1
fi

if [[ ! -d "$COMMON_VENV" ]]; then
  echo "ensure_worktree_venv: 共享 .venv 不存在: $COMMON_VENV" >&2
  exit 1
fi

if [[ -L ".venv" || ( -e ".venv" && ! -d ".venv" ) ]]; then
  echo "ensure_worktree_venv: 当前 worktree 的 .venv 不是目录；请先手动处理后重试。" >&2
  exit 1
fi

mkdir -p ".venv"

if [[ -e ".venv/bin" || -L ".venv/bin" ]]; then
  if [[ ! -L ".venv/bin" && ! -d ".venv/bin" ]]; then
    echo "ensure_worktree_venv: 当前 worktree 的 .venv/bin 不可复用；请先手动处理后重试。" >&2
    exit 1
  fi
else
  ln -s "$COMMON_VENV/bin" ".venv/bin"
fi

if [[ ! -x ".venv/bin/python3.12" && ! -x ".venv/bin/python" ]]; then
  echo "ensure_worktree_venv: 已准备 worktree .venv/bin，但仍未找到可执行 Python。" >&2
  exit 1
fi

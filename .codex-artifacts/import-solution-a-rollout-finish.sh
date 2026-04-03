#!/usr/bin/env bash
set -euo pipefail

BUNDLE_PATH="/Users/dala/Desktop/项目/0322/SubNotifyHub/.codex-artifacts/solution-a-rollout-finish.bundle"
TARGET_DIR="${1:-}"
BRANCH="codex/solution-a-rollout-finish"

if [[ -z "${TARGET_DIR}" ]]; then
  echo "用法: $0 <target-dir>"
  echo "示例: $0 /tmp/SubNotifyHub-clone"
  exit 1
fi

if [[ ! -f "${BUNDLE_PATH}" ]]; then
  echo "未找到 bundle: ${BUNDLE_PATH}"
  exit 1
fi

mkdir -p "${TARGET_DIR}"
cd "${TARGET_DIR}"

if [[ ! -d .git ]]; then
  git init
fi

git fetch "${BUNDLE_PATH}" "${BRANCH}"
git switch -C "${BRANCH}" FETCH_HEAD

echo
echo "已导入分支: ${BRANCH}"
echo "当前目录: ${TARGET_DIR}"

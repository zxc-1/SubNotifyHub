#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="/Users/dala/Desktop/项目/0322/SubNotifyHub"
BRANCH="codex/solution-a-rollout-finish"
REMOTE_URL="${1:-}"

if [[ -z "${REMOTE_URL}" ]]; then
  echo "用法: $0 <remote-url>"
  echo "示例: $0 https://github.com/<owner>/<repo>.git"
  exit 1
fi

cd "${REPO_ROOT}"

if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "${REMOTE_URL}"
else
  git remote add origin "${REMOTE_URL}"
fi

git push -u origin "${BRANCH}"

echo
echo "已推送分支: ${BRANCH}"
echo "PR 草稿: ${REPO_ROOT}/.codex-artifacts/solution-a-rollout-finish-pr.md"

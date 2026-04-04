#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="/Users/dala/Desktop/项目/0322/SubNotifyHub"
REMOTE_URL="${1:-}"

if [[ -z "${REMOTE_URL}" ]]; then
  echo "用法: $0 <remote-url>"
  echo "示例: $0 https://github.com/<owner>/<repo>.git"
  exit 1
fi

cd "${REPO_ROOT}"
CURRENT_BRANCH="$(git rev-parse --abbrev-ref HEAD)"

if [[ "${CURRENT_BRANCH}" == "HEAD" ]]; then
  echo "当前仓库处于 detached HEAD，无法直接推送。请先切回需要推送的本地分支。" >&2
  exit 1
fi

if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "${REMOTE_URL}"
else
  git remote add origin "${REMOTE_URL}"
fi

git push -u origin "${CURRENT_BRANCH}"

echo
echo "已推送分支: ${CURRENT_BRANCH}"
echo "PR 草稿: ${REPO_ROOT}/.codex-artifacts/solution-a-rollout-finish-pr.md"

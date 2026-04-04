#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARTIFACT_DIR="${ROOT_DIR}/.codex-artifacts"
BUNDLE_FILE="${ARTIFACT_DIR}/solution-a-rollout-finish.bundle"
ARCHIVE_FILE="${ARTIFACT_DIR}/solution-a-rollout-delivery.tar.gz"
MANIFEST_FILE="${ARTIFACT_DIR}/solution-a-rollout-manifest.json"

file_size() {
  local path="$1"
  if [[ -f "${path}" ]]; then
    wc -c < "${path}" | tr -d ' '
  else
    echo "missing"
  fi
}

bundle_head="missing"
bundle_ref="HEAD"
if [[ -f "${BUNDLE_FILE}" ]]; then
  bundle_head="$(git bundle list-heads "${BUNDLE_FILE}" | awk 'NR==1 {print $1}')"
  bundle_ref="$(git bundle list-heads "${BUNDLE_FILE}" | awk 'NR==1 {print $2}')"
fi

remote_summary="未配置远端"
if git -C "${ROOT_DIR}" remote | grep -q .; then
  remote_summary="$(git -C "${ROOT_DIR}" remote -v | paste -sd ';' -)"
fi

cat <<EOF
仓库路径: ${ROOT_DIR}
当前分支: $(git -C "${ROOT_DIR}" rev-parse --abbrev-ref HEAD)
当前提交: $(git -C "${ROOT_DIR}" rev-parse HEAD)
核心 rollout 提交: 9799621
bundle 引用: ${bundle_ref}
bundle 提交: ${bundle_head}
bundle 大小(字节): $(file_size "${BUNDLE_FILE}")
整包大小(字节): $(file_size "${ARCHIVE_FILE}")
远端状态: ${remote_summary}
校验清单: ${ARTIFACT_DIR}/SHA256SUMS
机器清单: ${MANIFEST_FILE}
交付说明: ${ARTIFACT_DIR}/DELIVERY.md
EOF

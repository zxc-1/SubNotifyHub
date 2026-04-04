#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARTIFACT_DIR="${ROOT_DIR}/.codex-artifacts"
CHECKSUM_FILE="${ARTIFACT_DIR}/SHA256SUMS"
BUNDLE_FILE="${ARTIFACT_DIR}/solution-a-rollout-finish.bundle"
ARCHIVE_FILE="${ARTIFACT_DIR}/solution-a-rollout-delivery.tar.gz"
MANIFEST_FILE="${ARTIFACT_DIR}/solution-a-rollout-manifest.json"

CHECKSUM_TARGETS=(
  ".codex-artifacts/DELIVERY.md"
  ".codex-artifacts/solution-a-rollout-finish-pr.md"
  ".codex-artifacts/push-solution-a-rollout-finish.sh"
  ".codex-artifacts/import-solution-a-rollout-finish.sh"
  ".codex-artifacts/generate-solution-a-rollout-manifest.sh"
  ".codex-artifacts/report-solution-a-rollout-status.sh"
  ".codex-artifacts/smoke-test-solution-a-rollout-archive.sh"
  ".codex-artifacts/smoke-test-solution-a-rollout-import.sh"
  ".codex-artifacts/verify-solution-a-rollout-artifacts.sh"
  ".codex-artifacts/pack-solution-a-rollout-delivery.sh"
  ".codex-artifacts/refresh-solution-a-rollout-artifacts.sh"
)

cd "${ROOT_DIR}"

shasum -a 256 "${CHECKSUM_TARGETS[@]}" > "${CHECKSUM_FILE}"
rm -f "${BUNDLE_FILE}.lock" "${BUNDLE_FILE}" "${ARCHIVE_FILE}" "${MANIFEST_FILE}"
git bundle create "${BUNDLE_FILE}" codex/solution-a-rollout-finish
"${ARTIFACT_DIR}/verify-solution-a-rollout-artifacts.sh"
"${ARTIFACT_DIR}/smoke-test-solution-a-rollout-import.sh"
"${ARTIFACT_DIR}/generate-solution-a-rollout-manifest.sh"
"${ARTIFACT_DIR}/pack-solution-a-rollout-delivery.sh"
"${ARTIFACT_DIR}/smoke-test-solution-a-rollout-archive.sh"

echo "当前分支头: $(git rev-parse --short HEAD)"

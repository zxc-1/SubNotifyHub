#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARTIFACT_DIR="${ROOT_DIR}/.codex-artifacts"
ARCHIVE_PATH="${ARTIFACT_DIR}/solution-a-rollout-delivery.tar.gz"

cd "${ROOT_DIR}"

tar -czf "${ARCHIVE_PATH}" \
  .codex-artifacts/DELIVERY.md \
  .codex-artifacts/SHA256SUMS \
  .codex-artifacts/solution-a-rollout-finish-pr.md \
  .codex-artifacts/push-solution-a-rollout-finish.sh \
  .codex-artifacts/import-solution-a-rollout-finish.sh \
  .codex-artifacts/generate-solution-a-rollout-manifest.sh \
  .codex-artifacts/pack-solution-a-rollout-delivery.sh \
  .codex-artifacts/refresh-solution-a-rollout-artifacts.sh \
  .codex-artifacts/report-solution-a-rollout-status.sh \
  .codex-artifacts/smoke-test-solution-a-rollout-archive.sh \
  .codex-artifacts/smoke-test-solution-a-rollout-import.sh \
  .codex-artifacts/verify-solution-a-rollout-artifacts.sh \
  .codex-artifacts/solution-a-rollout-manifest.json \
  .codex-artifacts/solution-a-rollout-finish.bundle

echo "已生成交付压缩包: ${ARCHIVE_PATH}"

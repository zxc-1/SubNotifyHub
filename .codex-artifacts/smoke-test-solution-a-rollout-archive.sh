#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARTIFACT_DIR="${ROOT_DIR}/.codex-artifacts"
ARCHIVE_FILE="${ARTIFACT_DIR}/solution-a-rollout-delivery.tar.gz"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/solution-a-rollout-archive.XXXXXX")"
EXTRACT_DIR="${TMP_DIR}/extracted"
IMPORT_DIR="${TMP_DIR}/imported"

cleanup() {
  rm -rf "${TMP_DIR}"
}

trap cleanup EXIT

if [[ ! -f "${ARCHIVE_FILE}" ]]; then
  echo "未找到交付压缩包: ${ARCHIVE_FILE}" >&2
  exit 1
fi

mkdir -p "${EXTRACT_DIR}"
tar -xzf "${ARCHIVE_FILE}" -C "${EXTRACT_DIR}"
git -C "${EXTRACT_DIR}" init >/dev/null

for path in \
  ".codex-artifacts/DELIVERY.md" \
  ".codex-artifacts/SHA256SUMS" \
  ".codex-artifacts/solution-a-rollout-manifest.json" \
  ".codex-artifacts/import-solution-a-rollout-finish.sh" \
  ".codex-artifacts/verify-solution-a-rollout-artifacts.sh" \
  ".codex-artifacts/solution-a-rollout-finish.bundle"; do
  if [[ ! -f "${EXTRACT_DIR}/${path}" ]]; then
    echo "压缩包缺少文件: ${path}" >&2
    exit 1
  fi
done

bash "${EXTRACT_DIR}/.codex-artifacts/verify-solution-a-rollout-artifacts.sh" >/dev/null
bash "${EXTRACT_DIR}/.codex-artifacts/import-solution-a-rollout-finish.sh" "${IMPORT_DIR}" >/dev/null

ARCHIVE_HEAD="$(python3 - <<'PY' "${EXTRACT_DIR}/.codex-artifacts/solution-a-rollout-manifest.json"
import json
import pathlib
import sys

data = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
print(data["head_commit"])
PY
)"
IMPORTED_HEAD="$(git -C "${IMPORT_DIR}" rev-parse codex/solution-a-rollout-finish)"

if [[ "${ARCHIVE_HEAD}" != "${IMPORTED_HEAD}" ]]; then
  echo "压缩包导入后的提交头不一致: archive=${ARCHIVE_HEAD} imported=${IMPORTED_HEAD}" >&2
  exit 1
fi

echo "整包交付冒烟测试通过: ${IMPORTED_HEAD}"

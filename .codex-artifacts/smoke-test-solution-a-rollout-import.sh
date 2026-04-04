#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARTIFACT_DIR="${ROOT_DIR}/.codex-artifacts"
IMPORT_SCRIPT="${ARTIFACT_DIR}/import-solution-a-rollout-finish.sh"
IMPORT_BRANCH="solution-a-rollout-import"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/solution-a-rollout-smoke.XXXXXX")"

cleanup() {
  rm -rf "${TMP_DIR}"
}

trap cleanup EXIT

"${IMPORT_SCRIPT}" "${TMP_DIR}" >/dev/null

SOURCE_HEAD="$(git -C "${ROOT_DIR}" rev-parse HEAD)"
IMPORTED_HEAD="$(git -C "${TMP_DIR}" rev-parse "${IMPORT_BRANCH}")"
IMPORTED_BRANCH="$(git -C "${TMP_DIR}" branch --show-current)"

if [[ "${SOURCE_HEAD}" != "${IMPORTED_HEAD}" ]]; then
  echo "导入后的提交头不一致: source=${SOURCE_HEAD} imported=${IMPORTED_HEAD}" >&2
  exit 1
fi

if [[ "${IMPORTED_BRANCH}" != "${IMPORT_BRANCH}" ]]; then
  echo "导入后的分支不正确: ${IMPORTED_BRANCH}" >&2
  exit 1
fi

echo "bundle 导入冒烟测试通过: ${IMPORT_BRANCH} @ ${IMPORTED_HEAD}"

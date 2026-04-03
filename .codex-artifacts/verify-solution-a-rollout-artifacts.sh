#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CHECKSUM_FILE="${ROOT_DIR}/.codex-artifacts/SHA256SUMS"

if [[ ! -f "${CHECKSUM_FILE}" ]]; then
  echo "缺少校验清单: ${CHECKSUM_FILE}" >&2
  exit 1
fi

cd "${ROOT_DIR}"
shasum -a 256 -c ".codex-artifacts/SHA256SUMS"

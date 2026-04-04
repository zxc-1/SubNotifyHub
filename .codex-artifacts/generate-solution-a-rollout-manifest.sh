#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARTIFACT_DIR="${ROOT_DIR}/.codex-artifacts"
MANIFEST_FILE="${ARTIFACT_DIR}/solution-a-rollout-manifest.json"
BUNDLE_FILE="${ARTIFACT_DIR}/solution-a-rollout-finish.bundle"
ARCHIVE_FILE="${ARTIFACT_DIR}/solution-a-rollout-delivery.tar.gz"

python3 - <<'PY' "${ROOT_DIR}" "${ARTIFACT_DIR}" "${MANIFEST_FILE}" "${BUNDLE_FILE}" "${ARCHIVE_FILE}"
import json
import pathlib
import subprocess
import sys

root_dir = pathlib.Path(sys.argv[1])
artifact_dir = pathlib.Path(sys.argv[2])
manifest_file = pathlib.Path(sys.argv[3])
bundle_file = pathlib.Path(sys.argv[4])
archive_file = pathlib.Path(sys.argv[5])


def git(*args: str) -> str:
    return subprocess.check_output(["git", "-C", str(root_dir), *args], text=True).strip()


def file_size(path: pathlib.Path):
    return path.stat().st_size if path.exists() else None


remote_lines = subprocess.run(
    ["git", "-C", str(root_dir), "remote", "-v"],
    text=True,
    capture_output=True,
    check=True,
).stdout.splitlines()

bundle_head = None
bundle_ref = None
if bundle_file.exists():
    bundle_lines = subprocess.check_output(
        ["git", "bundle", "list-heads", str(bundle_file)],
        text=True,
    ).splitlines()
    if bundle_lines:
        parts = bundle_lines[0].split()
        bundle_head = parts[0]
        bundle_ref = parts[1] if len(parts) > 1 else None

artifacts = [
    {
        "path": ".codex-artifacts/DELIVERY.md",
        "kind": "documentation",
        "verification": "sha256",
        "size_bytes": file_size(artifact_dir / "DELIVERY.md"),
    },
    {
        "path": ".codex-artifacts/SHA256SUMS",
        "kind": "checksum_list",
        "verification": "self",
        "size_bytes": file_size(artifact_dir / "SHA256SUMS"),
    },
    {
        "path": ".codex-artifacts/solution-a-rollout-finish-pr.md",
        "kind": "pr_draft",
        "verification": "sha256",
        "size_bytes": file_size(artifact_dir / "solution-a-rollout-finish-pr.md"),
    },
    {
        "path": ".codex-artifacts/push-solution-a-rollout-finish.sh",
        "kind": "push_helper",
        "verification": "sha256",
        "size_bytes": file_size(artifact_dir / "push-solution-a-rollout-finish.sh"),
    },
    {
        "path": ".codex-artifacts/import-solution-a-rollout-finish.sh",
        "kind": "import_helper",
        "verification": "sha256",
        "size_bytes": file_size(artifact_dir / "import-solution-a-rollout-finish.sh"),
    },
    {
        "path": ".codex-artifacts/report-solution-a-rollout-status.sh",
        "kind": "status_report",
        "verification": "sha256",
        "size_bytes": file_size(artifact_dir / "report-solution-a-rollout-status.sh"),
    },
    {
        "path": ".codex-artifacts/smoke-test-solution-a-rollout-archive.sh",
        "kind": "archive_smoke_test",
        "verification": "sha256",
        "size_bytes": file_size(artifact_dir / "smoke-test-solution-a-rollout-archive.sh"),
    },
    {
        "path": ".codex-artifacts/smoke-test-solution-a-rollout-import.sh",
        "kind": "smoke_test",
        "verification": "sha256",
        "size_bytes": file_size(artifact_dir / "smoke-test-solution-a-rollout-import.sh"),
    },
    {
        "path": ".codex-artifacts/verify-solution-a-rollout-artifacts.sh",
        "kind": "verification_helper",
        "verification": "sha256+git_bundle_verify",
        "size_bytes": file_size(artifact_dir / "verify-solution-a-rollout-artifacts.sh"),
    },
    {
        "path": ".codex-artifacts/pack-solution-a-rollout-delivery.sh",
        "kind": "packaging_helper",
        "verification": "sha256",
        "size_bytes": file_size(artifact_dir / "pack-solution-a-rollout-delivery.sh"),
    },
    {
        "path": ".codex-artifacts/refresh-solution-a-rollout-artifacts.sh",
        "kind": "refresh_helper",
        "verification": "sha256",
        "size_bytes": file_size(artifact_dir / "refresh-solution-a-rollout-artifacts.sh"),
    },
    {
        "path": ".codex-artifacts/generate-solution-a-rollout-manifest.sh",
        "kind": "manifest_helper",
        "verification": "sha256",
        "size_bytes": file_size(artifact_dir / "generate-solution-a-rollout-manifest.sh"),
    },
    {
        "path": ".codex-artifacts/solution-a-rollout-finish.bundle",
        "kind": "git_bundle",
        "verification": "git_bundle_verify",
        "size_bytes": file_size(bundle_file),
        "head_commit": bundle_head,
    },
    {
        "path": ".codex-artifacts/solution-a-rollout-delivery.tar.gz",
        "kind": "archive",
        "verification": "tar_readable",
        "size_bytes": file_size(archive_file),
    },
]

manifest = {
    "schema_version": 1,
    "repository_path": str(root_dir),
    "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
    "head_commit": git("rev-parse", "HEAD"),
    "core_rollout_commit": "9799621",
    "bundle_ref": bundle_ref,
    "bundle_head_commit": bundle_head,
    "remote_configured": bool(remote_lines),
    "remote_entries": remote_lines,
    "artifacts": artifacts,
}

manifest_file.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY

echo "已生成交付清单: ${MANIFEST_FILE}"

"""共享 strict hotspot 真相源。"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Sequence

STRICT_HOTSPOT_PATHS = (
    "tg_bot/features/cloud115",
    "tg_bot/features/share/callbacks.py",
    "douban_hotlist",
    "crawler/config.py",
    "services/crawler/usecases.py",
    "crawler/pipeline/run_job.py",
    "crawler/service_loops.py",
    "crawler/service.py",
    "crawler/subscriptions/loop.py",
    "tg_bot/features/hdhive/action_discovery.py",
    "tg_bot/common/parser_share.py",
    "tg_bot/infra/telegram_api.py",
    "services/dedup/services/scanner.py",
    "services/dedup/factory.py",
    "integrations/cd2_client.py",
    "integrations/cloud115/client.py",
    "api/webhook.py",
    "core/logging/logging_setup.py",
    "core/middleware/response_envelope.py",
    "application/usecases/share_resolver",
    "integrations/share115",
    "notifier/mediahelp/format.py",
    "notifier/notifiers/aggregator.py",
    "notifier/telegram",
    "notifier/worker.py",
    "services/tgbot/usecases.py",
)

CLASSIFICATION_SURFACE_PRECEDENCE = (
    "workflow_surface",
    "pre_commit_surface",
    "guardrail_script_surface",
    "baseline_surface",
    "contract_surface",
    "active_guardrail_docs_surface",
)

GUARDRAIL_TRUTH_SOURCE_SURFACES = {
    "workflow_surface": (".github/workflows/",),
    "pre_commit_surface": (".pre-commit-config.yaml",),
    "guardrail_script_surface": (
        "tools/check_layering.py",
        "tools/check_modularity.py",
        "tools/scan_swallowed_exceptions.py",
    ),
    "baseline_surface": ("tools/baselines/",),
    "contract_surface": ("tests/contract/",),
}

ACTIVE_GUARDRAIL_DOC_MARKERS = {
    "docs/CI_LAYERED_STRATEGY.md": (
        "当前工程门禁分类词表与累积验证",
        "现行 PR gate",
        "guardrail truth source",
    ),
    "docs/GOVERNANCE_LEDGER.md": (
        "当前工程门禁分类词表与累积验证",
        "现行口径",
        "guardrail truth source",
    ),
}

DOC_ONLY_PATTERNS = (
    "docs/",
    "README.md",
)

FLAG_KEYS = (
    "docs_only",
    "python_code",
    "ci_files",
    "guardrail_truth_sources",
    *CLASSIFICATION_SURFACE_PRECEDENCE,
)


def _normalize_relpath(raw_path: str) -> str:
    normalized = str(PurePosixPath(str(raw_path).strip()))
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _matches_hotspot(path: str, hotspot: str) -> bool:
    normalized = _normalize_relpath(path)
    return normalized == hotspot or normalized.startswith(f"{hotspot}/")


def touches_strict_hotspots(paths: Sequence[str]) -> bool:
    return any(_matches_hotspot(path, hotspot) for path in paths for hotspot in STRICT_HOTSPOT_PATHS)


def _new_classification_result() -> dict[str, Any]:
    result: dict[str, Any] = {key: False for key in FLAG_KEYS}
    result["docs_only"] = True
    result["reasons"] = {
        "docs_only_paths": [],
        "docs_only_blockers": [],
    }
    return result


def _append_reason(result: dict[str, Any], key: str, value: str) -> None:
    reasons = result["reasons"]
    bucket = reasons.setdefault(key, [])
    if value not in bucket:
        bucket.append(value)


def _is_doc_only_path(path: str) -> bool:
    normalized = _normalize_relpath(path)
    return any(normalized == pattern or normalized.startswith(pattern) for pattern in DOC_ONLY_PATTERNS)


def _is_python_code_path(path: str) -> bool:
    normalized = _normalize_relpath(path)
    return normalized.endswith(".py") and not normalized.startswith(".github/workflows/")


def _is_ci_file_path(path: str) -> bool:
    normalized = _normalize_relpath(path)
    return normalized.startswith(".github/workflows/") or normalized == ".pre-commit-config.yaml"


def _matches_surface_path(path: str, pattern: str) -> bool:
    normalized = _normalize_relpath(path)
    return normalized == pattern or normalized.startswith(pattern)


def _accumulate_docs_only(result: dict[str, Any], path: str) -> None:
    normalized = _normalize_relpath(path)
    if _is_doc_only_path(normalized):
        _append_reason(result, "docs_only_paths", normalized)
        return
    result["docs_only"] = False
    _append_reason(result, "docs_only_blockers", normalized)


def _accumulate_language_surfaces(result: dict[str, Any], path: str) -> None:
    normalized = _normalize_relpath(path)
    if _is_python_code_path(normalized):
        result["python_code"] = True
        _append_reason(result, "python_code", normalized)
    if _is_ci_file_path(normalized):
        result["ci_files"] = True
        _append_reason(result, "ci_files", normalized)


def _accumulate_machine_surfaces(result: dict[str, Any], path: str) -> None:
    normalized = _normalize_relpath(path)
    for surface, patterns in GUARDRAIL_TRUTH_SOURCE_SURFACES.items():
        if any(_matches_surface_path(normalized, pattern) for pattern in patterns):
            result[surface] = True
            result["guardrail_truth_sources"] = True
            _append_reason(result, surface, normalized)


def _accumulate_active_doc_markers(
    result: dict[str, Any],
    path: str,
    *,
    read_patch: Callable[[str], str],
) -> None:
    normalized = _normalize_relpath(path)
    markers = ACTIVE_GUARDRAIL_DOC_MARKERS.get(normalized)
    if not markers:
        return
    patch_text = read_patch(normalized)
    for marker in markers:
        if marker in patch_text:
            result["active_guardrail_docs_surface"] = True
            result["guardrail_truth_sources"] = True
            result["docs_only"] = False
            _append_reason(result, "active_guardrail_docs_surface", normalized)
            _append_reason(result, "active_guardrail_doc_markers", f"{normalized}::{marker}")
            _append_reason(result, "docs_only_promoted_by_markers", normalized)
            return


def _conservative_short_circuit(reason: str) -> dict[str, Any]:
    result = _new_classification_result()
    result["docs_only"] = False
    result["python_code"] = True
    result["ci_files"] = True
    result["guardrail_truth_sources"] = True
    _append_reason(result, "event_name", reason)
    return result


def classify_changes(paths: Sequence[str], *, read_patch: Callable[[str], str]) -> dict[str, Any]:
    result = _new_classification_result()
    normalized_paths = [_normalize_relpath(path) for path in paths if _normalize_relpath(path)]
    if not normalized_paths:
        return _conservative_short_circuit("empty_diff")
    for path in normalized_paths:
        _accumulate_docs_only(result, path)
        _accumulate_language_surfaces(result, path)
        _accumulate_machine_surfaces(result, path)
        _accumulate_active_doc_markers(result, path, read_patch=read_patch)
    return result


def _read_changed_paths_from_git(base_sha: str, head_sha: str) -> list[str]:
    result = subprocess.run(
        ["git", "diff", "--name-only", base_sha, head_sha],
        check=True,
        capture_output=True,
        text=True,
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _build_git_patch_reader(base_sha: str, head_sha: str) -> Callable[[str], str]:
    def read_patch(path: str) -> str:
        result = subprocess.run(
            ["git", "diff", "--unified=0", base_sha, head_sha, "--", path],
            check=True,
            capture_output=True,
            text=True,
        )
        return result.stdout

    return read_patch


def _build_worktree_patch_reader() -> Callable[[str], str]:
    def read_patch(path: str) -> str:
        file_path = Path(path)
        if not file_path.exists():
            return ""
        try:
            return file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return ""

    return read_patch


def _build_empty_patch_reader() -> Callable[[str], str]:
    def read_patch(_path: str) -> str:
        return ""

    return read_patch


def _extract_flag_map(result: dict[str, Any]) -> dict[str, bool]:
    return {key: bool(result[key]) for key in FLAG_KEYS}


def _serialize_classification_payload(result: dict[str, Any], *, include_reasons: bool) -> str:
    payload: dict[str, Any] = {"flags": _extract_flag_map(result)}
    if include_reasons:
        payload["reasons"] = result["reasons"]
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _write_github_output(path: str, result: dict[str, Any]) -> None:
    lines = [f"{key}={str(bool(result[key])).lower()}" for key in FLAG_KEYS]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _emit_text_output(result: dict[str, Any], *, include_reasons: bool) -> None:
    lines = [f"{key}={str(bool(result[key])).lower()}" for key in FLAG_KEYS]
    if include_reasons:
        lines.append(f"reasons={json.dumps(result['reasons'], ensure_ascii=False, sort_keys=True)}")
    sys.stdout.write("\n".join(lines) + "\n")


def run_classify_changes(
    *,
    event_name: str,
    changed_paths: Sequence[str],
    base_sha: str | None,
    head_sha: str | None,
    output_format: str,
    include_reasons: bool,
    github_output_path: str | None,
) -> int:
    if event_name == "merge_group":
        result = _conservative_short_circuit("merge_group")
    else:
        if changed_paths:
            paths = list(changed_paths)
            read_patch = _build_git_patch_reader(base_sha, head_sha) if base_sha and head_sha else _build_empty_patch_reader()
        elif base_sha and head_sha:
            paths = _read_changed_paths_from_git(base_sha, head_sha)
            read_patch = _build_git_patch_reader(base_sha, head_sha)
        else:
            paths = []
            read_patch = _build_worktree_patch_reader()
        result = classify_changes(paths, read_patch=read_patch)

    if github_output_path:
        _write_github_output(github_output_path, result)

    if output_format == "json":
        sys.stdout.write(_serialize_classification_payload(result, include_reasons=include_reasons) + "\n")
    else:
        _emit_text_output(result, include_reasons=include_reasons)
    return 0


def run_strict_modularity() -> int:
    from tools import check_modularity

    return check_modularity.main(["--paths", *STRICT_HOTSPOT_PATHS])


def run_pre_commit_modularity(paths: Sequence[str]) -> int:
    if not paths:
        return run_strict_modularity()
    if not touches_strict_hotspots(paths):
        return 0
    return run_strict_modularity()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Resolve shared guardrail target commands.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("check-modularity", help="Run strict hotspot modularity on the shared registry.")

    pre_commit = subparsers.add_parser(
        "pre-commit-check-modularity",
        help="Run strict hotspot modularity when staged files touch the shared registry.",
    )
    pre_commit.add_argument("paths", nargs="*")

    classify = subparsers.add_parser(
        "classify-changes",
        help="Classify changed files for guardrail surfaces and CI outputs.",
    )
    classify.add_argument("--event-name", default="pull_request")
    classify.add_argument("--base-sha")
    classify.add_argument("--head-sha")
    classify.add_argument("--changed-path", action="append", default=[])
    classify.add_argument("--format", choices=("text", "json"), default="text")
    classify.add_argument("--include-reasons", action="store_true")
    classify.add_argument("--write-github-output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args([] if argv is None else argv)
    if args.command == "check-modularity":
        return run_strict_modularity()
    if args.command == "pre-commit-check-modularity":
        return run_pre_commit_modularity(args.paths)
    if args.command == "classify-changes":
        return run_classify_changes(
            event_name=args.event_name,
            changed_paths=args.changed_path,
            base_sha=args.base_sha,
            head_sha=args.head_sha,
            output_format=args.format,
            include_reasons=args.include_reasons,
            github_output_path=args.write_github_output,
        )
    raise ValueError(f"Unsupported guardrail target command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

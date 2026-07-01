"""Guardrail manifest 的 CLI / 分类适配层。"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Sequence

from tools.guardrail_manifest import (
    ACTIVE_GUARDRAIL_DOC_MARKERS,
    CLASSIFICATION_SURFACE_PRECEDENCE,
    DOC_ONLY_PATTERNS,
    GUARDRAIL_TRUTH_SOURCE_SURFACES,
    STRICT_HOTSPOT_PATHS,
    iter_pr_gate_contract_targets,
)

FLAG_KEYS = (
    "docs_only",
    "python_code",
    "ci_files",
    "guardrail_truth_sources",
    *CLASSIFICATION_SURFACE_PRECEDENCE,
)

MAIN_FULL_OUTPUT_KEYS = (
    "docs_only",
    "ci_only",
    "tests_only",
    "run_lint",
    "run_unit",
    "run_integration",
    "run_contract",
    "run_property",
    "unit_pytest_targets",
    "integration_pytest_targets",
    "contract_pytest_targets",
    "property_pytest_targets",
)

ZERO_SHA = "0000000000000000000000000000000000000000"

LINT_STAGE_CHOICES = (
    "ruff",
    "compile",
    "ban-patterns",
    "local-only-paths",
    "layering",
    "modularity",
    "modularity-strict-hotspots",
    "swallowed-exceptions",
    "typecheck",
)
UNIT_FAST_STAGE_CHOICES = ("unit", "unit-strict")
UNIT_FAST_DEFAULT_STAGE_CHOICES = ("unit-strict",)
INTEGRATION_STAGE_CHOICES = ("integration", "integration-strict")
INTEGRATION_DEFAULT_STAGE_CHOICES = ("integration-strict",)

R1_TG_ENTRY_OWNER_WRITE_SET = (
    "tg_bot/app/router.py",
    "tg_bot/app/dispatcher.py",
    "tg_bot/app/dispatch_message.py",
    "tg_bot/app/feature_registry.py",
    "tg_bot/app/url_handler_registry.py",
    "tg_bot/common/parser.py",
    "tg_bot/features/share/service.py",
    "tg_bot/features/share/callback_compat.py",
)

R1_TG_ENTRY_EXCLUDED_PATHS = (
    "tg_bot/features/cloud115/__init__.py",
    "tg_bot/features/cloud115/service.py",
    "tg_bot/features/cloud115/offline_file_confirm.py",
    "tg_bot/app/parse_urls.py",
    "tg_bot/common/parser_share.py",
    "tg_bot/features/share/callbacks.py",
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


def _resolve_git_base_sha(base_sha: str | None, head_sha: str | None) -> str | None:
    if not head_sha:
        return base_sha
    if base_sha and base_sha != ZERO_SHA:
        return base_sha
    result = subprocess.run(
        ["git", "rev-parse", f"{head_sha}~1"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return None
    resolved = result.stdout.strip()
    return resolved or None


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


def _resolve_classification_inputs(
    *,
    changed_paths: Sequence[str],
    base_sha: str | None,
    head_sha: str | None,
) -> tuple[list[str], Callable[[str], str]]:
    if changed_paths:
        paths = list(changed_paths)
        resolved_base = _resolve_git_base_sha(base_sha, head_sha)
        read_patch = _build_git_patch_reader(resolved_base, head_sha) if resolved_base and head_sha else _build_empty_patch_reader()
        return paths, read_patch

    resolved_base = _resolve_git_base_sha(base_sha, head_sha)
    if resolved_base and head_sha:
        return _read_changed_paths_from_git(resolved_base, head_sha), _build_git_patch_reader(resolved_base, head_sha)

    return [], _build_worktree_patch_reader()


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


def _write_github_output_values(path: str, values: dict[str, str]) -> None:
    lines = [f"{key}={values.get(key, '')}" for key in MAIN_FULL_OUTPUT_KEYS]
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
        paths, read_patch = _resolve_classification_inputs(
            changed_paths=changed_paths,
            base_sha=base_sha,
            head_sha=head_sha,
        )
        result = classify_changes(paths, read_patch=read_patch)

    if github_output_path:
        _write_github_output(github_output_path, result)

    if output_format == "json":
        sys.stdout.write(_serialize_classification_payload(result, include_reasons=include_reasons) + "\n")
    else:
        _emit_text_output(result, include_reasons=include_reasons)
    return 0


def _is_ci_only_path(path: str) -> bool:
    return _normalize_relpath(path).startswith(".github/")


def _is_tests_only_path(path: str) -> bool:
    return _normalize_relpath(path).startswith("tests/")


def _is_python_or_test_config_path(path: str) -> bool:
    normalized = _normalize_relpath(path)
    return normalized.endswith(".py") or normalized in {"pytest.ini", "conftest.py", "tests/conftest.py"}


def _is_dependency_or_runtime_config_path(path: str) -> bool:
    normalized = _normalize_relpath(path)
    return normalized in {"pyproject.toml", "Dockerfile", "docker-compose.yaml"} or normalized.startswith("requirements/")


def _touches_integration_surface(path: str) -> bool:
    normalized = _normalize_relpath(path)
    return (
        normalized.startswith(
            (
                "api/",
                "application/",
                "apps/",
                "crawler/",
                "core/",
                "domain/",
                "integrations/",
                "forward_bridge/",
                "bootstrap/",
            )
        )
        or normalized == "docker-entrypoint.sh"
    )


def _touches_core_surface(path: str) -> bool:
    normalized = _normalize_relpath(path)
    return normalized.startswith(("core/", "domain/", "crawler/"))


def _main_full_integration_targets() -> list[str]:
    from tools.runtime_policy_targets import iter_integration_targets_for_lane

    return list(iter_integration_targets_for_lane("main_full"))


def _join_targets(targets: Sequence[str]) -> str:
    return " ".join(targets)


def plan_main_full_outputs(  # noqa: C901  # modularity: ignore
    paths: Sequence[str],
    *,
    classification: dict[str, Any],
    force_full: bool = False,
) -> dict[str, str]:
    normalized_paths = [_normalize_relpath(path) for path in paths if _normalize_relpath(path)]
    conservative_full = force_full or not normalized_paths

    docs_only = bool(classification["docs_only"]) and not conservative_full
    ci_only = bool(normalized_paths) and all(_is_ci_only_path(path) for path in normalized_paths)
    tests_only = bool(normalized_paths) and all(_is_tests_only_path(path) for path in normalized_paths)

    touched_tests = any(_is_tests_only_path(path) for path in normalized_paths)
    touched_python = any(_is_python_or_test_config_path(path) for path in normalized_paths)
    touched_deps = any(_is_dependency_or_runtime_config_path(path) for path in normalized_paths)
    touched_integration_surface = any(_touches_integration_surface(path) for path in normalized_paths)
    touched_core = any(_touches_core_surface(path) for path in normalized_paths)

    touched_unit_tests = False
    touched_integration_tests = False
    touched_contract_tests = False
    touched_property_tests = False
    touched_test_support = False
    touched_unit_suite_dir = False
    touched_property_suite_dir = False
    root_level_unit_targets: list[str] = []
    root_level_property_targets: list[str] = []

    for path in normalized_paths:
        if path.startswith("tests/integration/"):
            touched_integration_tests = True
        elif path.startswith("tests/contract/"):
            touched_contract_tests = True
        elif path.startswith("tests/property/"):
            touched_property_tests = True
            touched_property_suite_dir = True
        elif path.startswith("tests/unit/"):
            touched_unit_tests = True
            touched_unit_suite_dir = True
        elif path.startswith("tests/"):
            name = PurePosixPath(path).name
            if path.startswith("tests/test_") and "properties" in name and path.endswith(".py"):
                touched_property_tests = True
                root_level_property_targets.append(path)
            elif path.startswith("tests/test_") and path.endswith(".py"):
                touched_unit_tests = True
                root_level_unit_targets.append(path)
            else:
                touched_test_support = True

    run_lint = False
    run_unit = False
    run_integration = False
    run_contract = False
    run_property = False

    if conservative_full:
        run_lint = True
        run_unit = True
        run_integration = True
        run_contract = True
        run_property = True
        docs_only = False
        ci_only = False
        tests_only = False
    elif not docs_only:
        run_lint = True
        if ci_only:
            run_unit = True
        elif tests_only:
            run_unit = touched_unit_tests
            run_integration = touched_integration_tests
            run_contract = touched_contract_tests
            run_property = touched_property_tests
        else:
            if touched_python or touched_deps or touched_tests:
                run_unit = True
            if touched_integration_surface or touched_deps:
                run_integration = True
            if touched_deps or touched_integration_surface:
                run_contract = True
            if touched_property_tests or touched_core or touched_deps:
                run_property = True

        if touched_test_support:
            run_unit = True
            run_integration = True
            run_contract = True
            run_property = True

    unit_targets: list[str] = []
    integration_targets: list[str] = []
    contract_targets: list[str] = []
    property_targets: list[str] = []

    if run_unit:
        if tests_only and not touched_test_support:
            if touched_unit_suite_dir:
                unit_targets.append("tests/unit")
        else:
            unit_targets.append("tests/unit")
        unit_targets.extend(root_level_unit_targets)

    if run_integration:
        integration_targets.extend(_main_full_integration_targets())

    if run_contract:
        contract_targets.append("tests/contract")

    if run_property:
        if tests_only and not touched_test_support:
            if touched_property_suite_dir:
                property_targets.append("tests/property")
        else:
            property_targets.append("tests/property")
        property_targets.extend(root_level_property_targets)

    return {
        "docs_only": str(docs_only).lower(),
        "ci_only": str(ci_only).lower(),
        "tests_only": str(tests_only).lower(),
        "run_lint": str(run_lint).lower(),
        "run_unit": str(run_unit).lower(),
        "run_integration": str(run_integration).lower(),
        "run_contract": str(run_contract).lower(),
        "run_property": str(run_property).lower(),
        "unit_pytest_targets": _join_targets(unit_targets),
        "integration_pytest_targets": _join_targets(integration_targets),
        "contract_pytest_targets": _join_targets(contract_targets),
        "property_pytest_targets": _join_targets(property_targets),
    }


def run_plan_main_full(
    *,
    event_name: str,
    changed_paths: Sequence[str],
    base_sha: str | None,
    head_sha: str | None,
    force_full: bool,
    output_format: str,
    include_reasons: bool,
    github_output_path: str | None,
) -> int:
    if event_name == "workflow_dispatch":
        paths: list[str] = []
        classification = _conservative_short_circuit("workflow_dispatch")
        force_full = True
    elif event_name == "merge_group":
        paths = []
        classification = _conservative_short_circuit("merge_group")
        force_full = True
    else:
        paths, read_patch = _resolve_classification_inputs(
            changed_paths=changed_paths,
            base_sha=base_sha,
            head_sha=head_sha,
        )
        classification = classify_changes(paths, read_patch=read_patch)

    outputs = plan_main_full_outputs(paths, classification=classification, force_full=force_full)
    if github_output_path:
        _write_github_output_values(github_output_path, outputs)

    payload: dict[str, Any] = {"outputs": outputs}
    if include_reasons:
        payload["classification"] = {
            "flags": _extract_flag_map(classification),
            "reasons": classification["reasons"],
        }
    if output_format == "json":
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
    else:
        sys.stdout.write("\n".join(f"{key}={value}" for key, value in outputs.items()) + "\n")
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


def _artifacts_dir() -> Path:
    path = Path("artifacts")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _repo_env(**updates: str) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = "."
    env.update(updates)
    return env


def _python_cmd(*args: str) -> list[str]:
    return [sys.executable, *args]


def _tool_cmd(name: str, *args: str) -> list[str]:
    tool_path = Path(sys.executable).with_name(name)
    executable = str(tool_path) if tool_path.exists() else name
    return [executable, *args]


def _run_command(command: Sequence[str], *, env: dict[str, str] | None = None) -> int:
    result = subprocess.run(list(command), check=False, env=env)
    return int(result.returncode)


def _tracked_python_files() -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "*.py"],
        check=False,
        stdout=subprocess.PIPE,
    )
    if result.returncode != 0:
        return []
    return [decoded for path in result.stdout.split(b"\0") if path and (decoded := path.decode("utf-8")) and Path(decoded).is_file()]


def _iter_chunks(items: Sequence[str], *, size: int) -> Iterable[Sequence[str]]:
    for offset in range(0, len(items), size):
        yield items[offset : offset + size]


def _run_ruff_stage() -> int:
    for command in (
        _tool_cmd("ruff", "check", ".", "--output-format=github"),
        _tool_cmd("ruff", "format", "--check", "."),
    ):
        code = _run_command(command, env=_repo_env())
        if code != 0:
            return code
    return 0


def _run_compile_stage() -> int:
    env = _repo_env()
    python_files = _tracked_python_files()
    if not python_files:
        return 0
    with tempfile.TemporaryDirectory() as pycache_dir:
        env["PYTHONPYCACHEPREFIX"] = pycache_dir
        for chunk in _iter_chunks(python_files, size=200):
            code = _run_command(_python_cmd("-m", "py_compile", *chunk), env=env)
            if code != 0:
                return code
        return 0


def _run_ban_patterns_stage() -> int:
    return _run_command(["bash", "scripts/ci_ban_patterns.sh"], env=_repo_env())


def _run_layering_stage() -> int:
    return _run_command(
        _python_cmd("-m", "tools.check_layering", "--baseline", "tools/baselines/check_layering.txt"),
        env=_repo_env(),
    )


def _run_local_only_paths_stage() -> int:
    return _run_command(_python_cmd("-m", "tools.check_local_only_paths"), env=_repo_env())


def _run_modularity_stage() -> int:
    return _run_command(
        _python_cmd("-m", "tools.check_modularity"),
        env=_repo_env(
            MODULARITY_MAX_FUNC_LINES="200",
            MODULARITY_MAX_FILE_LINES="1500",
            MODULARITY_MAX_COMPLEXITY="12",
        ),
    )


def _run_modularity_strict_hotspots_stage() -> int:
    return run_strict_modularity()


def _run_swallowed_exceptions_stage() -> int:
    return _run_command(_python_cmd("-m", "tools.scan_swallowed_exceptions", "--summary"), env=_repo_env())


def _run_typecheck_stage() -> int:
    for command in (
        ["npm", "ci"],
        _python_cmd("-m", "tools.typecheck_targets", "run-pyright", "phase1"),
        _python_cmd("-m", "tools.typecheck_targets", "check-pyright-baseline", "phase2"),
    ):
        code = _run_command(command, env=_repo_env())
        if code != 0:
            return code
    return 0


def run_pr_gate_lint(*, stage: str = "all") -> int:
    stages = {
        "ruff": _run_ruff_stage,
        "compile": _run_compile_stage,
        "ban-patterns": _run_ban_patterns_stage,
        "local-only-paths": _run_local_only_paths_stage,
        "layering": _run_layering_stage,
        "modularity": _run_modularity_stage,
        "modularity-strict-hotspots": _run_modularity_strict_hotspots_stage,
        "swallowed-exceptions": _run_swallowed_exceptions_stage,
        "typecheck": _run_typecheck_stage,
    }
    selected = LINT_STAGE_CHOICES if stage == "all" else (stage,)
    for name in selected:
        code = stages[name]()
        if code != 0:
            return code
    return 0


def _run_unit_stage(*, strict: bool, junit_name: str) -> int:
    _artifacts_dir()
    env = _repo_env()
    warning_args: list[str] = []
    if strict:
        env.update(SAFE_CONTEXT_STRICT="1", CI_LOG_STRICT="1")
        warning_args.extend(["-W", "error::pytest.PytestUnhandledThreadExceptionWarning"])
    # unit 套件 wait-bound（实测 n=8 约 3.3x 提速、零 flaky）；用 -n auto 自适应 runner 核数。
    return _run_command(
        _python_cmd("-m", "pytest", "-q", "-n", "auto", *warning_args, "tests/unit", f"--junitxml=artifacts/{junit_name}"),
        env=env,
    )


def run_pr_gate_unit_fast(*, stage: str = "all") -> int:
    stages = {
        "unit": lambda: _run_unit_stage(strict=False, junit_name="junit-unit-local.xml"),
        "unit-strict": lambda: _run_unit_stage(strict=True, junit_name="junit-unit-local-strict.xml"),
    }
    selected = UNIT_FAST_DEFAULT_STAGE_CHOICES if stage == "all" else (stage,)
    for name in selected:
        code = stages[name]()
        if code != 0:
            return code
    return 0


def run_pr_gate_contract() -> int:
    _artifacts_dir()
    targets = list(iter_pr_gate_contract_targets())
    return _run_command(
        _python_cmd("-m", "pytest", "-q", *targets, "--junitxml=artifacts/junit-contract-guardrails-local.xml"),
        env=_repo_env(),
    )


def _integration_targets_for_pr_gate() -> list[str]:
    from tools.runtime_policy_targets import iter_integration_targets_for_lane

    return list(iter_integration_targets_for_lane("pr_gate_smoke"))


def _run_integration_stage(*, strict: bool, junit_name: str) -> int:
    _artifacts_dir()
    env = _repo_env()
    if strict:
        env.update(SAFE_CONTEXT_STRICT="1", CI_LOG_STRICT="1")
    targets = _integration_targets_for_pr_gate()
    return _run_command(
        _python_cmd("-m", "pytest", "-q", "-n", "auto", *targets, f"--junitxml=artifacts/{junit_name}"),
        env=env,
    )


def run_pr_gate_targeted_integration(*, stage: str = "all") -> int:
    stages = {
        "integration": lambda: _run_integration_stage(strict=False, junit_name="junit-integration-local.xml"),
        "integration-strict": lambda: _run_integration_stage(strict=True, junit_name="junit-integration-local-strict.xml"),
    }
    selected = INTEGRATION_DEFAULT_STAGE_CHOICES if stage == "all" else (stage,)
    for name in selected:
        code = stages[name]()
        if code != 0:
            return code
    return 0


def run_pr_gate() -> int:
    for runner in (
        lambda: run_pr_gate_lint(stage="all"),
        lambda: run_pr_gate_unit_fast(stage="all"),
        run_pr_gate_contract,
        lambda: run_pr_gate_targeted_integration(stage="all"),
    ):
        code = runner()
        if code != 0:
            return code
    return 0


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

    plan_main_full = subparsers.add_parser(
        "plan-main-full",
        help="Build CI / Main Smart Suite outputs from the shared guardrail classifier.",
    )
    plan_main_full.add_argument("--event-name", default="push")
    plan_main_full.add_argument("--base-sha")
    plan_main_full.add_argument("--head-sha")
    plan_main_full.add_argument("--changed-path", action="append", default=[])
    plan_main_full.add_argument("--force-full", action="store_true")
    plan_main_full.add_argument("--format", choices=("text", "json"), default="text")
    plan_main_full.add_argument("--include-reasons", action="store_true")
    plan_main_full.add_argument("--write-github-output")

    pr_gate_lint = subparsers.add_parser("pr-gate-lint", help="Run the local PR lint gate.")
    pr_gate_lint.add_argument("--stage", choices=("all", *LINT_STAGE_CHOICES), default="all")

    pr_gate_unit_fast = subparsers.add_parser("pr-gate-unit-fast", help="Run the local PR unit-fast gate.")
    pr_gate_unit_fast.add_argument("--stage", choices=("all", *UNIT_FAST_STAGE_CHOICES), default="all")

    subparsers.add_parser("pr-gate-contract", help="Run the local PR contract guardrail bundle.")

    pr_gate_integration = subparsers.add_parser(
        "pr-gate-targeted-integration",
        help="Run the local PR targeted integration gate.",
    )
    pr_gate_integration.add_argument("--stage", choices=("all", *INTEGRATION_STAGE_CHOICES), default="all")

    subparsers.add_parser("pr-gate", help="Run the local full PR gate.")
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
    if args.command == "plan-main-full":
        return run_plan_main_full(
            event_name=args.event_name,
            changed_paths=args.changed_path,
            base_sha=args.base_sha,
            head_sha=args.head_sha,
            force_full=args.force_full,
            output_format=args.format,
            include_reasons=args.include_reasons,
            github_output_path=args.write_github_output,
        )
    if args.command == "pr-gate-lint":
        return run_pr_gate_lint(stage=args.stage)
    if args.command == "pr-gate-unit-fast":
        return run_pr_gate_unit_fast(stage=args.stage)
    if args.command == "pr-gate-contract":
        return run_pr_gate_contract()
    if args.command == "pr-gate-targeted-integration":
        return run_pr_gate_targeted_integration(stage=args.stage)
    if args.command == "pr-gate":
        return run_pr_gate()
    raise ValueError(f"Unsupported guardrail target command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

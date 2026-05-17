import os
import re
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter(__name__)


def pytest_configure(config):  # type: ignore[override]
    config.addinivalue_line(
        "markers",
        "no_state_isolation: 跳过 tests.conftest 中依赖 settings.runtime 的全局状态隔离夹具",
    )


# 配置 hypothesis（可选：dev 依赖）
try:
    from hypothesis import HealthCheck
    from hypothesis import settings as hypothesis_settings

    hypothesis_settings.register_profile(
        "default",
        suppress_health_check=[HealthCheck.function_scoped_fixture],
    )
    hypothesis_settings.load_profile("default")
except ModuleNotFoundError:
    # CI/生产镜像可能不包含 hypothesis；此时跳过相关属性测试即可。
    pass


# If hypothesis is not installed, skip collecting property-based tests that import it at module import time.
def pytest_ignore_collect(collection_path: Path, config):  # type: ignore[override]
    """Skip hypothesis-based tests when hypothesis isn't installed.

    Many tests import hypothesis at module scope. When hypothesis is absent (common in
    minimal CI/prod images), pytest would fail during collection. We detect this and
    skip those files proactively.
    """
    try:
        import hypothesis  # noqa: F401

        return False
    except ModuleNotFoundError:
        file_path = str(collection_path).replace("\\", "/")
        if not file_path.endswith(".py"):
            return False
        if "/tests/" not in file_path:
            return False
        # Fast path: known property-test locations/patterns.
        if "/tests/property/" in file_path or file_path.endswith("_properties.py"):
            return True
        # General path: scan the file content for hypothesis imports.
        try:
            content = Path(file_path).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return False
        return ("from hypothesis " in content) or ("import hypothesis" in content)


# Ensure project root is importable when running tests from repo dir.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


_RETIRED_DOC_CONTRACT_TESTS: dict[str, set[str] | None] = {
    "tests/contract/test_0406_followup_governance_contract.py": None,
    "tests/contract/test_docs_compat_ledger_consistency.py": None,
    "tests/contract/test_governance_phase_d_contract.py": None,
    "tests/contract/test_logging_phase_d_contract.py": None,
    "tests/contract/test_parser_phase_b_gate_ledger_contract.py": None,
    "tests/contract/test_r4_runtime_settings_scope_contract.py": None,
    "tests/contract/test_tg_entry_chain_r1_scope_contract.py": None,
    "tests/contract/test_backend_fail_open_risk_register.py": {
        "test_fail_open_risk_register_exists_and_lists_required_categories",
        "test_fail_open_risk_register_covers_backend_hardening_risks",
    },
    "tests/contract/test_engineering_guardrails_rollout_contract.py": {
        "test_engineering_docs_publish_the_current_guardrail_vocabulary",
        "test_engineering_docs_publish_accumulated_truth_source_surface_rule",
        "test_docs_publish_git_and_local_env_fallback_rules",
        "test_ci_strategy_uses_repo_local_pre_commit_examples_and_paths_fallback",
        "test_governance_ledger_publishes_active_gate_fallback_smoke_boundary",
        "test_governance_ledger_publishes_strict_hotspot_repo_local_command",
        "test_exception_handling_publishes_repo_local_env_failure_boundary",
        "test_ci_strategy_publishes_main_full_suite_routing_contract",
        "test_governance_ledger_does_not_publish_legacy_python_or_ci_files_rule",
    },
    "tests/contract/test_engineering_guardrails_rollout_contract_surface_outputs.py": {
        "test_ci_strategy_doc_mentions_single_local_verify_entry",
    },
    "tests/contract/test_exception_policy_rollout_contract.py": {
        "test_exception_handling_doc_declares_three_policy_tiers",
        "test_exception_handling_doc_locks_key_runtime_path_policy_mapping",
        "test_exception_handling_doc_marks_no_new_bare_except_exception_paths",
    },
    "tests/contract/test_governance_guardrails_contract.py": {
        "test_governance_ledger_exists_and_defines_required_rules",
        "test_governance_ledger_declares_strict_hotspot_registry_ownership",
        "test_ci_strategy_points_strict_hotspot_docs_to_shared_registry",
        "test_real_heat_hotspots_are_synced_across_guardrail_surfaces",
        "test_exception_doc_explains_git_baseline_anomaly_fallback",
        "test_ci_strategy_declares_single_active_layering_truth_source",
    },
    "tests/contract/test_guardrail_truth_source_rollout_contract.py": {
        "test_guardrail_docs_point_to_registry_and_precedence_instead_of_copying_config",
    },
    "tests/contract/test_hotspot_guardrails_phase2_contract.py": {
        "test_phase2_hotspots_are_locked_in_shared_registry_and_docs_explain_ownership",
        "test_docs_record_guardrails_20_expansion",
        "test_docs_lock_current_layering_gate_and_broad_exception_contract",
    },
    "tests/contract/test_r4_dashboard_sqlite_scope_contract.py": {
        "test_r4d_governance_ledger_records_r3_handoff_and_baseline_gap",
        "test_r4d_exception_policy_doc_marks_dashboard_sqlite_tiers",
    },
    "tests/contract/test_r4_share_callback_scope_contract.py": {
        "test_r4c_governance_ledger_records_r3_handoff_and_callback_baseline_gap",
        "test_r4c_exception_policy_doc_marks_share_resolver_callback_tiers",
    },
    "tests/contract/test_r4_tg_entry_scope_contract.py": {
        "test_r4b_governance_ledger_records_r1_handoff_and_shared_write_set",
        "test_r4b_ci_strategy_declares_serial_truth_source_gate",
        "test_r4b_exception_policy_doc_marks_target_policy_tiers",
    },
    "tests/contract/test_removed_deprecated_shims.py": {
        "test_active_ledger_does_not_list_removed_shims_as_active",
    },
    "tests/contract/test_runtime_delivery_single_container_contract.py": {
        "test_runtime_baseline_assets_exist",
        "test_runtime_baseline_doc_and_script_use_single_container_artifact_naming",
        "test_day1_baseline_is_scoped_as_functional_baseline_only",
        "test_runtime_truth_sources_use_formal_single_container_probe_and_baseline",
        "test_docker_build_doc_publishes_app_role_probe_matrix",
    },
    "tests/contract/test_solution_a_rollout_tail_contract.py": {
        "test_pr_a2_task4_steps_are_fully_checked",
    },
}


def _docs_contracts_are_retired() -> bool:
    git_dir = ROOT / ".git"
    if git_dir.exists():
        result = subprocess.run(
            ["git", "ls-files", "docs"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return not result.stdout.strip()

    gitignore = ROOT / ".gitignore"
    return "docs/" in gitignore.read_text(encoding="utf-8") if gitignore.exists() else False


def pytest_collection_modifyitems(config, items):  # type: ignore[override]
    if not _docs_contracts_are_retired():
        return

    marker = pytest.mark.skip(reason="docs/ 已下线为未跟踪本地资料，历史 docs 契约不再作为当前 CI 真相源")
    for item in items:
        try:
            relpath = item.path.relative_to(ROOT).as_posix()
        except ValueError:
            continue
        retired_names = _RETIRED_DOC_CONTRACT_TESTS.get(relpath)
        if retired_names is None and relpath in _RETIRED_DOC_CONTRACT_TESTS:
            item.add_marker(marker)
            continue
        test_name = item.name.split("[", 1)[0]
        if retired_names and test_name in retired_names:
            item.add_marker(marker)


# Make config deterministic for tests.
os.environ.setdefault("LOG_LEVEL", "WARNING")

# Reduce noisy RuntimeWarning from psutil / ddtrace in constrained CI containers.
warnings.filterwarnings(
    "ignore",
    message=r".*swap memory stats couldn't be determined.*",
    category=RuntimeWarning,
)


@pytest.fixture(autouse=True)
def _isolate_state(request):
    if request.node.get_closest_marker("no_state_isolation") is not None:
        yield
        return

    # 跳过 hypothesis 属性测试，避免与 function-scoped fixture 冲突
    if "test_db_pool_properties" in request.fspath.basename:
        yield
        return
    if "test_frontend_common_properties" in request.fspath.basename:
        yield
        return

    # 动态获取 tmp_path 和 monkeypatch fixtures
    tmp_path = request.getfixturevalue("tmp_path")
    monkeypatch = request.getfixturevalue("monkeypatch")
    monkeypatch.setenv("RECENT_STORE_PATH", str(tmp_path / "recent_store.json"))
    monkeypatch.setenv("POSTER_CACHE_DIR", str(tmp_path / "poster_cache"))
    monkeypatch.setenv("ENV_PATH", str(tmp_path / ".env"))
    monkeypatch.setenv("ADMIN_SESSION_SECRET_PATH", str(tmp_path / ".admin_session_secret"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin_password.txt"))

    # Ensure settings singleton picks up the patched env.
    try:
        from settings.runtime import reload_settings

        reload_settings()
    except (ImportError, AttributeError, RuntimeError):
        logger.debug("测试环境配置重载失败（已忽略） - 使用默认配置")

    yield


_CI_LOG_WATCH_PREFIXES = (
    "core.exceptions.safe_context",
    "application.usecases.share_resolver",
    "integrations.cloud115",
    "tg_bot.app.router",
)

# 允许的少数日志（避免误伤；确实需要才加，并写清原因/对应 issue）。
# 规则：[(prefix, regex_on_enriched_text)]
_CI_LOG_ALLOW_RULES: list[tuple[str, str]] = [
    # share_resolver：策略提示，非异常
    ("application.usecases.share_resolver", r"需要人工选择"),
    # cloud115：ed2k 规范化汇总（去重后汇总，仍可见）
    ("integrations.cloud115", r"event=cloud115_ed2k_norm_summary"),
]


def _ci_log_strict_enabled() -> bool:
    return os.getenv("CI_LOG_STRICT", "").lower() in {"1", "true", "yes", "on"}


def _ci_log_enriched_message(record) -> str:
    # caplog 的 getMessage() 只包含 message；把常见 extra 字段补进去，便于 allow 匹配。
    message = str(record.getMessage())
    for attr in ("event", "error_id"):
        value = getattr(record, attr, None)
        if value:
            message += f" {attr}={value}"
    return message


def _ci_log_allowed(name: str, message: str) -> bool:
    return any(name.startswith(prefix) and re.search(pattern, message) for prefix, pattern in _CI_LOG_ALLOW_RULES)


def _unexpected_ci_log_records(records):
    bad = []
    for record in records:
        if record.levelname not in {"WARNING", "ERROR", "CRITICAL"}:
            continue
        if not record.name.startswith(_CI_LOG_WATCH_PREFIXES):
            continue
        message = _ci_log_enriched_message(record)
        if not _ci_log_allowed(record.name, message):
            bad.append((record.levelname, record.name, message))
    return bad


@pytest.fixture(autouse=True)
def _ci_log_gate(caplog):
    """CI 日志闸门（只在 CI_LOG_STRICT=1 时启用）。

    目标：把关键模块的 WARNING/ERROR 当作测试失败，避免“测试通过但一堆告警”。

    - 默认关闭（避免本地开发被噪音影响）。
    - CI 严格模式下：把“关键模块的异常/告警”升级为测试失败，防止线上才看到问题。
    """

    if not _ci_log_strict_enabled():
        yield
        return

    caplog.set_level("WARNING")
    yield

    # 监控范围（按前缀匹配）。
    # 说明：
    # - safe_context：任何 WARNING/ERROR 都应当在 CI 阶段暴露（strict 模式下会 re-raise）。
    # - share_resolver：允许“需要人工选择”（这是策略提示），但不允许隐藏异常。
    # - cloud115：允许 ed2k 规范化汇总（可见但不刷屏），不允许异常。
    # - tg_router：不允许异常；如确有预期告警，需显式加入 allow 规则。
    bad = _unexpected_ci_log_records(caplog.records)
    if bad:
        lines = [f"{level} {name}: {message[:220]}" for level, name, message in bad[:10]]
        raise AssertionError("❌ CI 日志闸门触发：出现未预期的 WARNING/ERROR 日志\n" + "\n".join(lines))

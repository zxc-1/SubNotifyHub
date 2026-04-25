from __future__ import annotations

from pathlib import Path

R1_OWNER_WRITE_SET = [
    "tg_bot/app/router.py",
    "tg_bot/app/dispatcher.py",
    "tg_bot/app/dispatch_message.py",
    "tg_bot/app/feature_registry.py",
    "tg_bot/app/url_handler_registry.py",
    "tg_bot/common/parser.py",
    "tg_bot/features/share/service.py",
    "tg_bot/features/share/callback_compat.py",
]

R1_EXCLUDED_FILES = [
    "tg_bot/features/cloud115/__init__.py",
    "tg_bot/features/cloud115/service.py",
    "tg_bot/features/cloud115/offline_file_confirm.py",
    "tg_bot/app/parse_urls.py",
    "tg_bot/common/parser_share.py",
    "tg_bot/features/share/callbacks.py",
]

R1_STOP_CONDITION_MARKERS = [
    "R2 follow-up design",
    "R4 follow-up design",
    "R3 / R4",
    "handlers_share.py",
    "handlers_cloud115.py",
    "command_router.py",
    "dispatcher_cb_routes.py",
    "text_handlers.py",
]


def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def _markdown_section(content: str, heading: str) -> str:
    anchor = content.index(heading)
    tail = content[anchor:]
    next_heading = tail.find("\n### ", len(heading))
    if next_heading == -1:
        next_heading = tail.find("\n## ", len(heading))
    return tail if next_heading == -1 else tail[:next_heading]


def test_r1_scope_contract_locks_owner_write_set_and_exclusions() -> None:
    ledger = _read("docs/GOVERNANCE_LEDGER.md")
    ci_doc = _read("docs/CI_LAYERED_STRATEGY.md")
    registry = _read("tools/guardrail_targets.py")
    ledger_section = _markdown_section(ledger, "### plan-tg-entry-chain-r1-root-cure")
    ci_section = _markdown_section(ci_doc, "## R1 入口链 Root Cure 执行闸门")

    for path in R1_OWNER_WRITE_SET:
        assert path in ledger_section, f"ledger 缺少 R1 owner write set: {path}"
        assert path in ci_section, f"CI 文档缺少 R1 owner write set: {path}"
        assert path in registry, f"guardrail truth source 缺少 R1 owner write set: {path}"

    for path in R1_EXCLUDED_FILES:
        assert path in ledger_section, f"ledger 缺少 R1 exclusion: {path}"
        assert path in ci_section, f"CI 文档缺少 R1 exclusion: {path}"


def test_r1_scope_contract_records_stop_conditions_and_shared_truth_sources() -> None:
    ledger = _read("docs/GOVERNANCE_LEDGER.md")
    ci_doc = _read("docs/CI_LAYERED_STRATEGY.md")
    ledger_section = _markdown_section(ledger, "### plan-tg-entry-chain-r1-root-cure")
    ci_section = _markdown_section(ci_doc, "## R1 入口链 Root Cure 执行闸门")

    required_shared_truth_sources = [
        "docs/GOVERNANCE_LEDGER.md",
        "docs/CI_LAYERED_STRATEGY.md",
        "tools/guardrail_targets.py",
        "tests/contract/test_tg_entry_chain_r1_scope_contract.py",
        "tests/unit/tools/test_guardrail_targets.py",
    ]

    for marker in R1_STOP_CONDITION_MARKERS:
        assert marker in ledger_section, f"ledger 缺少 R1 stop condition marker: {marker}"
        assert marker in ci_section, f"CI 文档缺少 R1 stop condition marker: {marker}"

    for path in required_shared_truth_sources:
        assert path in ledger_section, f"ledger 缺少 R1 truth source: {path}"
        assert path in ci_section, f"CI 文档缺少 R1 truth source: {path}"


def test_historical_phase_c_entries_are_explicitly_inactive_for_current_r1_scope() -> None:
    ledger = _read("docs/GOVERNANCE_LEDGER.md")
    ci_doc = _read("docs/CI_LAYERED_STRATEGY.md")

    tg_phase_c_section = _markdown_section(ledger, "### plan-tg-entry-chain-phase-c")
    cloud115_phase_c_section = _markdown_section(ledger, "### plan-cloud115-offline-entry-phase-c")
    ci_section = _markdown_section(ci_doc, "## R1 入口链 Root Cure 执行闸门")

    assert "历史记录" in tg_phase_c_section
    assert "不再作为当前 active write authorization" in tg_phase_c_section
    assert "tg_bot/features/share/callbacks.py 改由 Wave R4 主责" in tg_phase_c_section

    assert "历史记录" in cloud115_phase_c_section
    assert "Cloud115 cross-feature 子簇改由 Wave R2 follow-up 承接" in cloud115_phase_c_section

    assert "plan-tg-entry-chain-phase-c" in ci_section
    assert "plan-cloud115-offline-entry-phase-c" in ci_section
    assert "不再作为当前 active write authorization" in ci_section


def test_r1_completion_gate_mentions_registry_root_parser_and_share_compat() -> None:
    ledger = _read("docs/GOVERNANCE_LEDGER.md")
    ci_doc = _read("docs/CI_LAYERED_STRATEGY.md")
    ledger_section = _markdown_section(ledger, "### plan-tg-entry-chain-r1-root-cure")
    ci_section = _markdown_section(ci_doc, "## R1 入口链 Root Cure 执行闸门")

    assert "feature_registry/url_handler_registry policy contract" in ledger_section
    assert "router/dispatcher/dispatch_message/parser/share compat" in ledger_section
    assert "feature_registry/url_handler_registry policy contract" in ci_section
    assert "router/dispatcher/dispatch_message/parser/share compat" in ci_section

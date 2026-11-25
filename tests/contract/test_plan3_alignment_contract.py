from __future__ import annotations

import dataclasses
import importlib
from pathlib import Path

EXACT_NAME_MODULES = [
    "douban_hotlist.poll_prepare",
    "douban_hotlist.poll_fetch",
    "douban_hotlist.poll_auto_create",
    "douban_hotlist.rules_eval",
    "douban_hotlist.parser_extract",
    "application.usecases.share_resolver.hints_pack_flow",
    "application.usecases.share_resolver.snapshot_scan_flow",
    "application.usecases.share_resolver.tmdb_candidate_flow",
    "application.usecases.share_resolver.decision_rules",
    "application.usecases.share_resolver.persist_finalize_flow",
    "integrations.share115.share115_select_flow",
    "notifier.mediahelp.flow_types",
    "notifier.telegram.flow_types",
    "services.tgbot.flow_types",
    "tg_bot.features.cloud115.offline_dedup_flow",
    "tg_bot.features.cloud115.callback_flows",
]

EXACT_NAME_TYPES = [
    ("application.usecases.share_resolver.flow_types", "HintPackState"),
    ("application.usecases.share_resolver.flow_types", "ShareEvidenceState"),
    ("application.usecases.share_resolver.flow_types", "CandidateBuildContext"),
    ("application.usecases.share_resolver.flow_types", "CandidateDecisionState"),
    ("integrations.share115.share115_select_flow", "Share115VideoSelectionState"),
    ("notifier.mediahelp.flow_types", "MediaHelpBuildState"),
    ("notifier.telegram.flow_types", "TelegramSendContext"),
    ("notifier.telegram.flow_types", "TelegramImageFetchState"),
    ("notifier.worker_types", "NotifierWorkerState"),
    ("services.tgbot.flow_types", "TgBotSettingsSaveState"),
    ("crawler.service_runtime", "DeliveryLoopContext"),
]

COMPAT_EXPORTS = [
    ("douban_hotlist.poller_flow", "fetch_and_parse_page"),
    ("douban_hotlist.poller", "process_one_list"),
    ("douban_hotlist.backfill", "include_current_once_after_subscribe"),
    ("douban_hotlist.backfill", "backfill_next_page"),
    ("douban_hotlist.resolver", "resolve_tmdb_by_title"),
    ("douban_hotlist.resolver", "resolve_and_subscribe"),
    ("application.usecases.share_resolver.hints.hints_core", "build_hint_pack"),
    ("application.usecases.share_resolver.snapshot", "fetch_share_evidence"),
    ("application.usecases.share_resolver.tmdb_lookup", "build_candidate_sets"),
    ("application.usecases.share_resolver.decide", "decide_best_candidate"),
    ("application.usecases.share_resolver.persist", "finalize"),
    ("integrations.share115.share115_resolve", "resolve_best_video_for_share"),
    ("notifier.mediahelp.format", "build_mediahelp_notification"),
    ("services.tgbot.usecases", "save_settings"),
    ("services.tgbot.usecases", "config_json"),
    ("crawler.service_loops", "run_worker_loop"),
    ("crawler.service_loops", "run_deliver_115_loop"),
    ("crawler.service_loops", "run_cd2_poll_loop"),
    ("crawler.service_loops", "run_115_poll_loop"),
    ("tg_bot.features.cloud115.offline_submit_dedup", "apply_dedup"),
    ("tg_bot.features.cloud115.callbacks", "_process_115dup_callback"),
    ("tg_bot.features.cloud115.callbacks", "_process_115offdir_callback"),
    ("tg_bot.features.cloud115.callbacks", "_process_115qr_callback"),
    ("tg_bot.features.cloud115.callbacks", "_process_115qrsel_callback"),
    ("tg_bot.features.cloud115.offline_submit", "handle_cloud115_offline"),
]


REQUIRED_TYPE_FIELDS = {
    ("application.usecases.share_resolver.flow_types", "HintPackState"): [
        "hints_main",
        "hints_msg",
        "hints_extra",
        "hints2",
        "q_title",
        "q_year",
        "tvish",
        "season_hint_eff",
        "force_mt",
        "clean_title",
        "clean_year",
        "clean_conf",
        "clean_media_hint",
        "standard_rate",
        "episode_set",
        "episode_best_files",
        "episode_dup_count",
        "count_mismatch",
        "share_title",
        "filename",
        "hint_name",
        "dir_path",
        "video_samples",
        "video_count",
        "vc_reliable",
        "evidence_level",
        "evidence_level_desc",
        "selected_hints",
        "has_main_hint",
    ],
    ("application.usecases.share_resolver.flow_types", "ShareEvidenceState"): [
        "best",
        "share_title",
        "filename",
        "hint_name",
        "dir_path",
        "video_samples",
        "video_file_names",
        "video_files",
        "video_count",
        "vc_reliable",
        "file_sig",
        "fallback",
        "reason",
        "reason_code",
        "error",
    ],
    ("application.usecases.share_resolver.flow_types", "CandidateBuildContext"): [
        "q_title",
        "q_year",
        "used_title",
        "used_year",
        "used_mt",
        "used_season",
        "force_mt",
        "selected_hints",
        "has_main_hint",
        "cached_strong",
        "cached_weak",
        "evidence_level",
        "evidence_level_desc",
        "count_mismatch",
    ],
    ("application.usecases.share_resolver.flow_types", "CandidateDecisionState"): [
        "ok_pick",
        "picked",
        "auto_strength",
        "decision",
        "decision_code",
        "cands_all",
        "auto_score",
        "auto_cov",
        "auto_gap",
        "gated",
        "evidence_level",
        "evidence_level_desc",
        "strong_eq",
        "weak_single_auto_sub",
    ],
    ("integrations.share115.share115_select_flow", "Share115VideoSelectionState"): [
        "share_title",
        "root_sig",
        "root_files",
        "root_paging",
        "dirs",
        "best_found",
        "fallback",
        "filename",
        "hint_name",
        "dir_path",
        "video_count",
        "video_count_scope",
        "reason",
        "reason_code",
        "error",
    ],
    ("notifier.mediahelp.flow_types", "MediaHelpBuildState"): [
        "payload",
        "media_kind",
        "metadata",
        "template_name",
        "title",
        "subtitle",
        "text",
        "fanart_path",
        "fanart_url",
        "poster_path",
        "poster_url",
        "cover_url",
        "content",
    ],
    ("notifier.telegram.flow_types", "TelegramSendContext"): [
        "content",
        "formatted_text",
        "chunks",
        "image_candidates",
        "caption_entities",
        "send_mode",
        "fallback_reason",
        "metrics_tags",
    ],
    ("notifier.telegram.flow_types", "TelegramImageFetchState"): [
        "url",
        "url_norm",
        "kind",
        "status_code",
        "content_type",
        "photo",
        "skip_reason",
    ],
    ("notifier.worker_types", "NotifierWorkerState"): [
        "envelope",
        "trace_id",
        "kind",
        "created_at",
        "dedup_key",
        "event",
        "media_sig",
        "attempt",
        "retry_after_s",
        "category",
    ],
    ("services.tgbot.flow_types", "TgBotSettingsSaveState"): [
        "wants_json",
        "old_env",
        "new_env",
        "changed_keys",
        "reload_failed",
        "title",
        "body",
    ],
    ("crawler.service_runtime", "DeliveryLoopContext"): [
        "loop_name",
        "pool",
        "ctx",
        "logger",
        "stop_event",
        "poll_interval_ms",
        "worker_id",
        "runtime",
    ],
}

SOURCE_ROOT = Path(__file__).resolve().parents[2]

OWNERSHIP_RULES = {
    "application/usecases/share_resolver/hints_pack_flow.py": {
        "must_not_contain": ["_build_hint_pack_impl"],
    },
    "application/usecases/share_resolver/snapshot_scan_flow.py": {
        "must_not_contain": ["_fetch_share_evidence_impl"],
    },
    "application/usecases/share_resolver/decision_rules.py": {
        "must_not_contain": ["_decide_best_candidate_impl", "from .decide import _run_initial_decision_rules"],
        "must_contain": ["def _run_initial_decision_rules"],
    },
    "application/usecases/share_resolver/persist_finalize_flow.py": {
        "must_not_contain": ["_finalize_impl"],
    },
    "integrations/share115/share115_select_flow.py": {
        "must_not_contain": ["_resolve_best_video_for_share_impl"],
    },
    "tg_bot/features/cloud115/offline_dedup_flow.py": {
        "must_not_contain": ["_apply_dedup_impl"],
    },
    "douban_hotlist/poll_auto_create.py": {
        "must_contain": ["pending_store.put_pending(", "await consume_pending(", "resolver=resolve_and_subscribe"],
        "must_not_contain": ["upsert_auto_state"],
    },
    "douban_hotlist/pending_flow.py": {
        "must_contain": ["pending_store.authorize_pending(", "pending_store.finish_pending("],
    },
    "douban_hotlist/pending_store.py": {
        "must_contain": ["def authorize_pending(", "def finish_pending(", "INSERT INTO douban_hotlist_auto_state_v2"],
    },
    "douban_hotlist/poller_flow.py": {
        "must_not_contain": ["def _execute_one_auto_subscription", "def _log_auto_results"],
    },
}


def test_plan3_exact_name_modules_exist() -> None:
    for module_name in EXACT_NAME_MODULES:
        assert importlib.import_module(module_name) is not None, module_name


def test_plan3_exact_name_types_exist() -> None:
    for module_name, attr_name in EXACT_NAME_TYPES:
        module = importlib.import_module(module_name)
        assert getattr(module, attr_name, None) is not None, f"{module_name}.{attr_name}"


def test_plan3_exact_name_type_fields_match_contract() -> None:
    for key, required_fields in REQUIRED_TYPE_FIELDS.items():
        module_name, attr_name = key
        module = importlib.import_module(module_name)
        obj = getattr(module, attr_name)
        actual_fields = [field.name for field in dataclasses.fields(obj)]
        for field_name in required_fields:
            assert field_name in actual_fields, f"{module_name}.{attr_name} missing field {field_name}"


def test_plan3_exact_name_modules_own_live_logic() -> None:
    for relative_path, rules in OWNERSHIP_RULES.items():
        source = (SOURCE_ROOT / relative_path).read_text(encoding="utf-8")
        for needle in rules.get("must_contain", []):
            assert needle in source, f"{relative_path} missing ownership marker: {needle}"
        for needle in rules.get("must_not_contain", []):
            assert needle not in source, f"{relative_path} still delegates via thin wrapper: {needle}"


def test_plan3_compat_exports_still_exist() -> None:
    for module_name, attr_name in COMPAT_EXPORTS:
        module = importlib.import_module(module_name)
        assert getattr(module, attr_name, None) is not None, f"{module_name}.{attr_name}"


def test_plan3_alignment_contract_is_enforced_in_pr_ci() -> None:
    ci_workflow = (SOURCE_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    guardrail_manifest = importlib.import_module("tools.guardrail_manifest")

    assert "python -m tools.guardrail_targets pr-gate-contract" in ci_workflow
    assert "tests/contract/test_plan3_alignment_contract.py" in guardrail_manifest.iter_pr_gate_contract_targets()

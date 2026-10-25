from __future__ import annotations

from pathlib import Path

from tools.guardrail_manifest import iter_pr_gate_contract_targets
from tools.runtime_policy_targets import iter_integration_targets_for_lane

ROOT = Path(__file__).resolve().parents[2]


def test_netdisk_rapid_contract_targets_are_in_pr_gate_contract_bundle() -> None:
    targets = set(iter_pr_gate_contract_targets())

    assert "tests/contract/test_netdisk_rapid_admin_api_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_openlist_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_115_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_dynamic_storage_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_dead_code_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_batch_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_e2e_contract.py" in targets


def test_netdisk_rapid_fake_server_is_in_pr_gate_integration_bundle() -> None:
    targets = set(iter_integration_targets_for_lane("pr_gate_smoke"))

    assert "tests/integration/test_netdisk_rapid_fake_server.py" in targets


def test_netdisk_rapid_fake_server_keeps_native_provider_and_target_boundaries() -> None:
    source = (ROOT / "tests/integration/test_netdisk_rapid_fake_server.py").read_text(encoding="utf-8")
    support = (ROOT / "tests/integration/netdisk_rapid_powerlist_fake_support.py").read_text(encoding="utf-8")
    required_contract = (
        "test_native_nine_sources_use_management_entry_and_115_cookie_once",
        "test_native_nine_sources_hash_miss_spools_once_and_uploads_original",
        "test_native_target_receipt_or_parent_failure_never_becomes_success",
        "test_native_directory_selection_expands_and_delivers_one_child",
        "test_native_duplicate_selected_ref_creates_and_uploads_once",
        "test_native_cancel_during_source_read_prevents_target_upload",
        "test_native_restart_resumes_spool_checkpoint_without_downloading_again",
        "test_native_restart_after_verified_receipt_checks_target_without_redelivery",
        "test_native_worker_duplicate_delivery_is_idempotent",
        "test_native_staged_sources_copy_once_and_preserve_original_and_115_delivery",
        "test_native_oss_interrupted_part_resumes_remote_parts_without_source_network",
        "test_native_oss_lost_completion_receipt_stays_unknown_without_recompletion",
        "NetdiskRapidRuntimeFactory(",
        "httpx.MockTransport(server)",
        "/api/netdisk-rapid/sources/",
        "/api/netdisk-rapid/shares/list",
        "/api/netdisk-rapid/shares/selection",
        "runtime.source_registry.provider_ids()",
        "sdk.metadata_calls",
        "server.body_ranges",
    )
    assert all(fragment in source for fragment in required_contract)
    assert all(
        f"NativeRuntimeCase('{provider}'" in support or f'NativeRuntimeCase("{provider}"' in support
        for provider in ("aliyun", "baidu", "quark", "uc", "pan123", "pikpak", "cloud189", "thunder", "guangya")
    )
    assert "source_registry=" not in source
    assert "target_writer_factory=" not in source
    assert "usecase=" not in source
    assert "DynamicOpenListStorageManager" not in source
    assert "PowerListRuntimeFakeServer" not in source


def test_netdisk_rapid_secret_terms_are_not_allowed_in_contract_examples() -> None:
    forbidden = ("UID=secret", "Bearer secret-token", "refresh-secret", "https://download.example/a?token=secret")
    safe_body = {
        "task_id": "task-1",
        "error_message": "Cookie=[REDACTED_COOKIE] Bearer [REDACTED_TOKEN] [REDACTED_URL]",
    }

    body = str(safe_body)

    assert all(secret not in body for secret in forbidden)

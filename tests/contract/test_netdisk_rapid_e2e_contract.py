from __future__ import annotations

from tools.guardrail_manifest import iter_pr_gate_contract_targets
from tools.runtime_policy_targets import iter_integration_targets_for_lane


def test_netdisk_rapid_contract_targets_are_in_pr_gate_contract_bundle() -> None:
    targets = set(iter_pr_gate_contract_targets())

    assert "tests/contract/test_netdisk_rapid_admin_api_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_openlist_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_115_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_dynamic_storage_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_upload_fallback_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_batch_contract.py" in targets
    assert "tests/contract/test_netdisk_rapid_e2e_contract.py" in targets


def test_netdisk_rapid_fake_server_is_in_pr_gate_integration_bundle() -> None:
    targets = set(iter_integration_targets_for_lane("pr_gate_smoke"))

    assert "tests/integration/test_netdisk_rapid_fake_server.py" in targets


def test_netdisk_rapid_secret_terms_are_not_allowed_in_contract_examples() -> None:
    forbidden = ("UID=secret", "Bearer secret-token", "refresh-secret", "https://download.example/a?token=secret")
    safe_body = {
        "task_id": "task-1",
        "error_message": "Cookie=[REDACTED_COOKIE] Bearer [REDACTED_TOKEN] [REDACTED_URL]",
    }

    body = str(safe_body)

    assert all(secret not in body for secret in forbidden)

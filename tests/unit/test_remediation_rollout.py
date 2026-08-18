from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest


def test_unknown_modes_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.remediation.rollout import RemediationRollout

    monkeypatch.setenv("DEDUP_INDEX_MODE", "garbage")
    monkeypatch.setenv("DEDUP_CLEAN_MODE", "garbage")
    monkeypatch.setenv("CRAWLER_DELIVERY_MODE", "garbage")
    flags = RemediationRollout.from_env()
    assert flags.dedup_index_mode == "shadow"
    assert flags.dedup_clean_mode == "disabled"
    assert flags.crawler_delivery_mode == "disabled"


def test_canary_is_deterministic_and_never_allows_shared_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.remediation.rollout import RemediationRollout

    monkeypatch.setenv("DEDUP_CLEAN_MODE", "canary")
    monkeypatch.setenv("DEDUP_CLEAN_CANARY_PERCENT", "100")
    flags = RemediationRollout.from_env()
    assert flags.clean_canary_allows(plan_id="p1", ownership="owned") is True
    assert flags.clean_canary_allows(plan_id="p1", ownership="shared_reference") is False
    assert flags.clean_canary_allows(plan_id="p1", ownership="unresolved") is False


def test_override_file_forces_next_read_fail_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from services.remediation.rollout import get_rollout

    override = tmp_path / "remediation-override.json"
    override.write_text(
        json.dumps(
            {
                "dedup_index_mode": "legacy",
                "dedup_clean_mode": "disabled",
                "crawler_delivery_mode": "disabled",
                "crawler_explicit_enabled": False,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("REMEDIATION_OVERRIDE_FILE", str(override))
    monkeypatch.setenv("DEDUP_INDEX_MODE", "indexed")
    monkeypatch.setenv("DEDUP_CLEAN_MODE", "enabled")
    monkeypatch.setenv("CRAWLER_DELIVERY_MODE", "v2")
    monkeypatch.setenv("CRAWLER_EXPLICIT_CANDIDATE_ENABLED", "true")
    first = get_rollout()
    assert first.dedup_index_mode == "legacy"
    assert first.dedup_clean_mode == "disabled"
    assert first.crawler_delivery_mode == "disabled"
    assert first.crawler_explicit_enabled is False

    override.write_text(json.dumps({"dedup_index_mode": "shadow"}), encoding="utf-8")
    second = get_rollout()
    assert second.dedup_index_mode == "shadow"
    assert second.dedup_clean_mode == "disabled"
    assert second.crawler_delivery_mode == "disabled"


def test_audit_event_redacts_secrets_and_query_urls(caplog: pytest.LogCaptureFixture) -> None:
    from services.remediation.audit import audit_event
    from services.remediation.rollout import RemediationRollout

    caplog.set_level(logging.INFO, logger="subnotifyhub.remediation")
    audit_event(
        "delivery.enqueued",
        release_id="r1",
        flags=RemediationRollout.from_env(),
        requested_article_id="1",
        selected_article_id="2",
        provider="115",
        magnet="magnet:?xt=urn:btih:secret",
        cookie="session-secret",
        playback_url="https://media.example/play?fileId=42",
        task_id="task-1",
    )
    record = next(record for record in caplog.records if record.name == "subnotifyhub.remediation")
    payload = json.loads(record.getMessage())
    assert payload["requested_article_id"] == "1"
    assert payload["selected_article_id"] == "2"
    assert payload["provider"] == "115"
    assert payload["task_id"] == "task-1"
    encoded = json.dumps(payload, ensure_ascii=False)
    assert "magnet:" not in encoded
    assert "session-secret" not in encoded
    assert "fileId=42" not in encoded

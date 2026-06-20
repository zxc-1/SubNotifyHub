from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from api import debug as debug_api


@pytest.mark.asyncio
async def test_deadletter_rejects_absolute_file_outside_deadletter_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    deadletter_dir = tmp_path / "deadletter"
    deadletter_dir.mkdir()
    outside = tmp_path / "outside.jsonl"
    outside.write_text('{"reason":"leaked","item_name":"outside"}\n', encoding="utf-8")

    monkeypatch.setattr(
        debug_api,
        "get_settings",
        lambda: SimpleNamespace(DEBUG_ENABLE_DEBUG_API=True, NOTIFIER_DEADLETTER_DIR=str(deadletter_dir)),
    )

    response = await debug_api.debug_deadletter(file=str(outside), tail=10, limit_files=10)
    payload = json.loads(response.body)["data"]

    assert payload["tail_file"] is None
    assert payload["tail_items"] == []


@pytest.mark.asyncio
async def test_deadletter_allows_file_name_inside_deadletter_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    deadletter_dir = tmp_path / "deadletter"
    deadletter_dir.mkdir()
    inside = deadletter_dir / "notify_deadletter_1.jsonl"
    inside.write_text('{"reason":"kept","item_name":"inside"}\n', encoding="utf-8")

    monkeypatch.setattr(
        debug_api,
        "get_settings",
        lambda: SimpleNamespace(DEBUG_ENABLE_DEBUG_API=True, NOTIFIER_DEADLETTER_DIR=str(deadletter_dir)),
    )

    response = await debug_api.debug_deadletter(file=inside.name, tail=10, limit_files=10)
    payload = json.loads(response.body)["data"]

    assert payload["tail_file"] == inside.name
    assert payload["tail_items"] == [
        {
            "ts": None,
            "reason": "kept",
            "trace_id": None,
            "event": None,
            "media_sig": None,
            "dedup_key": None,
            "attempts": None,
            "item_id": None,
            "item_type": None,
            "item_name": "inside",
            "item_path": None,
            "error_type": None,
            "error_category": None,
            "error": None,
        }
    ]

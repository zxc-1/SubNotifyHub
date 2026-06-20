from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from api import debug as debug_api


@pytest.mark.asyncio
async def test_debug_deadletter_rejects_parent_path_escape(monkeypatch, tmp_path) -> None:
    deadletter_dir = tmp_path / "deadletter"
    deadletter_dir.mkdir()
    outside = tmp_path / "outside.jsonl"
    outside.write_text('{"reason":"escaped","error":"secret"}\n', encoding="utf-8")

    monkeypatch.setattr(
        debug_api,
        "get_settings",
        lambda: SimpleNamespace(DEBUG_ENABLE_DEBUG_API=True, NOTIFIER_DEADLETTER_DIR=str(deadletter_dir)),
    )

    response = await debug_api.debug_deadletter(file="../outside.jsonl")

    assert response.status_code == 400
    body = json.loads(response.body.decode("utf-8"))
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "deadletter" in body["error"]["message"]
    assert "escaped" not in response.body.decode("utf-8")

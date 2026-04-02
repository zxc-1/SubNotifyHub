from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.responses import JSONResponse

from api import webhook as webhook_module


def test_cd2_webhook_helper_functions_exist() -> None:
    helper_names = [
        "parse_webhook_request",
        "load_target_task",
        "apply_task_transition",
        "emit_side_effects",
        "build_webhook_response",
    ]
    for helper_name in helper_names:
        assert callable(getattr(webhook_module, helper_name, None)), helper_name


@pytest.mark.asyncio
async def test_cd2_task_webhook_uses_split_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    request = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        headers={},
        query_params={},
        url=SimpleNamespace(path="/cd2/task"),
    )
    context = object()
    calls: list[str] = []

    async def _parse_webhook_request(arg):
        calls.append("parse")
        assert arg is request
        return context

    async def _load_target_task(arg):
        calls.append("load")
        assert arg is context
        return None

    async def _apply_task_transition(arg):
        calls.append("apply")
        assert arg is context

    async def _emit_side_effects(arg):
        calls.append("emit")
        assert arg is context

    def _build_webhook_response(arg) -> JSONResponse:
        calls.append("build")
        assert arg is context
        return JSONResponse({"ok": True}, status_code=200)

    monkeypatch.setattr(webhook_module, "parse_webhook_request", _parse_webhook_request)
    monkeypatch.setattr(webhook_module, "load_target_task", _load_target_task)
    monkeypatch.setattr(webhook_module, "apply_task_transition", _apply_task_transition)
    monkeypatch.setattr(webhook_module, "emit_side_effects", _emit_side_effects)
    monkeypatch.setattr(webhook_module, "build_webhook_response", _build_webhook_response)

    response = await webhook_module.cd2_task_webhook(request)

    assert response.status_code == 200
    assert calls == ["parse", "load", "apply", "emit", "build"]

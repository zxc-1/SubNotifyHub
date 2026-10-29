from __future__ import annotations

import json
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


def _decode_json_response(response: JSONResponse) -> dict:
    return json.loads(response.body.decode("utf-8"))


@pytest.mark.asyncio
async def test_cd2_parse_webhook_request_fails_closed_when_config_load_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import config as crawler_config

    def _fail_load():
        raise RuntimeError("config import broken")

    monkeypatch.setattr(crawler_config, "load_crawler_config", _fail_load)

    class _Request:
        headers = {}
        query_params = {}
        app = SimpleNamespace(state=SimpleNamespace(crawler_db_pool=object()))

        async def json(self):
            return {"task_id": "remote-1", "status": "success"}

    response = await webhook_module.parse_webhook_request(_Request())

    assert isinstance(response, JSONResponse)
    assert response.status_code == 503
    body = _decode_json_response(response)
    assert body["success"] is False
    assert body["error"]["code"] == "CONTEXT_NOT_READY"
    assert body["error"]["message"] == "crawler_config_not_ready"


@pytest.mark.asyncio
async def test_cd2_parse_webhook_request_preserves_error_envelope_for_forbidden(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import config as crawler_config

    monkeypatch.setattr(crawler_config, "load_crawler_config", lambda: SimpleNamespace(deliver_cd2_webhook_secret="secret-1"))
    request = SimpleNamespace(
        headers={"X-CD2-Token": "wrong"},
        query_params={},
        app=SimpleNamespace(state=SimpleNamespace(crawler_db_pool=object())),
    )

    response = await webhook_module.parse_webhook_request(request)

    assert isinstance(response, JSONResponse)
    assert response.status_code == 403
    body = _decode_json_response(response)
    assert body["success"] is False
    assert body["error"]["code"] == "FORBIDDEN"
    assert body["error"]["message"] == "forbidden"


@pytest.mark.asyncio
async def test_cd2_parse_webhook_request_rejects_all_callbacks_without_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import config as crawler_config

    monkeypatch.setattr(crawler_config, "load_crawler_config", lambda: SimpleNamespace(deliver_cd2_webhook_secret=""))

    class _Request:
        headers = {"X-CD2-Token": "anything"}
        query_params = {}
        app = SimpleNamespace(state=SimpleNamespace(crawler_db_pool=object()))

        async def json(self):
            raise AssertionError("request body should not be parsed when no secret is configured")

    response = await webhook_module.parse_webhook_request(_Request())

    assert isinstance(response, JSONResponse)
    assert response.status_code == 403
    body = _decode_json_response(response)
    assert body["error"]["code"] == "FORBIDDEN"
    assert body["error"]["message"] == "webhook_secret_not_configured"


@pytest.mark.asyncio
async def test_cd2_parse_webhook_request_rejects_non_object_json(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import config as crawler_config

    monkeypatch.setattr(crawler_config, "load_crawler_config", lambda: SimpleNamespace(deliver_cd2_webhook_secret="secret-1"))

    class _Request:
        headers = {"X-CD2-Token": "secret-1"}
        query_params = {}
        app = SimpleNamespace(state=SimpleNamespace(crawler_db_pool=object()))

        async def json(self):
            return []

    response = await webhook_module.parse_webhook_request(_Request())

    assert isinstance(response, JSONResponse)
    assert response.status_code == 400
    body = _decode_json_response(response)
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["message"] == "json_object_required"


@pytest.mark.asyncio
async def test_parse_cd2_webhook_rejects_when_config_cannot_load(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.config as crawler_config

    async def _json_payload() -> dict[str, str]:
        raise AssertionError("request body should not be parsed when auth config is unavailable")

    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(crawler_db_pool=object())),
        client=SimpleNamespace(host="127.0.0.1"),
        headers={},
        query_params={},
        url=SimpleNamespace(path="/cd2/task"),
        json=_json_payload,
    )

    def _raise_config_error():
        raise RuntimeError("config unavailable")

    monkeypatch.setattr(crawler_config, "load_crawler_config", _raise_config_error)

    response = await webhook_module.parse_webhook_request(request)

    assert isinstance(response, JSONResponse)
    assert response.status_code == 503


@pytest.mark.asyncio
async def test_cd2_parse_webhook_request_preserves_zero_progress_value(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import config as crawler_config

    monkeypatch.setattr(crawler_config, "load_crawler_config", lambda: SimpleNamespace(deliver_cd2_webhook_secret="secret-1"))

    class _Request:
        headers = {"X-CD2-Token": "secret-1"}
        query_params = {}
        app = SimpleNamespace(state=SimpleNamespace(crawler_db_pool=object()))

        async def json(self):
            return {"task_id": "remote-1", "status": "running", "progress": 0, "percent": 55}

    context = await webhook_module.parse_webhook_request(_Request())

    assert not isinstance(context, JSONResponse)
    assert context.progress == 0

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api import webhook as webhook_api
from core.exceptions.base import ValidationError as AppValidationError


@pytest.mark.asyncio
async def test_emby_webhook_rejects_non_object_json_without_ingest(monkeypatch: pytest.MonkeyPatch) -> None:
    ingested: list[object] = []

    async def _ingest_emby_webhook(payload, **_kwargs):  # type: ignore[no-untyped-def]
        ingested.append(payload)
        return SimpleNamespace(status="ACCEPTED", item_id="item-1", item_name="Demo")

    class _Request:
        url = SimpleNamespace(path="/emby/webhook")
        app = SimpleNamespace(state=SimpleNamespace(notifier_worker=object(), deduper=None))

        async def json(self):
            return ["not", "object"]

    monkeypatch.setattr(webhook_api, "get_remote_ip", lambda _request: "127.0.0.1")
    monkeypatch.setattr(webhook_api, "verify_emby_webhook", lambda _request: None)
    monkeypatch.setattr(webhook_api, "get_ctx", lambda _request: SimpleNamespace(notifier_worker=object(), deduper=None))
    monkeypatch.setattr(webhook_api, "ingest_emby_webhook", _ingest_emby_webhook)

    with pytest.raises(AppValidationError) as exc:
        await webhook_api.emby_webhook(_Request())

    assert exc.value.status_code == 400
    assert exc.value.error_code == webhook_api.ErrorCodes.VALIDATION_ERROR
    assert ingested == []

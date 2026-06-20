from __future__ import annotations

from types import SimpleNamespace

import pytest

from services.tgbot.usecases import build_tgbot_info_response

pytestmark = pytest.mark.asyncio


class _Response:
    status_code = 200

    def __init__(self, payload: object) -> None:
        self._payload = payload

    def json(self) -> dict[str, object]:
        if isinstance(self._payload, BaseException):
            raise self._payload
        return self._payload  # type: ignore[return-value]


class _Http:
    def __init__(self, payload: object) -> None:
        self._payload = payload

    async def get(self, *_args: object, **_kwargs: object) -> _Response:
        return _Response(self._payload)


async def test_tgbot_info_reports_invalid_getme_result_shape() -> None:
    snapshot = {
        "settings": SimpleNamespace(TG_BOT_TOKEN="telegram-token", TG_BOT_MODE="polling"),
        "queue_size": 0,
    }

    result = await build_tgbot_info_response(
        snapshot,
        http_client=_Http({"ok": True, "result": ["not", "object"]}),
    )

    assert result == {"ok": False, "detail": "Telegram getMe response invalid"}


async def test_tgbot_info_reports_invalid_getme_empty_result() -> None:
    snapshot = {
        "settings": SimpleNamespace(TG_BOT_TOKEN="telegram-token", TG_BOT_MODE="polling"),
        "queue_size": 0,
    }

    result = await build_tgbot_info_response(
        snapshot,
        http_client=_Http({"ok": True, "result": {}}),
    )

    assert result == {"ok": False, "detail": "Telegram getMe response invalid"}


async def test_tgbot_info_defaults_malformed_queue_size_to_zero() -> None:
    snapshot = {
        "settings": SimpleNamespace(TG_BOT_TOKEN="telegram-token", TG_BOT_MODE="polling"),
        "queue_size": "not-a-number",
    }

    result = await build_tgbot_info_response(
        snapshot,
        http_client=_Http({"ok": True, "result": {"first_name": "Sub", "username": "sub_bot"}}),
    )

    assert result == {
        "ok": True,
        "bot": {
            "first_name": "Sub",
            "username": "sub_bot",
            "photo_url": None,
            "mode": "polling",
            "queue_size": 0,
        },
    }


async def test_tgbot_info_reports_invalid_getme_malformed_json_response() -> None:
    snapshot = {
        "settings": SimpleNamespace(TG_BOT_TOKEN="telegram-token", TG_BOT_MODE="polling"),
        "queue_size": 0,
    }

    result = await build_tgbot_info_response(
        snapshot,
        http_client=_Http(ValueError("not json")),
    )

    assert result == {"ok": False, "detail": "Telegram getMe response invalid"}


async def test_tgbot_info_reports_getme_error_description() -> None:
    snapshot = {
        "settings": SimpleNamespace(TG_BOT_TOKEN="telegram-token", TG_BOT_MODE="polling"),
        "queue_size": 0,
    }

    result = await build_tgbot_info_response(
        snapshot,
        http_client=_Http({"ok": False, "description": "Unauthorized"}),
    )

    assert result == {"ok": False, "detail": "Telegram getMe failed: Unauthorized"}


async def test_tgbot_info_reports_invalid_getme_identity_field_shape() -> None:
    snapshot = {
        "settings": SimpleNamespace(TG_BOT_TOKEN="telegram-token", TG_BOT_MODE="polling"),
        "queue_size": 0,
    }

    result = await build_tgbot_info_response(
        snapshot,
        http_client=_Http({"ok": True, "result": {"first_name": ["Sub"], "username": {"bad": True}}}),
    )

    assert result == {"ok": False, "detail": "Telegram getMe response invalid"}

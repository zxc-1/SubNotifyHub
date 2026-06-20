from __future__ import annotations

import asyncio
from types import SimpleNamespace

from services.tgbot import usecases as tgbot_usecases


class _FailingTelegramClient:
    def __init__(self, token: str) -> None:
        self.token = token

    async def get(self, url: str, timeout: int) -> object:
        del timeout
        assert self.token in url
        raise RuntimeError(f"request failed for {url}")


def test_build_tgbot_info_response_masks_bot_token_in_getme_error_log(monkeypatch) -> None:
    token = "123456789:ABCDEF_secret_token"
    messages: list[str] = []

    monkeypatch.setattr(tgbot_usecases.logger, "detail", lambda message: messages.append(str(message)))

    result = asyncio.run(
        tgbot_usecases.build_tgbot_info_response(
            {"settings": SimpleNamespace(TG_BOT_TOKEN=token, TG_BOT_MODE="polling"), "queue_size": 0},
            http_client=_FailingTelegramClient(token),
        )
    )

    assert result == {"ok": False, "detail": "Bot not connected"}
    assert messages
    assert token not in messages[0]
    assert tgbot_usecases.mask_sensitive(token) in messages[0]


def test_build_tgbot_info_response_tolerates_non_numeric_queue_size() -> None:
    class _OkTelegramClient:
        async def get(self, url: str, timeout: int) -> object:
            del url, timeout

            class _Resp:
                status_code = 200

                @staticmethod
                def json() -> dict[str, object]:
                    return {"ok": True, "result": {"first_name": "Bot", "username": "demo_bot"}}

            return _Resp()

    result = asyncio.run(
        tgbot_usecases.build_tgbot_info_response(
            {"settings": SimpleNamespace(TG_BOT_TOKEN="123:token", TG_BOT_MODE="polling"), "queue_size": "oops"},
            http_client=_OkTelegramClient(),
        )
    )

    assert result == {
        "ok": True,
        "bot": {
            "first_name": "Bot",
            "username": "demo_bot",
            "photo_url": None,
            "mode": "polling",
            "queue_size": 0,
        },
    }


def test_build_config_payload_preserves_zero_int_settings() -> None:
    payload = tgbot_usecases._build_config_payload(
        SimpleNamespace(
            TG_BOT_RATE_LIMIT=0,
            TG_BOT_POLL_TIMEOUT=0,
            CLOUD115_DUP_WINDOW_MINUTES=0,
        )
    )

    assert payload["rate_limit"] == 0
    assert payload["poll_timeout"] == 0
    assert payload["cloud115_dup_window"] == 0


def test_dup_mode_compat_treats_false_string_as_disabled() -> None:
    new_env = {"CLOUD115_DUP_MODE": "count"}
    changed_keys: list[str] = []

    tgbot_usecases._apply_dup_mode_compat(
        {},
        new_env,
        changed_keys,
        SimpleNamespace(CLOUD115_DUP_PERSISTENT="false"),
    )

    assert new_env["CLOUD115_DUP_PERSISTENT"] == "true"
    assert "CLOUD115_DUP_PERSISTENT" in changed_keys

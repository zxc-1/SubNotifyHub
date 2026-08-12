from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tg_bot.features.hdhive import callbacks, handlers, parser, service, views

SECURITY_CHALLENGE_HTML = (
    '<script>self.__next_f.push([1,"38:E{\\"digest\\":\\"NEXT_REDIRECT;replace;/security-check?challenge=test-id&return=%2F;307;\\"}\\n"])</script>'
)
SSR_HTML = '<script>self.__next_f.push([1,"0:{\\"groupData\\":{\\"115\\":[{\\"title\\":\\"Demo (2026)\\"}]}}"])</script>'


def test_extract_security_challenge_path_from_next_redirect_flight() -> None:
    assert parser.extract_security_challenge_path(SECURITY_CHALLENGE_HTML) == ("/security-check?challenge=test-id&return=%2F")


def test_extract_security_challenge_path_ignores_login_redirect() -> None:
    html = '<script>self.__next_f.push([1,"1:E{\\"digest\\":\\"NEXT_REDIRECT;replace;/login;307;\\"}"])</script>'

    assert parser.extract_security_challenge_path(html) is None


def test_fetch_main_page_raises_typed_error_for_security_challenge(monkeypatch: pytest.MonkeyPatch) -> None:
    page_url = "https://hdhive.com/tv/example"
    monkeypatch.setattr(service, "fetch_page", lambda _url: SimpleNamespace(text=SECURITY_CHALLENGE_HTML))

    with pytest.raises(service.HDHiveSecurityChallengeRequired) as caught:
        service.fetch_main_page(page_url)

    assert caught.value.page_url == page_url
    assert caught.value.challenge_path == "/security-check?challenge=test-id&return=%2F"


def test_fetch_main_page_keeps_valid_ssr_group_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "fetch_page", lambda _url: SimpleNamespace(text=SSR_HTML))

    group_data, media_info = service.fetch_main_page("https://hdhive.com/tv/example")

    assert group_data == {"115": [{"title": "Demo (2026)"}]}
    assert media_info == {"name": "Demo", "year": "2026", "type": ""}


@pytest.mark.asyncio
async def test_handler_preserves_original_request_and_renders_security_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page_url = "https://hdhive.com/tv/example"
    challenge = service.HDHiveSecurityChallengeRequired(
        page_url=page_url,
        challenge_path="/security-check?challenge=test-id&return=%2F",
    )
    created: dict[str, object] = {}
    edits: list[dict[str, object]] = []

    class _SessionManager:
        def create(self, scope: str, **kwargs: object) -> None:
            created.update({"scope": scope, **kwargs})

    async def _fetch(*_args: object, **_kwargs: object) -> Exception:
        return challenge

    async def _edit(chat_id: int, message_id: int, text: str, **kwargs: object) -> None:
        edits.append(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": kwargs.get("reply_markup"),
            }
        )

    monkeypatch.setattr(handlers, "have_credentials", lambda: True)
    monkeypatch.setattr(handlers, "_service_module", lambda: service)
    monkeypatch.setattr(handlers, "_views_module", lambda: views)
    monkeypatch.setattr(handlers, "_ensure_hdhive_progress_message", lambda *_a, **_k: _async_value(77))
    monkeypatch.setattr(handlers, "_fetch_hdhive_page", _fetch)
    monkeypatch.setattr(handlers, "SESSION_MANAGER", _SessionManager())
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _edit)

    status = await handlers.handle_hdhive_link_result(
        chat_id=11,
        user_id=22,
        chat_type="private",
        url=page_url,
    )

    assert status is handlers.HDHiveHandleStatus.ACTION_REQUIRED
    assert created["scope"] == "hdhive"
    assert created["chat_id"] == 11
    assert created["user_id"] == 22
    assert created["message_id"] == 77
    assert created["data"] == {"retry_url": page_url, "chat_type": "private"}

    assert len(edits) == 1
    assert "安全验证" in str(edits[0]["text"])
    assert "重新登录" not in str(edits[0]["text"])
    buttons = [
        button
        for row in edits[0]["reply_markup"]["inline_keyboard"]  # type: ignore[index]
        for button in row
    ]
    assert any(button.get("url") == page_url for button in buttons)
    assert any(button.get("callback_data") == f"hdhive:retry:{created['token']}" for button in buttons)


@pytest.mark.asyncio
async def test_legacy_bool_handler_maps_action_required_to_false(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _action_required(**_kwargs: object) -> object:
        return handlers.HDHiveHandleStatus.ACTION_REQUIRED

    monkeypatch.setattr(handlers, "handle_hdhive_link_result", _action_required)

    handled = await handlers.handle_hdhive_link(
        chat_id=11,
        user_id=22,
        chat_type="private",
        url="https://hdhive.com/tv/example",
    )

    assert handled is False


@pytest.mark.asyncio
async def test_retry_callback_replays_original_url_and_message_for_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page_url = "https://hdhive.com/tv/example"
    calls: list[dict[str, object]] = []
    answers: list[str] = []

    class _SessionManager:
        def get_item(self, scope: str, token: str, *, touch: bool = True) -> SimpleNamespace:
            assert (scope, token, touch) == ("hdhive", "retry-token", True)
            return SimpleNamespace(
                chat_id=11,
                user_id=22,
                message_id=77,
                data={"retry_url": page_url, "chat_type": "private"},
            )

    async def _handle(**kwargs: object) -> bool:
        calls.append(dict(kwargs))
        return True

    async def _answer(_cbid: str, text: str, *_args: object) -> None:
        answers.append(text)

    async def _edit(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(callbacks, "SESSION_MANAGER", _SessionManager())
    monkeypatch.setattr(callbacks, "_handlers_module", lambda: SimpleNamespace(handle_hdhive_link=_handle), raising=False)
    monkeypatch.setattr(callbacks, "tg_answer_callback", _answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _edit)

    await callbacks.process_hdhive_callback(
        {
            "data": "hdhive:retry:retry-token",
            "id": "callback-id",
            "message": {"chat": {"id": 11}, "message_id": 999},
            "from": {"id": 22},
        }
    )

    assert answers == ["已收到"]
    assert calls == [
        {
            "chat_id": 11,
            "user_id": 22,
            "chat_type": "private",
            "url": page_url,
            "edit_message_id": 77,
        }
    ]


@pytest.mark.asyncio
async def test_retry_callback_coalesces_concurrent_double_click(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0
    answers: list[str] = []

    class _SessionManager:
        def get_item(self, _scope: str, _token: str, *, touch: bool = True) -> SimpleNamespace:
            return SimpleNamespace(
                chat_id=11,
                user_id=22,
                message_id=77,
                data={
                    "retry_url": "https://hdhive.com/tv/example",
                    "chat_type": "private",
                },
            )

    async def _handle(**_kwargs: object) -> bool:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return True

    async def _answer(_cbid: str, text: str, *_args: object) -> None:
        answers.append(text)

    async def _edit(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(callbacks, "SESSION_MANAGER", _SessionManager())
    monkeypatch.setattr(callbacks, "_handlers_module", lambda: SimpleNamespace(handle_hdhive_link=_handle))
    monkeypatch.setattr(callbacks, "tg_answer_callback", _answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _edit)

    callback = {
        "data": "hdhive:retry:retry-token",
        "message": {"chat": {"id": 11}, "message_id": 77},
        "from": {"id": 22},
    }
    await asyncio.gather(
        callbacks.process_hdhive_callback({**callback, "id": "callback-1"}),
        callbacks.process_hdhive_callback({**callback, "id": "callback-2"}),
    )

    assert calls == 1
    assert sorted(answers) == sorted(["已收到", "正在处理中，请勿重复点击"])


async def _async_value(value: object) -> object:
    return value

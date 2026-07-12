from __future__ import annotations

from typing import Any

LOGIN_ACTION_ID = "60fa90cd12ef820cb5702d72ba8d0e906c94cc15b9"
TELEGRAM_LOGIN_ACTION_ID = "40f225e7bddc77a82387ea86b7f4a41aff37318af8"


class _FakeChunkResponse:
    status_code = 200

    def __init__(self, text: str) -> None:
        self.text = text


class _FakeChunkClient:
    chunk_text = ""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __enter__(self) -> "_FakeChunkClient":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def get(self, _url: str) -> _FakeChunkResponse:
        return _FakeChunkResponse(self.chunk_text)


def test_login_discovery_prefers_exact_login_action_over_telegram_login(monkeypatch) -> None:
    from tg_bot.features.hdhive import discovery_login

    telegram_reference = (
        f'(0,a.createServerReference)("{TELEGRAM_LOGIN_ACTION_ID}",'
        'a.callServer,void 0,a.findSourceMapURL,"telegramLogin");'
        '{"username":"","password":"","redirect":"/login","auth":"telegram"}'
    )
    login_reference = f'(0,a.createServerReference)("{LOGIN_ACTION_ID}",a.callServer,void 0,a.findSourceMapURL,"login");'
    _FakeChunkClient.chunk_text = telegram_reference + ("x" * 2000) + login_reference
    monkeypatch.setattr(discovery_login.httpx, "Client", _FakeChunkClient)

    best, freq, strong, scanned = discovery_login._collect_login_candidates(["/_next/static/chunks/login.js"])
    ranked = discovery_login._rank_login_candidates(best, freq, strong)

    assert scanned == 1
    assert ranked[0][0] == LOGIN_ACTION_ID
    assert best[LOGIN_ACTION_ID] > best[TELEGRAM_LOGIN_ACTION_ID]


def test_login_discovery_keeps_exact_login_when_telegram_action_is_strong(monkeypatch) -> None:
    from tg_bot.features.hdhive import discovery_login

    strong_telegram_reference = (
        f'createServerReference("{TELEGRAM_LOGIN_ACTION_ID}",'
        'callServer,void 0,findSourceMapURL,"telegramLogin");'
        '{"username":"","password":"","redirect":"/login","auth":"telegram"}'
    )
    named_login_reference = f'(0,a.createServerReference)("{LOGIN_ACTION_ID}",a.callServer,void 0,a.findSourceMapURL,"login");'
    _FakeChunkClient.chunk_text = strong_telegram_reference + ("x" * 2000) + named_login_reference
    monkeypatch.setattr(discovery_login.httpx, "Client", _FakeChunkClient)

    best, freq, strong, scanned = discovery_login._collect_login_candidates(["/_next/static/chunks/login.js"])
    ranked = discovery_login._rank_login_candidates(best, freq, strong)

    assert scanned == 1
    assert LOGIN_ACTION_ID in strong
    assert ranked[0][0] == LOGIN_ACTION_ID
    assert best[LOGIN_ACTION_ID] > best[TELEGRAM_LOGIN_ACTION_ID]

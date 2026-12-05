from __future__ import annotations

import pytest


def test_parser_extracts_hdhive_and_excludes_from_http_other() -> None:
    from tg_bot.common.parser import parse_incoming_text

    txt = "https://hdhive.com/movie/abc-123 https://example.com/a"
    out = parse_incoming_text(txt)
    assert out["kind"] == "url_sets"
    assert "hdhive_urls" in out
    # 旧域名 hdhive.com 已停放：认成 HDHive 链接，换成现在的域名
    assert out["hdhive_urls"] == ["https://re0.me/movie/abc-123"]
    assert "https://hdhive.com/movie/abc-123" not in (out.get("http_other_urls") or [])
    assert "https://example.com/a" in (out.get("http_other_urls") or [])


def test_type_decision_counts_only_actionable_types() -> None:
    from tg_bot.app.type_decision import summarize_action_types

    s = summarize_action_types(share_urls=["a"], offline_urls=[], hdhive_urls=["h1", "h2"])
    assert s.type_count == 2
    assert s.has_share is True
    assert s.has_offline is False
    assert s.has_hdhive is True


def test_dispatcher_extracts_inline_keyboard_urls() -> None:
    from tg_bot.app.dispatcher import _extract_inline_keyboard_urls

    msg = {
        "reply_markup": {
            "inline_keyboard": [
                [{"text": "A", "url": "https://115.com/s/xxxx"}],
                [{"text": "B", "url": "https://hdhive.com/movie/abc-123"}, {"text": "C"}],
            ]
        }
    }
    urls = _extract_inline_keyboard_urls(msg)
    assert urls == ["https://115.com/s/xxxx", "https://hdhive.com/movie/abc-123"]


@pytest.mark.asyncio
async def test_telegra_resolve_extracts_hdhive_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.app import parse_urls as m

    class Resp:
        status_code = 200
        text = "<a href='https://hdhive.com/tv/abc-123'>x</a>"
        closed = False

        async def aclose(self) -> None:
            self.closed = True

    response = Resp()

    async def _fake_get_http_client():
        return object()

    async def _fake_async_request_with_retry(*args, **kwargs):
        return response

    monkeypatch.setattr(m, "get_http_client", _fake_get_http_client)
    monkeypatch.setattr(m, "async_request_with_retry", _fake_async_request_with_retry)

    share, offline, hdhive, tip = await m.resolve_telegra_and_normalize_url_sets(share_urls=[], telegra_urls=["https://telegra.ph/x"], offline_urls=[])
    assert share == []
    assert offline == []
    assert hdhive == ["https://re0.me/tv/abc-123"]
    assert tip is not None
    assert response.closed is True

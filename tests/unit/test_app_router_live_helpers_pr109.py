from __future__ import annotations

import asyncio
from types import SimpleNamespace

import tg_bot.app.router as router
from tests.unit.test_app_router_live_delegates_pr100 import MODULE_PATH, _patch_router_owner_names


def test_router_local_helper_names_follow_owner_module_patch_contract(monkeypatch) -> None:
    _patch_router_owner_names(monkeypatch)
    seen: list[tuple[str, object]] = []
    sent: list[tuple[int, str]] = []

    async def _resolve_v2(*, share_urls, telegra_urls, offline_urls):
        seen.append(("resolve", list(telegra_urls)))
        return ["share-v2"], ["offline-v2"], ["hdhive-v2"], "tip-v2"

    def _summarize_v2(**kwargs):
        seen.append(("summary", kwargs["hdhive_urls"]))
        return SimpleNamespace(
            share_n=0,
            offline_n=0,
            hdhive_n=0,
            type_count=0,
            has_share=False,
            has_offline=False,
            has_hdhive=False,
        )

    async def _dispatch_v2(*, handlers, chat_id, user_id, chat_type, urls, ctx_map):
        seen.append(
            (
                "dispatch",
                {
                    "handlers": handlers,
                    "urls": urls,
                    "ctx_map": ctx_map,
                    "chat_id": chat_id,
                    "user_id": user_id,
                    "chat_type": chat_type,
                },
            )
        )

    async def _fake_send_message(chat_id: int, text: str):
        sent.append((chat_id, text))

    monkeypatch.setattr(router, "resolve_telegra_and_normalize_url_sets", _resolve_v2)
    monkeypatch.setattr(router, "summarize_action_types", _summarize_v2)
    monkeypatch.setattr(router, "build_url_handlers", lambda: ["handler-v2"])
    monkeypatch.setattr(router, "dispatch_and_consume_urls", _dispatch_v2)
    monkeypatch.setattr(router, "tg_send_message", _fake_send_message)

    asyncio.run(
        router.handle_url_sets(
            chat_id=9,
            user_id=10,
            chat_type="private",
            parsed={
                "telegra_urls": ["https://telegra.ph/abc"],
                "http_other_urls": ["https://example.com/page"],
                "http_other_ctx": {"https://example.com/page": {"title": "demo"}},
            },
        )
    )

    assert seen == [
        ("resolve", ["https://telegra.ph/abc"]),
        ("summary", ["hdhive-v2"]),
        (
            "dispatch",
            {
                "handlers": ["handler-v2"],
                "urls": ["https://example.com/page"],
                "ctx_map": {"https://example.com/page": {"title": "demo"}},
                "chat_id": 9,
                "user_id": 10,
                "chat_type": "private",
            },
        ),
    ]
    assert sent == [(9, "tip-v2\n\n⚠️ 仅检测到网页链接，未发现 115/离线/HDhive；请粘贴真实 115 分享或 magnet/ed2k。")]


def test_router_empty_route_suppresses_fallback_when_url_handler_consumes_all(monkeypatch) -> None:
    sent: list[tuple[int, str]] = []

    async def _resolve_v2(*, share_urls, telegra_urls, offline_urls):
        return list(share_urls), list(offline_urls), [], None

    def _summarize_v2(**_kwargs):
        return SimpleNamespace(
            share_n=0,
            offline_n=0,
            hdhive_n=0,
            type_count=0,
            has_share=False,
            has_offline=False,
            has_hdhive=False,
        )

    async def _dispatch_v2(*, urls, ctx_map, **_kwargs):
        urls.clear()
        ctx_map.clear()

    async def _fake_send_message(chat_id: int, text: str):
        sent.append((chat_id, text))

    monkeypatch.setattr(router, "resolve_telegra_and_normalize_url_sets", _resolve_v2)
    monkeypatch.setattr(router, "summarize_action_types", _summarize_v2)
    monkeypatch.setattr(router, "build_url_handlers", lambda: ["handler-v2"])
    monkeypatch.setattr(router, "dispatch_and_consume_urls", _dispatch_v2)
    monkeypatch.setattr(router, "tg_send_message", _fake_send_message)

    asyncio.run(
        router.handle_url_sets(
            chat_id=9,
            user_id=10,
            chat_type="private",
            parsed={
                "http_other_urls": ["https://feature.example/page"],
                "http_other_ctx": {"https://feature.example/page": {"title": "demo"}},
            },
        )
    )

    assert sent == []


def test_router_source_does_not_keep_static_local_helper_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "router_deps" not in source
    assert "def __getattr__(name: str):" not in source

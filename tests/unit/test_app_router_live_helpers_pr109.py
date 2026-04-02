from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/app/router.py"


class _FakeTask:
    def cancel(self) -> None:
        return None


class _FakeStop:
    def set(self) -> None:
        return None


class _FakeProgress:
    def __init__(self) -> None:
        self.message_id = 1

    @classmethod
    async def ensure(cls, *args, **kwargs):
        return cls()

    async def step(self, *args, **kwargs) -> None:
        return None

    async def done_ok(self, *args, **kwargs) -> None:
        return None

    async def done_fail(self, *args, **kwargs) -> None:
        return None

    def start_heartbeat(self, *, hint: str):
        return _FakeTask(), _FakeStop()


def _noop_logger():
    return SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        info=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
    )


def _load_router_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hdhive_pkg = ModuleType("tg_bot.features.hdhive")
    hdhive_pkg.__path__ = []  # type: ignore[attr-defined]
    type_hub_pkg = ModuleType("tg_bot.features.type_hub")
    type_hub_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    router = ModuleType("tg_bot.app.router")
    router.__file__ = str(MODULE_PATH)
    router.__package__ = "tg_bot.app"

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: _noop_logger()

    stage_timer_module = ModuleType("core.stage_timer")
    stage_timer_module.StageTimer = lambda: SimpleNamespace(
        mark=lambda *args, **kwargs: None,
        total_ms=lambda: 0,
        top_slow=lambda: [],
        stage_ms={},
    )

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_send_message = _noop_async

    bg_tasks_module = ModuleType("tg_bot.common.bg_tasks")
    bg_tasks_module.spawn_bg_task = _noop_async

    progress_module = ModuleType("tg_bot.common.progress")
    progress_module.TgProgressMessage = _FakeProgress

    hdhive_handlers = ModuleType("tg_bot.features.hdhive.handlers")
    hdhive_handlers.handle_hdhive_link = _noop_async

    type_hub_usecase = ModuleType("tg_bot.features.type_hub.type_hub_usecase")
    type_hub_usecase.send_type_hub_summary = _noop_async

    handlers_cloud115 = ModuleType("tg_bot.app.handlers_cloud115")
    handlers_cloud115.run_cloud115_offline_submit = _noop_async

    handlers_share = ModuleType("tg_bot.app.handlers_share")
    handlers_share.handle_plain_text_pending_password = _noop_async
    handlers_share.prepare_pending_password_assist = _noop_async
    handlers_share.run_share_urls = _noop_async

    parse_urls = ModuleType("tg_bot.app.parse_urls")

    async def _resolve_telegra_and_normalize_url_sets(*, share_urls, telegra_urls, offline_urls):
        return list(share_urls), list(offline_urls), [], None

    parse_urls.resolve_telegra_and_normalize_url_sets = _resolve_telegra_and_normalize_url_sets

    type_decision = ModuleType("tg_bot.app.type_decision")
    type_decision.summarize_action_types = lambda **kwargs: SimpleNamespace(
        share_n=0,
        offline_n=0,
        hdhive_n=0,
        type_count=0,
        has_share=False,
        has_offline=False,
        has_hdhive=False,
    )

    url_handler_registry = ModuleType("tg_bot.app.url_handler_registry")
    url_handler_registry.build_url_handlers = lambda: []
    url_handler_registry.dispatch_and_consume_urls = _noop_async

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hdhive": hdhive_pkg,
        "tg_bot.features.type_hub": type_hub_pkg,
        "tg_bot.common": common_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "core.stage_timer": stage_timer_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.common.bg_tasks": bg_tasks_module,
        "tg_bot.common.progress": progress_module,
        "tg_bot.features.hdhive.handlers": hdhive_handlers,
        "tg_bot.features.type_hub.type_hub_usecase": type_hub_usecase,
        "tg_bot.app.handlers_cloud115": handlers_cloud115,
        "tg_bot.app.handlers_share": handlers_share,
        "tg_bot.app.parse_urls": parse_urls,
        "tg_bot.app.type_decision": type_decision,
        "tg_bot.app.url_handler_registry": url_handler_registry,
        "tg_bot.app.router": router,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), router.__dict__)
    return router, modules


def test_router_local_helper_modules_follow_live_modules(monkeypatch) -> None:
    router, modules = _load_router_with_fake_modules(monkeypatch)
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
        seen.append(("dispatch", {"handlers": handlers, "urls": urls, "ctx_map": ctx_map, "chat_id": chat_id, "user_id": user_id, "chat_type": chat_type}))

    async def _fake_send_message(chat_id: int, text: str):
        sent.append((chat_id, text))

    modules["tg_bot.app.parse_urls"].resolve_telegra_and_normalize_url_sets = _resolve_v2
    modules["tg_bot.app.type_decision"].summarize_action_types = _summarize_v2
    modules["tg_bot.app.url_handler_registry"].build_url_handlers = lambda: ["handler-v2"]
    modules["tg_bot.app.url_handler_registry"].dispatch_and_consume_urls = _dispatch_v2
    router.tg_send_message = _fake_send_message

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


def test_router_source_does_not_keep_static_local_helper_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .parse_urls import resolve_telegra_and_normalize_url_sets" not in source
    assert "from .type_decision import summarize_action_types" not in source
    assert "from .url_handler_registry import build_url_handlers, dispatch_and_consume_urls" not in source

from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/hdhive/callbacks.py"
HANDLERS_PATH = ROOT / "tg_bot/features/hdhive/handlers.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_hdhive_handlers_with_stale_package_aliases(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    hdhive_pkg = _make_package("tg_bot.features.hdhive")
    ports_pkg = _make_package("ports")
    tg_bot_common_pkg = _make_package("tg_bot.common")
    core_pkg = _make_package("core")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        info=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
    )

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _edit_message(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    async def _send_message(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    async def _send_message_ret(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return 123

    tg_bot_api_module.tg_edit_message_kb = _edit_message
    tg_bot_api_module.tg_send_message = _send_message
    tg_bot_api_module.tg_send_message_ret = _send_message_ret

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(create=lambda *args, **kwargs: None)

    url_patterns_module = ModuleType("tg_bot.common.url_patterns")
    url_patterns_module.is_hdhive_url = lambda url: url.startswith("https://hdhive")
    # 和真实实现一样：不认识的域名返回 None，处理器原样用传进来的地址
    url_patterns_module.canonical_hdhive_url = lambda _url: None

    auth_module = ModuleType("tg_bot.features.hdhive.auth")
    auth_module.have_credentials = lambda: True

    constants_module = ModuleType("tg_bot.features.hdhive.constants")
    constants_module.HDHIVE_SCOPE = "hdhive"
    constants_module.HDHIVE_SESSION_TTL_SEC = 600

    stale_service = ModuleType("stale_service")
    stale_service.fetch_main_page = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("不应命中 stale service"))

    live_service = ModuleType("tg_bot.features.hdhive.service")

    def _fetch_main_page(url):  # type: ignore[no-untyped-def]
        seen.append(f"service:{url}")
        return ({"115": [{"slug": "slug-1"}]}, {"name": "Live Name"})

    live_service.fetch_main_page = _fetch_main_page

    stale_views = ModuleType("stale_views")
    stale_views.build_main_menu = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("不应命中 stale views"))

    live_views = ModuleType("tg_bot.features.hdhive.views")

    def _build_main_menu(tok, group_data, media_info):  # type: ignore[no-untyped-def]
        seen.append(f"views:{tok}:{media_info['name']}")
        return ("live-main-menu", {"inline_keyboard": []})

    live_views.build_main_menu = _build_main_menu

    module = ModuleType("tg_bot.features.hdhive.handlers")
    module.__file__ = str(HANDLERS_PATH)
    module.__package__ = "tg_bot.features.hdhive"

    for name, mod in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hdhive": hdhive_pkg,
        "tg_bot.features.hdhive.handlers": module,
        "tg_bot.features.hdhive.service": live_service,
        "tg_bot.features.hdhive.views": live_views,
        "tg_bot.features.hdhive.auth": auth_module,
        "tg_bot.features.hdhive.constants": constants_module,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.common": tg_bot_common_pkg,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.common.url_patterns": url_patterns_module,
        "core": core_pkg,
        "core.logging": logging_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    hdhive_pkg.service = stale_service
    hdhive_pkg.views = stale_views

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), module.__dict__)
    return module, seen


def _load_hdhive_callbacks_with_stale_package_aliases(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    hdhive_pkg = _make_package("tg_bot.features.hdhive")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    tg_bot_common_pkg = _make_package("tg_bot.common")
    ports_pkg = _make_package("ports")
    core_pkg = _make_package("core")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        ok=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
    )

    stage_timer_module = ModuleType("core.stage_timer")
    stage_timer_module.StageTimer = lambda: SimpleNamespace(mark=lambda *a, **k: None, total_ms=lambda: 0, top_slow=lambda: [])

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _answer_callback(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    async def _edit_message(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    tg_bot_api_module.tg_answer_callback = _answer_callback
    tg_bot_api_module.tg_edit_message_kb = _edit_message
    # hdhive.callbacks 会话过期时只清按钮，模块顶层导入了 tg_clear_keyboard
    tg_bot_api_module.tg_clear_keyboard = _edit_message

    bg_tasks_module = ModuleType("tg_bot.common.bg_tasks")
    bg_tasks_module.spawn_bg_task = lambda coro, *, label=None: (seen.append(f"spawn:{label}"), coro.close())

    progress_module = ModuleType("tg_bot.common.progress")

    class _FakeProgressMessage:
        def __init__(self, *args, **kwargs) -> None:  # type: ignore[no-untyped-def]
            self.message_id = kwargs.get("message_id", 0)

        def start_heartbeat(self, hint=None):  # type: ignore[no-untyped-def]
            stop = SimpleNamespace(set=lambda: None)
            task = SimpleNamespace(cancel=lambda: None)
            return task, stop

        async def step(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            return None

        async def set_with_kb(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            return None

        async def done_ok(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            return None

        async def done_fail(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            return None

    progress_module.TgProgressMessage = _FakeProgressMessage

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(get=lambda *args, **kwargs: None)

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HDHIVE="hdhive:")

    constants_module = ModuleType("tg_bot.features.hdhive.constants")
    constants_module.HDHIVE_SCOPE = "hdhive"

    stale_service = ModuleType("stale_service")
    stale_service.is_115_url = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("不应命中 stale service"))

    live_service = ModuleType("tg_bot.features.hdhive.service")
    live_service.is_115_url = lambda url: (seen.append(f"service:is115:{url}"), True)[1]
    live_service.unlock_resource = lambda *_args, **_kwargs: {"url": ""}
    live_service.get_resource_url = lambda *_args, **_kwargs: {"url": "https://115.com/s/live"}
    live_service.build_full_url = lambda result: result.get("url") or result.get("full_url") or ""

    stale_views = ModuleType("stale_views")
    stale_views.build_115_auto_message = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("不应命中 stale views"))

    live_views = ModuleType("tg_bot.features.hdhive.views")
    live_views.build_115_auto_message = lambda url, media_info: seen.append(f"views:auto:{url}:{media_info['name']}") or "live-auto-message"
    live_views.build_result_message = lambda *_args, **_kwargs: ("live-result", {"inline_keyboard": []})
    live_views.build_main_menu = lambda *_args, **_kwargs: ("main", {"inline_keyboard": []})
    live_views.build_pan_menu = lambda *_args, **_kwargs: ("pan", {"inline_keyboard": []})
    live_views.build_unlock_confirm = lambda *_args, **_kwargs: ("unlock", {"inline_keyboard": []})

    module = ModuleType("tg_bot.features.hdhive.callbacks")
    module.__file__ = str(CALLBACKS_PATH)
    module.__package__ = "tg_bot.features.hdhive"

    for name, mod in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hdhive": hdhive_pkg,
        "tg_bot.features.hdhive.callbacks": module,
        "tg_bot.features.hdhive.service": live_service,
        "tg_bot.features.hdhive.views": live_views,
        "tg_bot.features.hdhive.constants": constants_module,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.common": tg_bot_common_pkg,
        "tg_bot.common.bg_tasks": bg_tasks_module,
        "tg_bot.common.progress": progress_module,
        "tg_bot.common.session_manager": session_manager_module,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api_module,
        "core": core_pkg,
        "core.logging": logging_module,
        "core.stage_timer": stage_timer_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    hdhive_pkg.service = stale_service
    hdhive_pkg.views = stale_views

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), module.__dict__)
    return module, seen


def test_hdhive_handlers_use_direct_live_service_and_views_submodules(monkeypatch) -> None:
    module, seen = _load_hdhive_handlers_with_stale_package_aliases(monkeypatch)

    asyncio.run(
        module.handle_hdhive_link(
            chat_id=1,
            user_id=2,
            chat_type="private",
            url="https://hdhive.example/item/1",
        )
    )

    assert seen[0] == "service:https://hdhive.example/item/1"
    assert seen[1].startswith("views:")
    assert seen[1].endswith(":Live Name")


def test_hdhive_callbacks_use_direct_live_service_and_views_submodules(monkeypatch) -> None:
    module, seen = _load_hdhive_callbacks_with_stale_package_aliases(monkeypatch)

    asyncio.run(
        module._handle_resource_result(
            chat_id=1,
            user_id=2,
            message_id=3,
            tok="tok-1",
            pan_type="115",
            url="https://115.com/s/live",
            res_info={"title": "资源"},
            media_info={"name": "Live Name"},
        )
    )

    assert seen == [
        "service:is115:https://115.com/s/live",
        "views:auto:https://115.com/s/live:Live Name",
    ]


def test_hdhive_sources_use_direct_submodule_helpers() -> None:
    callbacks_source = CALLBACKS_PATH.read_text(encoding="utf-8")
    handlers_source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert "from . import service" not in callbacks_source
    assert "from . import views" not in callbacks_source
    assert 'import_module("tg_bot.features.hdhive.service")' in callbacks_source
    assert 'import_module("tg_bot.features.hdhive.views")' in callbacks_source

    assert "from . import service" not in handlers_source
    assert "from . import views" not in handlers_source
    assert 'import_module("tg_bot.features.hdhive.service")' in handlers_source
    assert 'import_module("tg_bot.features.hdhive.views")' in handlers_source

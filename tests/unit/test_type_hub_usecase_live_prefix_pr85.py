from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

from core.suppress import safe_hash8

ROOT = Path(__file__).resolve().parents[2]
USECASE_PATH = ROOT / "tg_bot/features/type_hub/type_hub_usecase.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


def _make_usecase_module() -> ModuleType:
    usecase = ModuleType("tg_bot.features.type_hub.type_hub_usecase")
    usecase.__file__ = str(USECASE_PATH)
    usecase.__package__ = "tg_bot.features.type_hub"
    return usecase


def _build_package_modules(usecase: ModuleType) -> dict[str, ModuleType]:
    return {
        "tg_bot": _make_package("tg_bot"),
        "tg_bot.features": _make_package("tg_bot.features"),
        "tg_bot.features.type_hub": _make_package("tg_bot.features.type_hub"),
        "tg_bot.features.hdhive": _make_package("tg_bot.features.hdhive"),
        "tg_bot.app": _make_package("tg_bot.app"),
        "tg_bot.common": _make_package("tg_bot.common"),
        "tg_bot.callbacks": _make_package("tg_bot.callbacks"),
        "core": _make_package("core"),
        "ports": _make_package("ports"),
        "tg_bot.features.type_hub.type_hub_usecase": usecase,
    }


def _build_core_modules() -> dict[str, ModuleType]:
    return {
        "core.logging": _make_module(
            "core.logging",
            get_biz_logger=lambda _name: SimpleNamespace(
                warn_once=lambda *args, **kwargs: None,
                ok=lambda *args, **kwargs: None,
                warn=lambda *args, **kwargs: None,
                fail=lambda *args, **kwargs: None,
                info=lambda *args, **kwargs: None,
            ),
        ),
        "core.stage_timer": _make_module(
            "core.stage_timer",
            StageTimer=lambda: SimpleNamespace(
                mark=lambda *args, **kwargs: None,
                total_ms=lambda: 0,
                top_slow=lambda: [],
            ),
        ),
        "core.suppress": _make_module(
            "core.suppress",
            suppress=lambda *args, **kwargs: None,
            safe_hash8=safe_hash8,
        ),
    }


def _build_tg_bot_api_module(
    answers: list[str],
    cleared: list[tuple[int, int]],
    edited: list[tuple[int, int, str]],
    sent_keyboards: list[dict],
) -> ModuleType:
    async def _answer_callback(_cbid, text, *args, **kwargs):
        del args, kwargs
        answers.append(text)

    async def _clear_keyboard(chat_id, message_id, *args, **kwargs):
        del args, kwargs
        cleared.append((chat_id, message_id))

    async def _edit_message_clear_kb(chat_id, message_id, text, *args, **kwargs):
        del args, kwargs
        edited.append((chat_id, message_id, text))

    async def _send_message_ret(_chat_id, _text, reply_markup=None, *args, **kwargs):
        del args, kwargs
        sent_keyboards.append(reply_markup or {})
        return 99

    return _make_module(
        "ports.tg_bot_api",
        tg_answer_callback=_answer_callback,
        tg_clear_keyboard=_clear_keyboard,
        tg_edit_message_clear_kb=_edit_message_clear_kb,
        tg_send_message_ret=_send_message_ret,
    )


def _build_session_manager_module(
    session_items: dict[str, SimpleNamespace],
    popped_tokens: list[str],
) -> ModuleType:
    def _create(scope, token, chat_id, user_id, message_id, data, ttl_sec, sliding):
        del scope, ttl_sec, sliding
        session_items[token] = SimpleNamespace(
            chat_id=chat_id,
            user_id=user_id,
            message_id=message_id,
            data=dict(data),
        )

    def _get_item(_scope, token, touch=True):
        del touch
        return session_items.get(token)

    handled: set[str] = set()

    def _pop(_scope, token):
        popped_tokens.append(token)
        item = session_items.pop(token, None)
        if item is not None:
            handled.add(token)
        return item

    # 和真实 SessionManager 一样：pop 真删掉了会话才算已处理
    return _make_module(
        "tg_bot.common.session_manager",
        HANDLED_TEXT="已处理过，无需再点",
        SESSION_MANAGER=SimpleNamespace(
            create=_create,
            get_item=_get_item,
            pop=_pop,
            was_handled=lambda _scope, token: token in handled,
            cleanup=lambda: None,
        ),
    )


def _build_feature_modules(_noop_async) -> dict[str, ModuleType]:
    return {
        "tg_bot.app.handlers_cloud115": _make_module(
            "tg_bot.app.handlers_cloud115",
            run_cloud115_offline_submit=_noop_async,
        ),
        "tg_bot.app.handlers_share": _make_module(
            "tg_bot.app.handlers_share",
            prepare_pending_password_assist=_noop_async,
            run_share_urls=_noop_async,
        ),
        "tg_bot.common.bg_tasks": _make_module(
            "tg_bot.common.bg_tasks",
            spawn_bg_task=_noop_async,
        ),
        "tg_bot.common.progress": _make_module(
            "tg_bot.common.progress",
            TgProgressMessage=type(
                "FakeProgress",
                (),
                {"ensure": classmethod(lambda cls, *args, **kwargs: None)},
            ),
        ),
        "tg_bot.callbacks.prefixes": _make_module(
            "tg_bot.callbacks.prefixes",
            CBPrefix=SimpleNamespace(TYPE_HUB="type_hub:"),
        ),
        "tg_bot.common.callback_guard": _make_module(
            "tg_bot.common.callback_guard",
            CALLBACK_GUARD=SimpleNamespace(),
        ),
        "tg_bot.features.hdhive.handlers": _make_module(
            "tg_bot.features.hdhive.handlers",
            handle_hdhive_link=_noop_async,
        ),
        "tg_bot.features.type_hub.type_hub_ui": _make_module(
            "tg_bot.features.type_hub.type_hub_ui",
            build_type_hub_keyboard=lambda prefix, tok: {"inline_keyboard": [[{"text": "share", "callback_data": f"{prefix}share:{tok}"}]]},
            build_type_hub_text=lambda *args, **kwargs: "type-hub",
        ),
    }


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _load_type_hub_usecase_with_fake_prefix_modules(monkeypatch):
    answers: list[str] = []
    cleared: list[tuple[int, int]] = []
    edited: list[tuple[int, int, str]] = []
    sent_keyboards: list[dict] = []
    session_items: dict[str, SimpleNamespace] = {}
    popped_tokens: list[str] = []
    usecase = _make_usecase_module()

    async def _noop_async(*args, **kwargs):
        return None

    modules = _build_package_modules(usecase)
    modules.update(_build_core_modules())
    modules["ports.tg_bot_api"] = _build_tg_bot_api_module(answers, cleared, edited, sent_keyboards)
    modules["tg_bot.common.session_manager"] = _build_session_manager_module(session_items, popped_tokens)
    feature_modules = _build_feature_modules(_noop_async)
    modules.update(feature_modules)
    _install_modules(monkeypatch, modules)

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), usecase.__dict__)
    return (
        usecase,
        feature_modules["tg_bot.callbacks.prefixes"],
        answers,
        sent_keyboards,
        cleared,
        edited,
        popped_tokens,
        session_items,
    )


def test_type_hub_usecase_summary_keyboard_follows_live_prefix_module(monkeypatch) -> None:
    usecase, prefixes_module, _answers, sent_keyboards, _cleared, _edited, _popped, _session_items = _load_type_hub_usecase_with_fake_prefix_modules(
        monkeypatch
    )

    prefixes_module.CBPrefix = SimpleNamespace(TYPE_HUB="type_hub_new:")

    asyncio.run(
        usecase.send_type_hub_summary(
            chat_id=1,
            user_id=2,
            chat_type="private",
            share_urls=["https://share.example/1"],
            offline_urls=[],
            hdhive_urls=[],
        )
    )

    callback_data = sent_keyboards[-1]["inline_keyboard"][0][0]["callback_data"]
    assert callback_data.startswith("type_hub_new:")


def test_type_hub_usecase_gate_follows_live_prefix_module(monkeypatch) -> None:
    usecase, prefixes_module, answers, _sent_keyboards, _cleared, edited, popped_tokens, session_items = _load_type_hub_usecase_with_fake_prefix_modules(
        monkeypatch
    )

    prefixes_module.CBPrefix = SimpleNamespace(TYPE_HUB="type_hub_new:")
    session_items["tok-new"] = SimpleNamespace(
        chat_id=1,
        user_id=3,
        message_id=2,
        data={"done": False},
    )

    asyncio.run(
        usecase.process_type_hub_callback(
            {
                "data": "type_hub:close:tok-old",
                "id": "cb-old",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )
    asyncio.run(
        usecase.process_type_hub_callback(
            {
                "data": "type_hub_new:close:tok-new",
                "id": "cb-new",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )

    assert answers == ["已忽略", "已取消"]
    assert edited[-1] == (1, 2, "❌ 已取消")
    assert popped_tokens == ["tok-new"]


def test_type_hub_usecase_source_does_not_freeze_prefix() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "from ...callbacks.prefixes import CBPrefix" not in source
    assert "_PREFIX = CBPrefix.TYPE_HUB" not in source


def test_type_hub_usecase_resets_done_when_background_spawn_fails(monkeypatch) -> None:
    usecase, prefixes_module, _answers, _sent_keyboards, _cleared, _edited, _popped_tokens, session_items = _load_type_hub_usecase_with_fake_prefix_modules(
        monkeypatch
    )
    prefixes_module.CBPrefix = SimpleNamespace(TYPE_HUB="type_hub:")
    session_items["tok-fail"] = SimpleNamespace(
        chat_id=1,
        user_id=3,
        message_id=2,
        data={
            "done": False,
            "chat_type": "private",
            "share_urls": ["https://115.com/s/demo"],
            "offline_urls": [],
            "hdhive_urls": [],
        },
    )

    class _Guard:
        async def __aenter__(self):
            return True

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _FakeProgress:
        message_id = 2

        @classmethod
        async def ensure(cls, *args, **kwargs):
            del args, kwargs
            return cls()

    async def _raise_spawn(*args, **kwargs):
        del args, kwargs
        raise RuntimeError("spawn failed")

    usecase.CALLBACK_GUARD = SimpleNamespace(guard=lambda *args, **kwargs: _Guard())
    usecase.TgProgressMessage = _FakeProgress
    usecase.spawn_bg_task = _raise_spawn

    try:
        asyncio.run(
            usecase.process_type_hub_callback(
                {
                    "data": "type_hub:share:tok-fail",
                    "id": "cb-fail",
                    "message": {"chat": {"id": 1}, "message_id": 2},
                    "from": {"id": 3},
                }
            )
        )
    except RuntimeError as exc:
        assert str(exc) == "spawn failed"
    else:  # pragma: no cover - defensive assertion
        raise AssertionError("spawn failure should propagate to the callback wrapper")

    assert session_items["tok-fail"].data["done"] is False

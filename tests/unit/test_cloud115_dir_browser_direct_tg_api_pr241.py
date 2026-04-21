from __future__ import annotations

import asyncio
from functools import partial
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
DIR_BROWSER_PATH = ROOT / "tg_bot/features/cloud115/dir_browser.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


class _FakeItem:
    def __init__(self, data: dict[str, object]) -> None:
        self.data = data


class _FakeSessionManager:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], _FakeItem] = {}
        self.require_calls: list[dict[str, object]] = []
        self.create_calls: list[dict[str, object]] = []

    def cleanup(self) -> None:
        return None

    def create(self, scope: str, **kwargs):  # type: ignore[no-untyped-def]
        self.create_calls.append({"scope": scope, **kwargs})
        return "token-created"

    def get_item(self, scope: str, token: str, *, touch: bool = False):  # type: ignore[no-untyped-def]
        return self.items.get((scope, token))

    async def require_callback(self, scope: str, token: str, **kwargs):  # type: ignore[no-untyped-def]
        self.require_calls.append({"scope": scope, "token": token, **kwargs})
        item = self.items.get((scope, token))
        return None if item is None else item.data


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


def _make_feature_module(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__file__ = str(DIR_BROWSER_PATH)
    module.__package__ = "tg_bot.features.cloud115"
    return module


class _Guard:
    async def __aenter__(self) -> bool:
        return True

    async def __aexit__(self, exc_type, exc, tb) -> bool:  # type: ignore[no-untyped-def]
        return False


class _Cloud115DirCallbackContext:
    def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
        self.__dict__.update(kwargs)


def _record_event(events: list[tuple[str, object]], name: str, payload: object) -> None:
    events.append((name, payload))


async def _fetch_child_folders(
    events: list[tuple[str, object]],
    *,
    cookie: str,
    current_cid: int,
    offset: int,
    page: int,
):  # type: ignore[no-untyped-def]
    _record_event(
        events,
        "fetch-child-folders",
        {
            "cookie": cookie,
            "current_cid": current_cid,
            "offset": offset,
            "page": page,
        },
    )
    return [SimpleNamespace(file_id=42, name="电影")], 1


async def _stale_answer_callback(*_args, **_kwargs):
    raise AssertionError("不应命中 stale cloud115.service.tg_answer_callback")


async def _stale_clear_keyboard(*_args, **_kwargs):
    raise AssertionError("不应命中 stale cloud115.service.tg_clear_keyboard")


async def _stale_edit_message_kb(*_args, **_kwargs):
    raise AssertionError("不应命中 stale cloud115.service.tg_edit_message_kb")


async def _stale_send_message(*_args, **_kwargs):
    raise AssertionError("不应命中 stale cloud115.service.tg_send_message")


async def _answer_callback(events: list[tuple[str, object]], *args):  # type: ignore[no-untyped-def]
    _record_event(events, "answer", args)
    return None


async def _clear_keyboard(events: list[tuple[str, object]], *args):  # type: ignore[no-untyped-def]
    _record_event(events, "clear", args)
    return None


async def _edit_message_kb(
    events: list[tuple[str, object]],
    chat_id: int,
    message_id: int,
    text: str,
    *,
    reply_markup=None,
):  # type: ignore[no-untyped-def]
    _record_event(
        events,
        "edit",
        {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "reply_markup": reply_markup,
        },
    )
    return None


async def _send_message(
    events: list[tuple[str, object]],
    chat_id: int,
    text: str,
    *,
    reply_markup=None,
):  # type: ignore[no-untyped-def]
    _record_event(events, "send", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup})
    return None


def _build_package_modules(dir_browser: ModuleType) -> dict[str, ModuleType]:
    return {
        "core": _make_package("core"),
        "tg_bot": _make_package("tg_bot"),
        "tg_bot.common": _make_package("tg_bot.common"),
        "tg_bot.callbacks": _make_package("tg_bot.callbacks"),
        "tg_bot.features": _make_package("tg_bot.features"),
        "tg_bot.features.cloud115": _make_package("tg_bot.features.cloud115"),
        "ports": _make_package("ports"),
        "tg_bot.features.cloud115.dir_browser": dir_browser,
    }


def _build_support_modules(
    events: list[tuple[str, object]],
    session_manager: _FakeSessionManager,
) -> dict[str, ModuleType]:
    return {
        "core.logging": _make_module(
            "core.logging",
            get_biz_logger=lambda _name: SimpleNamespace(
                warn_once=lambda *args, **kwargs: None,
            ),
        ),
        "tg_bot.common.callback_guard": _make_module(
            "tg_bot.common.callback_guard",
            CALLBACK_GUARD=SimpleNamespace(guard=lambda *args, **kwargs: _Guard()),
        ),
        "tg_bot.common.session_manager": _make_module(
            "tg_bot.common.session_manager",
            SESSION_MANAGER=session_manager,
        ),
        "tg_bot.callbacks.prefixes": _make_module(
            "tg_bot.callbacks.prefixes",
            CBPrefix=SimpleNamespace(C115_DIR="live-dir:"),
        ),
        "tg_bot.features.cloud115.browser_flow": _make_module(
            "tg_bot.features.cloud115.browser_flow",
            build_path_text=lambda stack: " / ".join(
                str((item or {}).get("name") or "").strip()
                for item in stack
                if str((item or {}).get("name") or "").strip()
            ),
            cache_visible_folder_names=lambda meta, folders: meta.setdefault(
                "name_map",
                {
                    str(getattr(folder, "file_id", 0)): str(getattr(folder, "name", "") or "")
                    for folder in folders
                },
            ),
            fetch_child_folders=partial(_fetch_child_folders, events),
        ),
        "tg_bot.features.cloud115.flow_types": _make_module(
            "tg_bot.features.cloud115.flow_types",
            Cloud115DirCallbackContext=_Cloud115DirCallbackContext,
        ),
    }


def _build_live_modules(events: list[tuple[str, object]]) -> tuple[dict[str, ModuleType], ModuleType, ModuleType]:
    stale_service = _make_module(
        "stale_service",
        tg_answer_callback=_stale_answer_callback,
        tg_clear_keyboard=_stale_clear_keyboard,
        tg_edit_message_kb=_stale_edit_message_kb,
        tg_send_message=_stale_send_message,
    )
    tg_bot_api = _make_module(
        "ports.tg_bot_api",
        tg_answer_callback=partial(_answer_callback, events),
        tg_clear_keyboard=partial(_clear_keyboard, events),
        tg_edit_message_kb=partial(_edit_message_kb, events),
        tg_send_message=partial(_send_message, events),
    )
    modules = {
        "tg_bot.features.cloud115.service": _make_module("tg_bot.features.cloud115.service"),
        "tg_bot.features.cloud115.persistence": _make_module(
            "tg_bot.features.cloud115.persistence",
            current_cloud115_cookie=lambda: "cookie-live",
            _current_dir_label=lambda: "当前目录-v2",
            persist_cloud115_dir_async=_stale_send_message,
        ),
        "tg_bot.common.menu": _make_module(
            "tg_bot.common.menu",
            _send_lixian_menu=_stale_send_message,
        ),
        "ports.tg_bot_api": tg_bot_api,
    }
    return modules, stale_service, tg_bot_api


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _load_dir_browser_with_live_tg_api(monkeypatch) -> tuple[ModuleType, _FakeSessionManager, list[tuple[str, object]], ModuleType]:
    events: list[tuple[str, object]] = []
    session_manager = _FakeSessionManager()
    dir_browser = _make_feature_module("tg_bot.features.cloud115.dir_browser")
    package_modules = _build_package_modules(dir_browser)
    support_modules = _build_support_modules(events, session_manager)
    live_modules, stale_service, tg_bot_api = _build_live_modules(events)
    _install_modules(monkeypatch, {**package_modules, **support_modules, **live_modules})
    package_modules["tg_bot.features.cloud115"].service = stale_service

    exec(compile(DIR_BROWSER_PATH.read_text(encoding="utf-8"), str(DIR_BROWSER_PATH), "exec"), dir_browser.__dict__)
    return dir_browser, session_manager, events, tg_bot_api


def test_cloud115_dir_browser_uses_direct_live_tg_api_module(monkeypatch) -> None:
    dir_browser, session_manager, events, tg_bot_api = _load_dir_browser_with_live_tg_api(monkeypatch)

    session_manager.items[("115dir", "token-dir")] = _FakeItem({"stack": [{"cid": 0, "name": "根目录"}], "name_map": {}, "offset": 0, "page": 20})

    asyncio.run(dir_browser._render_dir_browser(chat_id=11, user_id=22, message_id=33, token="token-dir"))
    asyncio.run(dir_browser._start_dir_browser(44, 55, edit_message_id=None))
    asyncio.run(
        dir_browser._process_115dir_callback(
            {
                "id": "qid-1",
                "data": "live-dir:noop:token-dir",
                "message": {"chat": {"id": 66}, "message_id": 77},
                "from": {"id": 88},
            }
        )
    )

    assert session_manager.require_calls[0]["answer_cb"] is tg_bot_api.tg_answer_callback
    assert session_manager.require_calls[0]["clear_keyboard"] is tg_bot_api.tg_clear_keyboard
    assert any(event == "edit" and payload["chat_id"] == 11 and payload["message_id"] == 33 for event, payload in events)
    assert any(event == "send" and payload["chat_id"] == 44 for event, payload in events)
    assert ("answer", ("qid-1", "未知操作")) in events


def test_cloud115_dir_browser_source_uses_direct_tg_api_module() -> None:
    source = DIR_BROWSER_PATH.read_text(encoding="utf-8")

    assert 'import_module("ports.tg_bot_api")' in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert 'import_module("tg_bot.common.menu")' in source
    assert "core.tg_answer_callback" not in source
    assert "core.tg_clear_keyboard" not in source
    assert "core.tg_edit_message_kb" not in source
    assert "core.tg_send_message" not in source

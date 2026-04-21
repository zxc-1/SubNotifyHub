from __future__ import annotations

import asyncio
from functools import partial
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
DIR_BROWSER_PATH = ROOT / "tg_bot/features/cloud115/dir_browser.py"
OFFDIR_PICKER_PATH = ROOT / "tg_bot/features/cloud115/offdir_picker.py"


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

    def get_item(self, scope: str, token: str, *, touch: bool = False):  # type: ignore[no-untyped-def]
        return self.items.get((scope, token))


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


def _make_feature_module(name: str, path: Path) -> ModuleType:
    module = ModuleType(name)
    module.__file__ = str(path)
    module.__package__ = "tg_bot.features.cloud115"
    return module


class _Guard:
    async def __aenter__(self) -> bool:
        return True

    async def __aexit__(self, exc_type, exc, tb) -> bool:  # type: ignore[no-untyped-def]
        return False


def _record_event(events: list[tuple[str, object]], name: str, payload: object) -> None:
    events.append((name, payload))


def _unexpected_get_settings():
    raise AssertionError("不应命中 live cloud115.service.get_settings")


def _unexpected_current_dir_label():
    raise AssertionError("不应命中 live cloud115.service._current_dir_label")


async def _unexpected_persist_dir(*_args, **_kwargs):
    raise AssertionError("不应命中 live cloud115.service.persist_cloud115_dir_async")


async def _noop_answer_callback(events: list[tuple[str, object]], *args, **kwargs):  # type: ignore[no-untyped-def]
    _record_event(events, "answer-callback", {"args": args, "kwargs": kwargs})
    return None


async def _tg_edit_message_kb(
    events: list[tuple[str, object]],
    chat_id: int,
    message_id: int,
    text: str,
    *,
    reply_markup=None,
):  # type: ignore[no-untyped-def]
    _record_event(
        events,
        "edit-message-kb",
        {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "reply_markup": reply_markup,
        },
    )
    return None


async def _tg_send_message(
    events: list[tuple[str, object]],
    chat_id: int,
    text: str,
    *,
    reply_markup=None,
):  # type: ignore[no-untyped-def]
    _record_event(
        events,
        "send-message",
        {"chat_id": chat_id, "text": text, "reply_markup": reply_markup},
    )
    return None


async def _tg_clear_keyboard(events: list[tuple[str, object]], *args, **kwargs):  # type: ignore[no-untyped-def]
    _record_event(events, "clear-keyboard", {"args": args, "kwargs": kwargs})
    return None


async def _tg_send_message_ret(events: list[tuple[str, object]], *args, **kwargs):  # type: ignore[no-untyped-def]
    _record_event(events, "send-message-ret", {"args": args, "kwargs": kwargs})
    return None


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
    return [SimpleNamespace(file_id=123, name="电影")], 1


def _current_cloud115_cookie(events: list[tuple[str, object]]) -> str:
    _record_event(events, "current-cookie", "cookie-live")
    return "cookie-live"


def _current_dir_label(events: list[tuple[str, object]]) -> str:
    _record_event(events, "current-dir-label", "当前目录-v2")
    return "当前目录-v2"


async def _persist_cloud115_dir_async(
    events: list[tuple[str, object]],
    dir_cid: str,
    dir_name=None,
):  # type: ignore[no-untyped-def]
    _record_event(events, "persist-dir", {"dir_cid": dir_cid, "dir_name": dir_name})
    return True


def _build_package_modules(dir_browser: ModuleType, offdir_picker: ModuleType) -> dict[str, ModuleType]:
    return {
        "core": _make_package("core"),
        "integrations": _make_package("integrations"),
        "integrations.cloud115": _make_package("integrations.cloud115"),
        "tg_bot": _make_package("tg_bot"),
        "tg_bot.common": _make_package("tg_bot.common"),
        "tg_bot.callbacks": _make_package("tg_bot.callbacks"),
        "tg_bot.features": _make_package("tg_bot.features"),
        "tg_bot.features.cloud115": _make_package("tg_bot.features.cloud115"),
        "ports": _make_package("ports"),
        "tg_bot.features.cloud115.dir_browser": dir_browser,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
    }


def _build_common_modules(
    events: list[tuple[str, object]],
    session_manager: _FakeSessionManager,
) -> dict[str, ModuleType]:
    return {
        "core.logging": _make_module(
            "core.logging",
            get_biz_logger=lambda _name: SimpleNamespace(
                warn_once=lambda *args, **kwargs: None,
                detail=lambda *args, **kwargs: None,
                ok=lambda *args, **kwargs: None,
            ),
        ),
        "integrations.cloud115.extract": _make_module(
            "integrations.cloud115.extract",
            _offline_key=lambda url: url,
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
            CBPrefix=SimpleNamespace(C115_DIR="live-dir:", C115_OFFDIR="live-offdir:"),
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
            Cloud115DirCallbackContext=type("Cloud115DirCallbackContext", (), {}),
            Cloud115OffdirContext=type("Cloud115OffdirContext", (), {}),
        ),
    }


def _build_service_and_persistence_modules(events: list[tuple[str, object]]) -> dict[str, ModuleType]:
    noop_answer_callback = partial(_noop_answer_callback, events)
    tg_edit_message_kb = partial(_tg_edit_message_kb, events)
    tg_send_message = partial(_tg_send_message, events)
    tg_clear_keyboard = partial(_tg_clear_keyboard, events)
    tg_send_message_ret = partial(_tg_send_message_ret, events)
    return {
        "tg_bot.features.cloud115.service": _make_module(
            "tg_bot.features.cloud115.service",
            _DIR_CB_PREFIX="live-dir:",
            _OFFDIR_CB_PREFIX="live-offdir:",
            _OFFDIR_SCOPE="live-offdir-scope",
            get_settings=_unexpected_get_settings,
            _current_dir_label=_unexpected_current_dir_label,
            persist_cloud115_dir_async=_unexpected_persist_dir,
            tg_answer_callback=noop_answer_callback,
            tg_edit_message_kb=tg_edit_message_kb,
            tg_send_message=tg_send_message,
            tg_clear_keyboard=tg_clear_keyboard,
            tg_edit_message_clear_kb=tg_edit_message_kb,
            tg_send_message_ret=tg_send_message_ret,
        ),
        "tg_bot.features.cloud115.persistence": _make_module(
            "tg_bot.features.cloud115.persistence",
            current_cloud115_cookie=partial(_current_cloud115_cookie, events),
            _current_dir_label=partial(_current_dir_label, events),
            persist_cloud115_dir_async=partial(_persist_cloud115_dir_async, events),
        ),
        "tg_bot.common.menu": _make_module(
            "tg_bot.common.menu",
            _send_lixian_menu=noop_answer_callback,
        ),
        "ports.tg_bot_api": _make_module(
            "ports.tg_bot_api",
            tg_answer_callback=noop_answer_callback,
            tg_edit_message_kb=tg_edit_message_kb,
            tg_send_message=tg_send_message,
            tg_clear_keyboard=tg_clear_keyboard,
            tg_send_message_ret=tg_send_message_ret,
        ),
    }


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _attach_stale_aliases(cloud115_pkg: ModuleType) -> None:
    cloud115_pkg.service = _make_module(
        "stale_service",
        _DIR_CB_PREFIX="stale-dir:",
        _OFFDIR_CB_PREFIX="stale-offdir:",
    )
    cloud115_pkg.persistence = ModuleType("stale_persistence_alias")


def _load_dir_browser_and_offdir_picker_with_live_persistence(
    monkeypatch,
) -> tuple[ModuleType, ModuleType, list[tuple[str, object]], _FakeSessionManager]:
    events: list[tuple[str, object]] = []
    session_manager = _FakeSessionManager()
    dir_browser = _make_feature_module("tg_bot.features.cloud115.dir_browser", DIR_BROWSER_PATH)
    offdir_picker = _make_feature_module("tg_bot.features.cloud115.offdir_picker", OFFDIR_PICKER_PATH)
    modules = _build_package_modules(dir_browser, offdir_picker)
    modules.update(_build_common_modules(events, session_manager))
    modules.update(_build_service_and_persistence_modules(events))
    _install_modules(monkeypatch, modules)
    _attach_stale_aliases(modules["tg_bot.features.cloud115"])
    exec(compile(DIR_BROWSER_PATH.read_text(encoding="utf-8"), str(DIR_BROWSER_PATH), "exec"), dir_browser.__dict__)
    exec(compile(OFFDIR_PICKER_PATH.read_text(encoding="utf-8"), str(OFFDIR_PICKER_PATH), "exec"), offdir_picker.__dict__)
    return dir_browser, offdir_picker, events, session_manager


def test_dir_browser_and_offdir_picker_use_live_persistence_submodule(monkeypatch) -> None:
    dir_browser, offdir_picker, events, session_manager = _load_dir_browser_and_offdir_picker_with_live_persistence(monkeypatch)

    session_manager.items[("115dir", "token-dir")] = _FakeItem({"stack": [{"cid": 0, "name": "根目录"}], "name_map": {}, "offset": 0, "page": 20})
    session_manager.items[("live-offdir-scope", "token-offdir")] = _FakeItem(
        {"urls": ["u1"], "stack": [{"cid": 0, "name": "根目录"}], "name_map": {}, "offset": 0, "page": 20}
    )

    assert "默认：当前目录-v2" in dir_browser._build_dir_head(stack=[{"cid": 0, "name": "根目录"}], offset=0, page=20)

    asyncio.run(dir_browser._render_dir_browser(chat_id=11, user_id=22, message_id=33, token="token-dir"))
    asyncio.run(offdir_picker._render_offdir_browser(chat_id=44, user_id=55, edit_message_id=66, token="token-offdir"))

    async def _render_dir_browser_v2(chat_id: int, user_id: int, message_id: int, token: str):  # type: ignore[no-untyped-def]
        events.append(
            (
                "render-dir-browser",
                {
                    "chat_id": chat_id,
                    "user_id": user_id,
                    "message_id": message_id,
                    "token": token,
                },
            )
        )
        return None

    monkeypatch.setattr(dir_browser, "_render_dir_browser", _render_dir_browser_v2)

    ctx = SimpleNamespace(chat_id=77, user_id=88, message_id=99, qid="qid-1")
    asyncio.run(dir_browser._handle_dir_default(ctx, "token-dir"))
    asyncio.run(
        dir_browser._handle_dir_pick(
            ctx,
            "token-dir",
            {"stack": [{"cid": 0, "name": "根目录"}, {"cid": 123, "name": "电影"}]},
        )
    )

    assert ("current-dir-label", "当前目录-v2") in events
    assert (
        "fetch-child-folders",
        {"cookie": "cookie-live", "current_cid": 0, "offset": 0, "page": 20},
    ) in events
    assert ("persist-dir", {"dir_cid": "0", "dir_name": None}) in events
    assert ("persist-dir", {"dir_cid": "123", "dir_name": "根目录 / 电影"}) in events


def test_dir_browser_and_offdir_picker_sources_use_direct_persistence_helpers() -> None:
    dir_browser_source = DIR_BROWSER_PATH.read_text(encoding="utf-8")
    offdir_picker_source = OFFDIR_PICKER_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.persistence")' in dir_browser_source
    assert 'import_module("tg_bot.features.cloud115.persistence")' in offdir_picker_source
    assert "core.get_settings()" not in dir_browser_source
    assert "core.get_settings()" not in offdir_picker_source
    assert "core.persist_cloud115_dir_async(" not in dir_browser_source
    assert "core._current_dir_label()" not in dir_browser_source
    assert "_persistence_module().current_cloud115_cookie()" in dir_browser_source
    assert "_persistence_module().current_cloud115_cookie()" in offdir_picker_source

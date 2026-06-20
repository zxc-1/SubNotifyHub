from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/offline_submit_dedup.py"


class _Biz:
    def detail(self, *_args, **_kwargs) -> None:
        return None

    def warn(self, *_args, **_kwargs) -> None:
        return None


class _TgOutMessage:
    def __init__(self, text: str = "", reply_markup=None) -> None:
        self.text = text
        self.reply_markup = reply_markup

    @staticmethod
    def plain(text: str):
        return _TgOutMessage(text=text)


def _load_offline_submit_dedup_with_fake_storage_modules(monkeypatch) -> ModuleType:
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_common_pkg = ModuleType("tg_bot.common")
    tg_bot_common_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_storage_pkg = ModuleType("tg_bot.storage")
    tg_bot_storage_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_storage_tables_pkg = ModuleType("tg_bot.storage.tables")
    tg_bot_storage_tables_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_features_pkg = ModuleType("tg_bot.features")
    tg_bot_features_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: _Biz()

    outmsg_module = ModuleType("tg_bot.common.outmsg")
    outmsg_module.TgOutMessage = _TgOutMessage

    offline_module = ModuleType("tg_bot.storage.tables.offline")
    for name in [
        "cleanup_pending_offline_dup",
        "create_pending_offline_dup",
        "init_db",
        "offline_dedup_filter_new",
        "offline_dedup_purge",
        "offline_seen_bump",
    ]:
        setattr(offline_module, name, lambda *_args, **_kwargs: None)

    extract_module = ModuleType("tg_bot.features.cloud115.extract")
    extract_module._offline_key = lambda url: f"k:{url}"
    extract_module._offline_title_and_brief = lambda url: (f"title:{url}", f"brief:{url}")

    templates_module = ModuleType("tg_bot.features.cloud115.templates")
    templates_module._copy_link_kb = lambda url, chat_id, user_id: {"inline_keyboard": [[{"text": "copy", "callback_data": url}]]}
    templates_module._render_magnet_receipt_card = lambda **kwargs: kwargs.get("top1", "")

    module = ModuleType("tg_bot.features.cloud115.offline_submit_dedup")
    module.__file__ = str(MODULE_PATH)
    module.__package__ = "tg_bot.features.cloud115"

    modules = {
        "core": core_pkg,
        "core.logging": logging_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": tg_bot_common_pkg,
        "tg_bot.common.outmsg": outmsg_module,
        "tg_bot.storage": tg_bot_storage_pkg,
        "tg_bot.storage.tables": tg_bot_storage_tables_pkg,
        "tg_bot.storage.tables.offline": offline_module,
        "tg_bot.features": tg_bot_features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.extract": extract_module,
        "tg_bot.features.cloud115.templates": templates_module,
        "tg_bot.features.cloud115.offline_submit_dedup": module,
    }

    for name, value in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, value)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), module.__dict__)
    return module


def test_offline_submit_dedup_persistent_flow_uses_direct_storage_submodule(monkeypatch) -> None:
    module = _load_offline_submit_dedup_with_fake_storage_modules(monkeypatch)
    seen: list[str] = []
    sys_modules = __import__("sys").modules

    def _stale_init_db() -> None:
        seen.append("stale-init")

    def _stale_cleanup_pending_offline_dup(*, max_age_seconds: int = 1800) -> int:
        seen.append("stale-cleanup")
        return 0

    def _stale_offline_seen_bump(keys: list[str], *, now: float) -> list[int]:
        seen.append("stale-bump")
        return [1] * len(keys)

    def _stale_create_pending_offline_dup(**_kwargs) -> str:
        seen.append("stale-create")
        return "stale-token"

    def _live_init_db() -> None:
        seen.append("live-init")

    def _live_cleanup_pending_offline_dup(*, max_age_seconds: int = 1800) -> int:
        seen.append(f"live-cleanup:{max_age_seconds}")
        return 0

    def _live_offline_seen_bump(keys: list[str], *, now: float) -> list[int]:
        seen.append(f"live-bump:{len(keys)}")
        return [1, 3]

    def _live_create_pending_offline_dup(*, chat_id: int, user_id: int, url: str, key: str, cnt: int, wp_path_id=None) -> str:
        seen.append(f"live-create:{chat_id}:{user_id}:{cnt}:{key}")
        return "live-token"

    storage_pkg = sys_modules["tg_bot.storage"]
    offline_module = sys_modules["tg_bot.storage.tables.offline"]
    storage_pkg.init_db = _stale_init_db
    storage_pkg.cleanup_pending_offline_dup = _stale_cleanup_pending_offline_dup
    storage_pkg.offline_seen_bump = _stale_offline_seen_bump
    storage_pkg.create_pending_offline_dup = _stale_create_pending_offline_dup
    offline_module.init_db = _live_init_db
    offline_module.cleanup_pending_offline_dup = _live_cleanup_pending_offline_dup
    offline_module.offline_seen_bump = _live_offline_seen_bump
    offline_module.create_pending_offline_dup = _live_create_pending_offline_dup

    filtered, skipped, events, prompt_infos = asyncio.run(
        module._apply_persistent_dedup(
            urls=["magnet:?xt=urn:btih:aaa", "magnet:?xt=urn:btih:bbb"],
            chat_id=10,
            user_id=20,
            dup_cb_prefix="dup:",
            wp_path_id_override=99,
        )
    )

    assert seen == [
        "live-init",
        "live-cleanup:1800",
        "live-bump:2",
        "live-create:10:20:3:k:magnet:?xt=urn:btih:bbb",
    ]
    assert filtered == ["magnet:?xt=urn:btih:aaa"]
    assert skipped == []
    assert events[0]["pre"] == "submit"
    assert events[1]["pre"] == "prompt"
    assert prompt_infos[0]["token"] == "live-token"


def test_offline_submit_dedup_window_flow_uses_direct_storage_submodule(monkeypatch) -> None:
    module = _load_offline_submit_dedup_with_fake_storage_modules(monkeypatch)
    seen: list[str] = []
    sys_modules = __import__("sys").modules

    def _stale_init_db() -> None:
        seen.append("stale-init")

    def _stale_offline_dedup_purge(*, now: float, ttl_seconds: float) -> None:
        seen.append("stale-purge")

    def _stale_offline_dedup_filter_new(keys: list[str], *, now: float, ttl_seconds: float) -> list[bool]:
        seen.append("stale-filter")
        return [True] * len(keys)

    def _live_init_db() -> None:
        seen.append("live-init")

    def _live_offline_dedup_purge(*, now: float, ttl_seconds: float) -> None:
        seen.append(f"live-purge:{int(ttl_seconds)}")

    def _live_offline_dedup_filter_new(keys: list[str], *, now: float, ttl_seconds: float) -> list[bool]:
        seen.append(f"live-filter:{len(keys)}:{int(ttl_seconds)}")
        return [True, False]

    storage_pkg = sys_modules["tg_bot.storage"]
    offline_module = sys_modules["tg_bot.storage.tables.offline"]
    storage_pkg.init_db = _stale_init_db
    storage_pkg.offline_dedup_purge = _stale_offline_dedup_purge
    storage_pkg.offline_dedup_filter_new = _stale_offline_dedup_filter_new
    offline_module.init_db = _live_init_db
    offline_module.offline_dedup_purge = _live_offline_dedup_purge
    offline_module.offline_dedup_filter_new = _live_offline_dedup_filter_new

    filtered, skipped, events = asyncio.run(
        module._apply_window_dedup(
            urls=["magnet:?xt=urn:btih:aaa", "magnet:?xt=urn:btih:bbb"],
            dup_window_min=5,
        )
    )

    assert seen == ["live-init", "live-purge:300", "live-filter:2:300"]
    assert filtered == ["magnet:?xt=urn:btih:aaa"]
    assert skipped == ["magnet:?xt=urn:btih:bbb"]
    assert [event["pre"] for event in events] == ["submit", "skip"]


def test_offline_submit_dedup_source_does_not_keep_storage_package_root_import_block() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.storage import (" not in source


def test_real_offline_storage_submodule_exposes_init_db_for_direct_dedup() -> None:
    from tg_bot.storage.tables import offline

    assert callable(getattr(offline, "init_db", None))

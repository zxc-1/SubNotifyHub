from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/share/resolve_no_tmdb.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_share_resolve_no_tmdb_uses_direct_canonical_modules(monkeypatch: pytest.MonkeyPatch) -> None:
    sys_modules = __import__("sys").modules
    seen: list[str] = []
    sent: list[tuple[str, object]] = []

    tg_bot_pkg = _make_package("tg_bot")
    common_pkg = _make_package("tg_bot.common")
    features_pkg = _make_package("tg_bot.features")
    share_pkg = _make_package("tg_bot.features.share")
    storage_pkg = _make_package("tg_bot.storage")
    storage_tables_pkg = _make_package("tg_bot.storage.tables")
    ports_pkg = _make_package("ports")
    core_pkg = _make_package("core")
    integrations_pkg = _make_package("integrations")

    module = ModuleType("tg_bot.features.share.resolve_no_tmdb")
    module.__file__ = str(MODULE_PATH)
    module.__package__ = "tg_bot.features.share"

    stale_service = ModuleType("tg_bot.features.share.service")

    async def _stale_async(*_args, **_kwargs):
        raise AssertionError("不应再命中 share.service facade")

    def _stale_sync(*_args, **_kwargs):
        raise AssertionError("不应再命中 share.service facade")

    stale_service.TgOutMessage = type("StaleTgOutMessage", (), {})
    stale_service.tg_edit_message_kb = _stale_async
    stale_service.tg_send_message = _stale_async
    stale_service.tg_send_message_ret = _stale_async
    stale_service._format_candidate_line = _stale_sync
    stale_service._build_pick_keyboard = _stale_sync
    stale_service._to_int = _stale_sync
    stale_service.handle_share_link = _stale_async
    stale_service.upsert_mapping = _stale_sync

    core_logging = ModuleType("core.logging")

    class _Biz:
        def warn_once(self, *_args, **_kwargs) -> None:
            return None

        def info(self, *_args, **_kwargs) -> None:
            return None

        def detail(self, *_args, **_kwargs) -> None:
            return None

        def fail(self, *_args, **_kwargs) -> None:
            return None

    core_logging.get_biz_logger = lambda _name: _Biz()

    core_singleflight = ModuleType("core.singleflight")
    core_singleflight.SINGLEFLIGHT = object()

    core_suppress = ModuleType("core.suppress")
    core_suppress.safe_hash8 = lambda value: f"hash:{value}"

    integrations_share115 = ModuleType("integrations.share115")
    integrations_share115.build_share_url = lambda *_args, **_kwargs: "https://resolved"
    integrations_share115.pick_share_host_from_url = lambda _url: "115.com"

    outmsg_module = ModuleType("tg_bot.common.outmsg")

    class TgOutMessage:
        def __init__(self, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
            seen.append(f"live-outmsg:{text}")
            self.text = text
            self.reply_markup = reply_markup

    outmsg_module.TgOutMessage = TgOutMessage

    pick_ui_module = ModuleType("tg_bot.common.pick_ui")
    pick_ui_module.CB_PREFIX = "tgp:"
    pick_ui_module.format_candidate_line = lambda idx, candidate: seen.append(f"live-format:{idx}") or (f"{idx + 1}. {candidate.get('title')}")
    pick_ui_module.build_pick_keyboard = lambda token, candidates: seen.append(f"live-kb:{token}:{len(candidates)}") or {
        "inline_keyboard": [[{"text": str(token), "callback_data": f"tgp:{token}:0"}]]
    }

    share_format_module = ModuleType("tg_bot.features.share.share_format")
    share_format_module._to_int = lambda value, default=0: seen.append(f"live-to-int:{value}") or (int(value) if value is not None else default)

    share_map_module = ModuleType("tg_bot.storage.tables.share_map")
    share_map_module.upsert_mapping = lambda **kwargs: seen.append(f"live-upsert:{kwargs['share_code']}") or kwargs

    share_usecase_module = ModuleType("tg_bot.features.share.share_usecase")

    async def _live_handle_share_link(*args, **kwargs):
        seen.append(f"live-handle:{kwargs.get('media_type')}")
        return TgOutMessage("订阅成功", reply_markup={"inline_keyboard": [[{"text": "原按钮", "callback_data": "orig"}]]})

    share_usecase_module.handle_share_link = _live_handle_share_link

    tg_api_module = ModuleType("ports.tg_bot_api")

    async def _live_edit(chat_id: int, message_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        seen.append(f"live-edit:{chat_id}:{message_id}")
        sent.append(("edit", (chat_id, message_id, text, reply_markup)))

    async def _live_send(chat_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        seen.append(f"live-send:{chat_id}")
        sent.append(("send", (chat_id, text, reply_markup)))

    async def _live_send_ret(chat_id: int, text: str, reply_markup=None) -> int:  # type: ignore[no-untyped-def]
        seen.append(f"live-send-ret:{chat_id}")
        sent.append(("send-ret", (chat_id, text, reply_markup)))
        return 99

    tg_api_module.tg_edit_message_kb = _live_edit
    tg_api_module.tg_send_message = _live_send
    tg_api_module.tg_send_message_ret = _live_send_ret

    resolve_tmdb_module = ModuleType("tg_bot.features.share.resolve_tmdb")

    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.common.outmsg": outmsg_module,
        "tg_bot.common.pick_ui": pick_ui_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.share": share_pkg,
        "tg_bot.features.share.resolve_no_tmdb": module,
        "tg_bot.features.share.service": stale_service,
        "tg_bot.features.share.share_format": share_format_module,
        "tg_bot.features.share.share_usecase": share_usecase_module,
        "tg_bot.features.share.resolve_tmdb": resolve_tmdb_module,
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.tables": storage_tables_pkg,
        "tg_bot.storage.tables.share_map": share_map_module,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_api_module,
        "core": core_pkg,
        "core.logging": core_logging,
        "core.singleflight": core_singleflight,
        "core.suppress": core_suppress,
        "integrations": integrations_pkg,
        "integrations.share115": integrations_share115,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    share_pkg.service = stale_service

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), module.__dict__)

    async def _fake_to_thread(func, *args, **kwargs):  # type: ignore[no-untyped-def]
        return func(*args, **kwargs)

    monkeypatch.setattr(module.asyncio, "to_thread", _fake_to_thread)

    asyncio.run(module._emit_share_message(chat_id=1, processing_id=11, msg=TgOutMessage("直连消息"), final=False))
    weak_emitted = asyncio.run(
        module._emit_weak_confirmation_if_needed(
            chat_id=2,
            processing_id=22,
            res={
                "from": "auto",
                "auto_strength": "weak",
                "decision": "need_pick",
                "weak_pick_token": "wk",
                "weak_candidates": [{"title": "弱匹配候选", "tmdb_id": 101}],
            },
        )
    )
    asyncio.run(
        module._mark_weak_mapping(
            share_code="sc001",
            receive_code="rc",
            tmdb_id=101,
            media_type="movie",
            title="弱匹配候选",
            year=2024,
            season=1,
            confidence=0.61,
            evidence_title="提示标题",
            evidence_year=2024,
            file_sig="sig",
        )
    )
    auto_picked = asyncio.run(
        module._try_auto_subscribe_need_pick_single(
            chat_id=3,
            processing_id=33,
            share_url="https://115.com/s/demo?password=abcd",
            res={
                "season": 2,
                "share_code": "sc002",
                "receive_code": "abcd",
                "title": "提示标题",
                "year": "2025",
                "media_type": "tv",
            },
            token="pick",
            candidates=[{"tmdb_id": 202, "media_type": "tv", "title": "唯一候选", "year": "2024", "score": 0.88}],
        )
    )
    prompt, keyboard = module._build_need_pick_prompt(
        "pick",
        [
            {"tmdb_id": 301, "title": "候选一", "year": 2023, "media_type": "movie", "coverage": 0.3, "score": 0.4},
            {"tmdb_id": 302, "title": "候选二", "year": 2024, "media_type": "movie", "coverage": 0.2, "score": 0.3},
        ],
        {"filename": "Demo.mkv", "title": "Demo", "year": 2024},
    )

    assert weak_emitted is True
    assert auto_picked is True
    assert "stale" not in " ".join(seen)
    assert "live-edit:1:11" in seen
    assert "live-format:0" in seen
    assert "live-kb:wk:1" in seen
    assert "live-upsert:sc001" in seen
    assert "live-handle:tv" in seen
    assert "live-to-int:2024" in seen
    assert "live-to-int:2025" in seen
    assert "仅 1 个候选" in sent[-1][1][2]
    assert "候选一" in prompt
    assert keyboard["inline_keyboard"][0][0]["callback_data"] == "tgp:pick:0"


def test_share_resolve_no_tmdb_source_does_not_keep_service_facade_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.share.service")' not in source
    assert 'import_module("tg_bot.common.outmsg")' in source
    assert 'import_module("tg_bot.common.pick_ui")' in source
    assert 'import_module("tg_bot.features.share.share_format")' in source
    assert 'import_module("tg_bot.features.share.share_usecase")' in source
    assert 'import_module("tg_bot.storage.tables.share_map")' in source
    assert 'import_module("ports.tg_bot_api")' in source

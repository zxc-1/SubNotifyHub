from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
USECASE_PATH = ROOT / "tg_bot/features/cloud115/offline_submit_usecase.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_usecase_with_stale_dedup_alias(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    tg_bot_pkg = _make_package("tg_bot")
    tg_bot_common_pkg = _make_package("tg_bot.common")
    tg_bot_features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    core_pkg = _make_package("core")

    usecase = ModuleType("tg_bot.features.cloud115.offline_submit_usecase")
    usecase.__file__ = str(USECASE_PATH)
    usecase.__package__ = "tg_bot.features.cloud115"

    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda _name: SimpleNamespace(warn_once=lambda *_a, **_k: None)

    callbacks_prefixes = ModuleType("tg_bot.callbacks.prefixes")
    callbacks_prefixes.CBPrefix = SimpleNamespace(C115_DUP="115dup:")

    outmsg = ModuleType("tg_bot.common.outmsg")

    class _TgOutMessage:
        @staticmethod
        def plain(text: str):
            return text

    outmsg.TgOutMessage = _TgOutMessage

    stale_dedup_flow = ModuleType("stale_dedup_flow")

    async def _stale_apply_dedup(**kwargs):  # type: ignore[no-untyped-def]
        seen.append("stale-dedup")
        return SimpleNamespace(early_msgs=["stale-stop"])

    stale_dedup_flow.apply_dedup = _stale_apply_dedup

    live_dedup_flow = ModuleType("tg_bot.features.cloud115.offline_dedup_flow")

    async def _live_apply_dedup(**kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"live:{kwargs['dup_cb_prefix']}")
        return SimpleNamespace(early_msgs=["live-stop"])

    live_dedup_flow.apply_dedup = _live_apply_dedup

    flow_types = ModuleType("tg_bot.features.cloud115.flow_types")

    class _Command:
        def __init__(self, *, chat_id, urls, wp_path_id_override=None, user_id=0):  # type: ignore[no-untyped-def]
            self.chat_id = chat_id
            self.urls = urls
            self.wp_path_id_override = wp_path_id_override
            self.user_id = user_id

    flow_types.Cloud115OfflineCommand = _Command

    offline_prepare = ModuleType("tg_bot.features.cloud115.offline_prepare")
    offline_prepare.normalize_offline_urls = lambda urls: list(urls)

    async def _prepare_offline_command(_command):
        return (
            SimpleNamespace(
                label="默认目录",
                cookie="cookie",
                dup_persistent=False,
                dup_window_min=15,
                dedup_result=None,
            ),
            None,
        )

    offline_prepare.prepare_offline_command = _prepare_offline_command

    offline_receipts = ModuleType("tg_bot.features.cloud115.offline_receipts")
    offline_receipts.build_offline_receipts = lambda *_a, **_k: ["ok"]

    offline_submit_flow = ModuleType("tg_bot.features.cloud115.offline_submit_flow")
    offline_submit_flow.maybe_poll_submit_confirmation = object()
    offline_submit_flow.resolve_target_directory = object()
    offline_submit_flow.submit_filtered_urls = object()

    persistence = ModuleType("tg_bot.features.cloud115.persistence")
    persistence._current_dir_label = lambda: "当前目录"

    templates = ModuleType("tg_bot.features.cloud115.templates")
    templates._COPY_CB_PREFIX = "115copy:"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": tg_bot_common_pkg,
        "tg_bot.features": tg_bot_features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "core": core_pkg,
        "core.logging": core_logging,
        "tg_bot.callbacks.prefixes": callbacks_prefixes,
        "tg_bot.common.outmsg": outmsg,
        "tg_bot.features.cloud115.offline_dedup_flow": live_dedup_flow,
        "tg_bot.features.cloud115.flow_types": flow_types,
        "tg_bot.features.cloud115.offline_prepare": offline_prepare,
        "tg_bot.features.cloud115.offline_receipts": offline_receipts,
        "tg_bot.features.cloud115.offline_submit_flow": offline_submit_flow,
        "tg_bot.features.cloud115.persistence": persistence,
        "tg_bot.features.cloud115.templates": templates,
        "tg_bot.features.cloud115.offline_submit_usecase": usecase,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.offline_dedup_flow = stale_dedup_flow

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), usecase.__dict__)
    return usecase, seen


def test_cloud115_offline_submit_usecase_uses_direct_live_dedup_flow(monkeypatch) -> None:
    usecase, seen = _load_usecase_with_stale_dedup_alias(monkeypatch)

    result = asyncio.run(
        usecase.handle_cloud115_offline(
            1,
            ["magnet:?xt=urn:btih:demo"],
            user_id=2,
        )
    )

    assert result == ["live-stop"]
    assert seen == ["live:115dup:"]


def test_cloud115_offline_submit_usecase_source_uses_direct_dedup_flow_helper() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "from . import offline_dedup_flow" not in source
    assert 'import_module("tg_bot.features.cloud115.offline_dedup_flow")' in source

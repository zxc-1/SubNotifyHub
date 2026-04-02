from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/offline_submit_dedup.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


class _TgOutMessage:
    def __init__(self, text: str = "", reply_markup=None) -> None:
        self.text = text
        self.reply_markup = reply_markup

    @staticmethod
    def plain(text: str):
        return _TgOutMessage(text=text)


def _load_offline_submit_dedup_with_stale_flow_alias(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    core_pkg = _make_package("core")
    tg_bot_pkg = _make_package("tg_bot")
    tg_bot_common_pkg = _make_package("tg_bot.common")
    tg_bot_features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *_a, **_k: None, warn=lambda *_a, **_k: None)

    outmsg_module = ModuleType("tg_bot.common.outmsg")
    outmsg_module.TgOutMessage = _TgOutMessage

    extract_module = ModuleType("tg_bot.features.cloud115.extract")
    extract_module._offline_key = lambda url: f"k:{url}"
    extract_module._offline_title_and_brief = lambda url: (f"title:{url}", f"brief:{url}")

    templates_module = ModuleType("tg_bot.features.cloud115.templates")
    templates_module._copy_link_kb = lambda *_args, **_kwargs: {"inline_keyboard": []}
    templates_module._render_magnet_receipt_card = lambda **kwargs: kwargs.get("top1", "")

    stale_dedup_flow = ModuleType("stale_dedup_flow")

    async def _stale_apply_dedup(**_kwargs):  # type: ignore[no-untyped-def]
        seen.append("stale")
        return "stale-stop"

    stale_dedup_flow.apply_dedup = _stale_apply_dedup

    live_dedup_flow = ModuleType("tg_bot.features.cloud115.offline_dedup_flow")

    async def _live_apply_dedup(**kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"live:{kwargs['dup_cb_prefix']}:{kwargs['label']}")
        return f"live:{len(kwargs['urls'])}"

    live_dedup_flow.apply_dedup = _live_apply_dedup

    module = ModuleType("tg_bot.features.cloud115.offline_submit_dedup")
    module.__file__ = str(MODULE_PATH)
    module.__package__ = "tg_bot.features.cloud115"

    for name, value in {
        "core": core_pkg,
        "core.logging": logging_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": tg_bot_common_pkg,
        "tg_bot.common.outmsg": outmsg_module,
        "tg_bot.features": tg_bot_features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.extract": extract_module,
        "tg_bot.features.cloud115.templates": templates_module,
        "tg_bot.features.cloud115.offline_dedup_flow": live_dedup_flow,
        "tg_bot.features.cloud115.offline_submit_dedup": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    cloud115_pkg.offline_dedup_flow = stale_dedup_flow

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), module.__dict__)
    return module, seen


def test_cloud115_offline_submit_dedup_uses_live_offline_dedup_flow(monkeypatch) -> None:
    module, seen = _load_offline_submit_dedup_with_stale_flow_alias(monkeypatch)

    result = asyncio.run(
        module.apply_dedup(
            urls=["magnet:?xt=urn:btih:demo"],
            chat_id=1,
            user_id=2,
            label="默认目录",
            dup_persistent=False,
            dup_window_min=15,
            dup_cb_prefix="115dup:",
            wp_path_id_override=None,
        )
    )

    assert result == "live:1"
    assert seen == ["live:115dup::默认目录"]


def test_cloud115_offline_submit_dedup_private_impl_uses_live_offline_dedup_flow(monkeypatch) -> None:
    module, seen = _load_offline_submit_dedup_with_stale_flow_alias(monkeypatch)

    result = asyncio.run(
        module._apply_dedup_impl(
            urls=["magnet:?xt=urn:btih:private", "magnet:?xt=urn:btih:private2"],
            chat_id=10,
            user_id=20,
            label="下载目录",
            dup_persistent=True,
            dup_window_min=0,
            dup_cb_prefix="live-dup:",
            wp_path_id_override=99,
        )
    )

    assert result == "live:2"
    assert seen == ["live:live-dup::下载目录"]


def test_cloud115_offline_submit_dedup_source_uses_direct_offline_dedup_flow_helper() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from . import offline_dedup_flow" not in source
    assert 'import_module("tg_bot.features.cloud115.offline_dedup_flow")' in source
    assert "def _offline_dedup_flow_module()" in source

from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/offline_submit.py"


def _load_offline_submit_facade_with_fake_impl(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]
    facade = ModuleType("tg_bot.features.cloud115.offline_submit")
    facade.__file__ = str(MODULE_PATH)
    facade.__package__ = "tg_bot.features.cloud115"

    resp = ModuleType("tg_bot.features.cloud115.offline_submit_resp")
    resp.extract_title_from_resp = object()

    usecase = ModuleType("tg_bot.features.cloud115.offline_submit_usecase")
    usecase.COPY_CB_PREFIX = object()
    usecase.handle_cloud115_offline = object()

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offline_submit", facade)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offline_submit_resp", resp)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offline_submit_usecase", usecase)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), facade.__dict__)
    return facade, resp, usecase


def test_cloud115_offline_submit_facade_uses_live_module_exports(monkeypatch) -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .offline_submit_resp import extract_title_from_resp as _extract_title_from_resp" not in source
    assert "from .offline_submit_usecase import COPY_CB_PREFIX, handle_cloud115_offline" not in source

    facade, resp, usecase = _load_offline_submit_facade_with_fake_impl(monkeypatch)

    new_extract = object()
    new_prefix = object()
    new_handler = object()
    resp.extract_title_from_resp = new_extract
    usecase.COPY_CB_PREFIX = new_prefix
    usecase.handle_cloud115_offline = new_handler

    assert facade._extract_title_from_resp is new_extract
    assert facade.COPY_CB_PREFIX is new_prefix
    assert facade.handle_cloud115_offline is new_handler

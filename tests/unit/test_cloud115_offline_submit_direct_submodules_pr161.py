from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/offline_submit.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_offline_submit_facade_with_stale_package_aliases(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType]:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")

    stale_resp = ModuleType("stale_resp")
    stale_resp.extract_title_from_resp = "stale-extract"

    live_resp = ModuleType("tg_bot.features.cloud115.offline_submit_resp")
    live_resp.extract_title_from_resp = "live-extract"

    stale_usecase = ModuleType("stale_usecase")
    stale_usecase.COPY_CB_PREFIX = "stale-copy:"
    stale_usecase.handle_cloud115_offline = "stale-handler"

    live_usecase = ModuleType("tg_bot.features.cloud115.offline_submit_usecase")
    live_usecase.COPY_CB_PREFIX = "live-copy:"
    live_usecase.handle_cloud115_offline = "live-handler"

    facade = ModuleType("tg_bot.features.cloud115.offline_submit")
    facade.__file__ = str(MODULE_PATH)
    facade.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.offline_submit_resp": live_resp,
        "tg_bot.features.cloud115.offline_submit_usecase": live_usecase,
        "tg_bot.features.cloud115.offline_submit": facade,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.offline_submit_resp = stale_resp
    cloud115_pkg.offline_submit_usecase = stale_usecase

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), facade.__dict__)
    return facade, live_resp, live_usecase


def test_cloud115_offline_submit_facade_uses_direct_live_submodules(monkeypatch) -> None:
    facade, live_resp, live_usecase = _load_offline_submit_facade_with_stale_package_aliases(monkeypatch)

    assert facade._extract_title_from_resp == live_resp.extract_title_from_resp
    assert facade.COPY_CB_PREFIX == live_usecase.COPY_CB_PREFIX
    assert facade.handle_cloud115_offline == live_usecase.handle_cloud115_offline


def test_cloud115_offline_submit_source_uses_direct_submodule_helpers() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from . import offline_submit_resp" not in source
    assert "from . import offline_submit_usecase" not in source
    assert 'import_module("tg_bot.features.cloud115.offline_submit_resp")' in source
    assert 'import_module("tg_bot.features.cloud115.offline_submit_usecase")' in source

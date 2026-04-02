from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/mediahelp/service.py"


def _load_service_module_with_fake_package(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    mediahelp_pkg = ModuleType("tg_bot.features.mediahelp")
    mediahelp_pkg.__path__ = []  # type: ignore[attr-defined]

    handlers = ModuleType("tg_bot.features.mediahelp.handlers")
    handlers.handle_cmd_sub = object()
    handlers.send_sub_menu = object()

    ui = ModuleType("tg_bot.features.mediahelp.ui")
    ui.kb_back_to_link = object()

    service = ModuleType("tg_bot.features.mediahelp.service")
    service.__file__ = str(SERVICE_PATH)
    service.__package__ = "tg_bot.features.mediahelp"

    monkeypatch.setitem(__import__("sys").modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.mediahelp", mediahelp_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.mediahelp.handlers", handlers)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.mediahelp.ui", ui)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.mediahelp.service", service)

    source = SERVICE_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(SERVICE_PATH), "exec"), service.__dict__)
    return service, handlers, ui


def test_mediahelp_service_runtime_exports_follow_live_modules(monkeypatch) -> None:
    service, handlers, ui = _load_service_module_with_fake_package(monkeypatch)

    new_handle_cmd_sub = object()
    new_kb_back_to_link = object()

    handlers.handle_cmd_sub = new_handle_cmd_sub
    ui.kb_back_to_link = new_kb_back_to_link

    assert service.handle_cmd_sub is new_handle_cmd_sub
    assert service.kb_back_to_link is new_kb_back_to_link
    assert "handle_cmd_sub" in service.__all__
    assert "kb_back_to_link" in service.__all__

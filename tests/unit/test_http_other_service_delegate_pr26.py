from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/http_other/service.py"


def _load_http_other_service_with_fake_usecase(monkeypatch) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    http_other_pkg = ModuleType("tg_bot.features.http_other")
    http_other_pkg.__path__ = []  # type: ignore[attr-defined]

    usecase = ModuleType("tg_bot.features.http_other.http_other_usecase")
    usecase.HTTP_OTHER_CB_PREFIX = object()
    usecase.process_http_other_callback = object()
    usecase.send_http_other_summary = object()

    service = ModuleType("tg_bot.features.http_other.service")
    service.__file__ = str(SERVICE_PATH)
    service.__package__ = "tg_bot.features.http_other"

    monkeypatch.setitem(__import__("sys").modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.http_other", http_other_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.http_other.http_other_usecase", usecase)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.http_other.service", service)

    source = SERVICE_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(SERVICE_PATH), "exec"), service.__dict__)
    return service, usecase


def test_http_other_service_exports_follow_live_usecase(monkeypatch) -> None:
    service, usecase = _load_http_other_service_with_fake_usecase(monkeypatch)
    source = SERVICE_PATH.read_text(encoding="utf-8")

    new_prefix = object()
    new_process = object()
    new_summary = object()

    usecase.HTTP_OTHER_CB_PREFIX = new_prefix
    usecase.process_http_other_callback = new_process
    usecase.send_http_other_summary = new_summary

    assert "from .http_other_usecase import (" not in source
    assert service.HTTP_OTHER_CB_PREFIX is new_prefix
    assert service.process_http_other_callback is new_process
    assert service.send_http_other_summary is new_summary
    assert "HTTP_OTHER_CB_PREFIX" in service.__all__
    assert "process_http_other_callback" in service.__all__
    assert "send_http_other_summary" in service.__all__

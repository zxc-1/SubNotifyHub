from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/mediahelp/__init__.py"


class _Registry:
    def __init__(self) -> None:
        self.calls: list[tuple[object, object, str]] = []

    def add_prefix(self, prefix, handler, *, name: str) -> None:
        self.calls.append((prefix, handler, name))


def _load_mediahelp_package_with_fake_prefix_module(monkeypatch) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    mediahelp_pkg = ModuleType("tg_bot.features.mediahelp")
    mediahelp_pkg.__file__ = str(PACKAGE_PATH)
    mediahelp_pkg.__package__ = "tg_bot.features.mediahelp"
    mediahelp_pkg.__path__ = []  # type: ignore[attr-defined]

    callbacks_prefixes = ModuleType("tg_bot.callbacks.prefixes")
    callbacks_prefixes.CBPrefix = SimpleNamespace(MENU="menu:")

    monkeypatch.setitem(__import__("sys").modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.features.mediahelp", mediahelp_pkg)
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.callbacks.prefixes", callbacks_prefixes)

    source = PACKAGE_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(PACKAGE_PATH), "exec"), mediahelp_pkg.__dict__)
    return mediahelp_pkg, callbacks_prefixes


def test_mediahelp_package_register_callbacks_uses_live_menu_prefix(monkeypatch) -> None:
    package, prefixes_module = _load_mediahelp_package_with_fake_prefix_module(monkeypatch)

    new_prefix = "menu_new:"
    prefixes_module.CBPrefix = SimpleNamespace(MENU=new_prefix)

    reg = _Registry()
    package.register_callbacks(reg)

    assert reg.calls[0][0] == new_prefix
    assert reg.calls[0][2] == "menu"


def test_mediahelp_package_source_does_not_use_menu_compat_prefix_import() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.common.menu import _MENU_CB_PREFIX" not in source
    assert source.count("CBPrefix.MENU") == 1

from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/app/text_handlers.py"


def _load_text_handlers_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]

    text_handlers = ModuleType("tg_bot.app.text_handlers")
    text_handlers.__file__ = str(MODULE_PATH)
    text_handlers.__package__ = "tg_bot.app"

    router = ModuleType("tg_bot.app.router")
    router.handle_plain_text = object()
    router.handle_url_sets = object()

    handlers_share = ModuleType("tg_bot.app.handlers_share")
    handlers_share.handle_share = object()
    handlers_share.handle_share_need_tmdb = object()

    handlers_cloud115 = ModuleType("tg_bot.app.handlers_cloud115")
    handlers_cloud115.handle_cloud115_offline = object()
    handlers_cloud115.handle_cloud115_qrcode_login = object()

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.app.text_handlers": text_handlers,
        "tg_bot.app.router": router,
        "tg_bot.app.handlers_share": handlers_share,
        "tg_bot.app.handlers_cloud115": handlers_cloud115,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    source = MODULE_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(MODULE_PATH), "exec"), text_handlers.__dict__)
    return text_handlers, modules


def test_text_handlers_runtime_exports_follow_live_modules(monkeypatch) -> None:
    text_handlers, modules = _load_text_handlers_with_fake_modules(monkeypatch)

    new_handle_plain_text = object()
    new_handle_url_sets = object()
    new_handle_share = object()
    new_handle_share_need_tmdb = object()
    new_handle_cloud115_offline = object()
    new_handle_cloud115_qrcode_login = object()

    modules["tg_bot.app.router"].handle_plain_text = new_handle_plain_text
    modules["tg_bot.app.router"].handle_url_sets = new_handle_url_sets
    modules["tg_bot.app.handlers_share"].handle_share = new_handle_share
    modules["tg_bot.app.handlers_share"].handle_share_need_tmdb = new_handle_share_need_tmdb
    modules["tg_bot.app.handlers_cloud115"].handle_cloud115_offline = new_handle_cloud115_offline
    modules["tg_bot.app.handlers_cloud115"].handle_cloud115_qrcode_login = new_handle_cloud115_qrcode_login

    assert text_handlers.handle_plain_text is new_handle_plain_text
    assert text_handlers.handle_url_sets is new_handle_url_sets
    assert text_handlers.handle_share is new_handle_share
    assert text_handlers.handle_share_need_tmdb is new_handle_share_need_tmdb
    assert text_handlers.handle_cloud115_offline is new_handle_cloud115_offline
    assert text_handlers.handle_cloud115_qrcode_login is new_handle_cloud115_qrcode_login


def test_text_handlers_source_does_not_freeze_submodule_exports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from .handlers_cloud115 import handle_cloud115_offline, handle_cloud115_qrcode_login" not in source
    assert "from .handlers_share import handle_share, handle_share_need_tmdb" not in source
    assert "from .router import handle_plain_text, handle_url_sets" not in source

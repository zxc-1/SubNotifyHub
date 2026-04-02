from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/app/dispatch_callback.py"


class _FakeUpdateContext:
    def __init__(self, **kwargs) -> None:
        for key, value in kwargs.items():
            setattr(self, key, value)


class _FakeLogger:
    def step(self, *args, **kwargs) -> None:
        return None

    def warn_once(self, *args, **kwargs) -> None:
        return None

    def warn(self, *args, **kwargs) -> None:
        return None


def _load_dispatch_callback_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: _FakeLogger()

    metrics_module = ModuleType("core.metrics")
    metrics_module.metrics = SimpleNamespace(inc=lambda *args, **kwargs: None)

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace()

    callback_router_module = ModuleType("tg_bot.common.callback_router")

    async def _noop_dispatch(*args, **kwargs):
        return True

    callback_router_module.dispatch_callback = _noop_dispatch

    context_module = ModuleType("tg_bot.common.context")
    context_module.UpdateContext = _FakeUpdateContext

    auth_module = ModuleType("tg_bot.app.auth")
    auth_module._is_authorized = lambda **_kwargs: (True, {1})

    audit_module = ModuleType("tg_bot.app.dispatch_audit")
    audit_module.emit_callback_audit_logs = lambda **_kwargs: None

    callback_module = ModuleType("tg_bot.app.dispatch_callback")
    callback_module.__file__ = str(MODULE_PATH)
    callback_module.__package__ = "tg_bot.app"

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "core.metrics": metrics_module,
        "ports.settings_provider": settings_provider_module,
        "tg_bot.common.callback_router": callback_router_module,
        "tg_bot.common.context": context_module,
        "tg_bot.app.auth": auth_module,
        "tg_bot.app.dispatch_audit": audit_module,
        "tg_bot.app.dispatch_callback": callback_module,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), callback_module.__dict__)
    return callback_module, modules


def test_dispatch_callback_helpers_follow_live_modules(monkeypatch) -> None:
    callback_module, modules = _load_dispatch_callback_with_fake_modules(monkeypatch)
    seen: list[tuple[str, object]] = []

    async def _dispatch_v2(cb, routes, *, ctx):
        seen.append(("dispatch", cb.get("data")))
        seen.append(("ctx_chat", getattr(ctx, "chat_id", None)))
        return True

    def _audit_v2(**kwargs):
        seen.append(("audit", kwargs.get("matched_route")))

    modules["tg_bot.app.auth"]._is_authorized = lambda **kwargs: (seen.append(("auth", kwargs["user_id"])) or True, {kwargs["user_id"]})
    modules["tg_bot.common.callback_router"].dispatch_callback = _dispatch_v2
    modules["tg_bot.app.dispatch_audit"].emit_callback_audit_logs = _audit_v2

    assert callback_module.authorize_callback_user(user_id=77, chat_type="private", chat_id=99) == (True, {77})
    seen.clear()

    route = SimpleNamespace(match=lambda data: data.startswith("job:"), name="job-route")
    update = {
        "update_id": 7,
        "callback_query": {
            "id": "cb-1",
            "data": "job:run",
            "message": {"message_id": 3, "chat": {"id": 99, "type": "private"}},
            "from": {"id": 77},
        },
    }

    asyncio.run(
        callback_module.process_callback_update(
            update=update,
            ctx=_FakeUpdateContext(update_id="7", settings=SimpleNamespace()),
            get_cb_routes=lambda: [route],
        )
    )

    assert seen == [
        ("auth", 77),
        ("audit", "job-route"),
        ("dispatch", "job:run"),
        ("ctx_chat", 99),
    ]


def test_dispatch_callback_source_does_not_keep_static_auth_audit_or_router_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from ..common.callback_router import dispatch_callback" not in source
    assert "from .auth import _is_authorized" not in source
    assert "from .dispatch_audit import emit_callback_audit_logs" not in source

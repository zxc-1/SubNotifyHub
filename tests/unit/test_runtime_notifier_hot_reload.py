"""保存配置后通知器的热重建。

以前保存任何服务都会重建整条通知链：聚合缓冲被换成空的，Telegram 渠道也拿不到启动时注入的
TG caller（重建用的是没有依赖的默认注册表），退回到 LocalTelegramFallbackCaller。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from notifier.notifiers.registry import NotifierRegistry, register_builtins

pytestmark = pytest.mark.asyncio


class _Log:
    def warn(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
        return None


def _tg_settings(**overrides: Any) -> SimpleNamespace:
    base = {
        "TG_BOT_TOKEN": "token-1",
        "TG_CHAT_ID": "-1001",
        "TG_PARSE_MODE": "HTML",
        "NOTIFIER_TYPES": "",
        "NOTIFIER_DRY_RUN": False,
        "NOTIFIER_AGGREGATE_WINDOW": 0,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _leaf(notifier: Any) -> Any:
    # 剥掉 AggregatingNotifier / HookedNotifier，拿到渠道本身。
    while hasattr(notifier, "_base"):
        notifier = notifier._base
    return notifier


@pytest.fixture
def usecases(monkeypatch: pytest.MonkeyPatch):
    from services.runtime import usecases as module

    async def _noop(*_args: Any, **_kwargs: Any) -> None:
        return None

    for name in ("apply_tg_polling", "apply_tg_webhook", "_sync_mediahelp_token", "_rebuild_netdisk_rapid_if_needed"):
        monkeypatch.setattr(module, name, _noop)
    return module


async def test_unrelated_save_keeps_notifier_chain(usecases, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(usecases, "get_settings", lambda: _tg_settings())
    existing = object()
    app = SimpleNamespace(state=SimpleNamespace(notifier=existing))

    result = await usecases.apply_runtime_settings(app, ["EMBY_BASE_URL", "TMDB_API_KEY"], log=_Log())

    assert result.ok is True
    assert app.state.notifier is existing


async def test_rebuild_reuses_startup_registry_and_injected_tg_caller(usecases, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(usecases, "get_settings", lambda: _tg_settings(TG_CHAT_ID="-1002"))
    injected = object()
    registry = NotifierRegistry()
    register_builtins(registry)
    registry.set_deps(tg=injected)
    app = SimpleNamespace(state=SimpleNamespace(notifier=object(), notifier_registry=registry))

    await usecases.apply_runtime_settings(app, ["TG_CHAT_ID"], log=_Log())

    leaf = _leaf(app.state.notifier)
    assert leaf._chat_id == "-1002"
    assert leaf._tg is injected


async def test_token_change_injects_caller_with_new_token(usecases, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(usecases, "get_settings", lambda: _tg_settings(TG_BOT_TOKEN="token-2"))
    registry = NotifierRegistry()
    register_builtins(registry)
    registry.set_deps(tg=object())
    app = SimpleNamespace(state=SimpleNamespace(notifier=object(), notifier_registry=registry))

    await usecases.apply_runtime_settings(app, ["TG_BOT_TOKEN"], log=_Log())

    from integrations.telegram_client import TelegramBotCaller

    caller = _leaf(app.state.notifier)._tg
    assert isinstance(caller, TelegramBotCaller)
    assert caller._token == "token-2"


async def test_notifier_chain_keeps_registry_for_hot_reload() -> None:
    from bootstrap.bootstrap_wiring import build_notifier_chain

    app = SimpleNamespace(state=SimpleNamespace())

    build_notifier_chain(app=app, settings=_tg_settings(), task_registry=None, on_sent=None)

    registry = app.state.notifier_registry
    assert isinstance(registry, NotifierRegistry)
    assert _leaf(app.state.notifier)._tg is registry._deps["tg"]

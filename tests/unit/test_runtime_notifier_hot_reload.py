"""保存配置后通知器的热重建。

以前保存任何服务都会重建整条通知链：聚合缓冲被换成空的，Telegram 渠道也拿不到启动时注入的
TG caller（重建用的是没有依赖的默认注册表），退回到 LocalTelegramFallbackCaller。
"""

from __future__ import annotations

import asyncio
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


# ---- 改了渠道后，聚合缓冲里还在等窗口的几集 ----
# 以前重建会另起一个聚合器：旧聚合器攒的几集按自己的定时发到旧渠道（改了 TG_CHAT_ID 还发到旧群）；
# 关掉合并后旧聚合器也不在 app.state 上，退出时没人发它的缓冲。


class _Channel:
    """按 chat_id 记录发出的通知，代替真的 Telegram 渠道。"""

    def __init__(self, chat_id: str) -> None:
        self.chat_id = chat_id
        self.sent: list[Any] = []

    async def send(self, content: Any) -> None:
        self.sent.append(content)


def _episode(n: int) -> Any:
    from domain.models import NotificationContent

    return NotificationContent(text=f"ep{n}", media_type="Episode", series_name="Demo", series_id="series-1", season_number=1, episode_number=n)


async def _drain(*notifiers: Any) -> None:
    for notifier in notifiers:
        tasks = getattr(notifier, "_local_tasks", None)
        while tasks:
            await asyncio.gather(*list(tasks), return_exceptions=True)
            await asyncio.sleep(0)


class _AggEnv:
    """聚合器和 apply_runtime_settings 读同一份配置；渠道按 chat_id 各建一个。"""

    def __init__(self) -> None:
        # 窗口要长过一次保存配置的耗时，三集才落在同一组里。
        self.settings = _tg_settings(NOTIFIER_AGGREGATE_WINDOW=0.2, NOTIFIER_AGGREGATE_MAX_ITEMS=20)
        self.channels: dict[str, _Channel] = {}

    def build_base(self, settings: Any, **_kwargs: Any) -> _Channel:
        chat_id = str(settings.TG_CHAT_ID)
        return self.channels.setdefault(chat_id, _Channel(chat_id))

    def update(self, **overrides: Any) -> list[str]:
        self.settings = SimpleNamespace(**{**vars(self.settings), **overrides})
        return list(overrides)


@pytest.fixture
def agg_env(usecases, monkeypatch: pytest.MonkeyPatch) -> _AggEnv:
    from notifier.notifiers import aggregator

    env = _AggEnv()
    monkeypatch.setattr(usecases, "get_settings", lambda: env.settings)
    monkeypatch.setattr(aggregator, "get_settings", lambda: env.settings)
    monkeypatch.setattr(usecases, "build_base_notifier", env.build_base)
    return env


def _started_app(env: _AggEnv) -> Any:
    from notifier.hooked_notifier import HookedNotifier
    from notifier.notifier_factory import build_notifier

    notifier = build_notifier(env.settings, downstream=HookedNotifier(env.build_base(env.settings)))
    return SimpleNamespace(state=SimpleNamespace(notifier=notifier))


async def test_chat_change_sends_buffered_episodes_to_new_chat(usecases, agg_env: _AggEnv) -> None:
    app = _started_app(agg_env)
    first = app.state.notifier
    await app.state.notifier.send(_episode(1))
    await app.state.notifier.send(_episode(2))

    await usecases.apply_runtime_settings(app, agg_env.update(TG_CHAT_ID="-1002"), log=_Log())
    await app.state.notifier.send(_episode(3))
    await _drain(first, app.state.notifier)

    old, new = agg_env.channels["-1001"], agg_env.channels["-1002"]
    assert old.sent == []
    # 改群前后的三集还是同一组，合成一条发到新群
    assert len(new.sent) == 1
    assert "共 3 集" in new.sent[0].text
    assert app.state.notifier is first


async def test_disabling_aggregation_still_flushes_buffer_on_shutdown(usecases, agg_env: _AggEnv) -> None:
    from bootstrap.lifecycle_hooks import _flush_notifier

    app = _started_app(agg_env)
    first = app.state.notifier
    await app.state.notifier.send(_episode(1))

    await usecases.apply_runtime_settings(app, agg_env.update(NOTIFIER_AGGREGATE_WINDOW=0, TG_CHAT_ID="-1002"), log=_Log())
    # 关掉合并之后的通知直接发，不再攒批
    await app.state.notifier.send(_episode(2))
    # 退出时要把关掉合并之前攒的那一集发掉，而不是等后台任务被取消后记成死信
    await _flush_notifier(app, SimpleNamespace())
    await _drain(first, app.state.notifier)

    old, new = agg_env.channels["-1001"], agg_env.channels["-1002"]
    assert old.sent == []
    assert [c.text for c in new.sent] == ["ep2", "ep1"]

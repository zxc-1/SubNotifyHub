from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


class _Log:
    def warn(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
        return None


class _FakeFactory:
    """Records shutdown/startup so we can assert the runtime is rebuilt in place."""

    def __init__(self, *, runtime: Any | None = None) -> None:
        self.shutdown_calls = 0
        self.startup_calls = 0
        self.startup_task_registries: list[Any] = []
        self._runtime = runtime if runtime is not None else SimpleNamespace(facade=object())

    async def shutdown(self, app: Any) -> None:
        self.shutdown_calls += 1
        app.state.netdisk_rapid = None

    async def startup(self, app: Any, *, task_registry: Any | None = None) -> Any:
        self.startup_calls += 1
        self.startup_task_registries.append(task_registry)
        app.state.netdisk_rapid = self._runtime
        return self._runtime


def _app_with_factory(factory: Any, *, task_registry: Any = None) -> Any:
    bag = SimpleNamespace(netdisk_rapid_factory=factory, task_registry=task_registry)
    return SimpleNamespace(state=SimpleNamespace(bootstrap_bag=bag, netdisk_rapid=None))


@pytest.mark.asyncio
async def test_rebuild_netdisk_rapid_on_active_runtime_configuration_change() -> None:
    from services.runtime import usecases

    factory = _FakeFactory()
    app = _app_with_factory(factory, task_registry="registry")

    await usecases._rebuild_netdisk_rapid_if_needed(app, ["NETDISK_RAPID_BATCH_MAX_CONCURRENCY"], log=_Log())

    assert factory.shutdown_calls == 1
    assert factory.startup_calls == 1
    assert factory.startup_task_registries == ["registry"]
    assert app.state.netdisk_rapid is factory._runtime


@pytest.mark.parametrize(
    "key", ["NETDISK_RAPID_OPENLIST_BASE_URL", "NETDISK_RAPID_OPENLIST_TOKEN", "CLOUD115_OPEN_ACCESS_TOKEN", "CLOUD115_OPEN_REFRESH_TOKEN"]
)
@pytest.mark.asyncio
async def test_retired_transport_configuration_does_not_rebuild_python_runtime(key):
    from services.runtime import usecases

    factory = _FakeFactory()
    app = _app_with_factory(factory)
    await usecases._rebuild_netdisk_rapid_if_needed(app, [key], log=_Log())
    assert factory.shutdown_calls == factory.startup_calls == 0


@pytest.mark.asyncio
async def test_rebuild_netdisk_rapid_on_cloud115_cookie_change() -> None:
    from services.runtime import usecases

    factory = _FakeFactory()
    app = _app_with_factory(factory)

    await usecases._rebuild_netdisk_rapid_if_needed(app, ["CLOUD115_COOKIE"], log=_Log())

    assert factory.shutdown_calls == 1
    assert factory.startup_calls == 1


@pytest.mark.asyncio
async def test_skip_rebuild_when_no_rapid_keys() -> None:
    from services.runtime import usecases

    factory = _FakeFactory()
    app = _app_with_factory(factory)

    await usecases._rebuild_netdisk_rapid_if_needed(app, ["EMBY_BASE_URL"], log=_Log())

    assert factory.shutdown_calls == 0
    assert factory.startup_calls == 0


@pytest.mark.asyncio
async def test_rebuild_is_noop_when_factory_absent() -> None:
    from services.runtime import usecases

    app = SimpleNamespace(state=SimpleNamespace(bootstrap_bag=SimpleNamespace(netdisk_rapid_factory=None)))

    # Must not raise even though there is nothing to rebuild.
    await usecases._rebuild_netdisk_rapid_if_needed(app, ["NETDISK_RAPID_OPENLIST_TOKEN"], log=_Log())


@pytest.mark.asyncio
async def test_rebuild_failure_degrades_without_raising(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.runtime import usecases

    class _BoomFactory:
        async def shutdown(self, app: Any) -> None:
            raise RuntimeError("boom")

        async def startup(self, app: Any, *, task_registry: Any | None = None) -> Any:
            return None

    app = _app_with_factory(_BoomFactory())

    # Degrade-with-log policy: failure is swallowed (logged), never propagated.
    await usecases._rebuild_netdisk_rapid_if_needed(app, ["NETDISK_RAPID_ENABLED"], log=_Log())


@pytest.mark.asyncio
async def test_apply_runtime_settings_triggers_rapid_rebuild(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.runtime import usecases

    called: dict[str, Any] = {}

    async def _fake_rebuild(app: Any, changed_keys: list[str], *, log: Any) -> None:
        called["changed_keys"] = list(changed_keys)

    async def _noop_apply(_app: Any, _changed_keys: list[str], *, log: Any = None) -> None:
        return None

    monkeypatch.setattr(usecases, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(usecases, "_rebuild_notifier", lambda *a, **k: _noop())
    monkeypatch.setattr(usecases, "_rebuild_deduper_if_needed", lambda *a, **k: _noop())
    monkeypatch.setattr(usecases, "_restart_worker_if_needed", lambda *a, **k: _noop_list())
    monkeypatch.setattr(usecases, "apply_tg_polling", _noop_apply)
    monkeypatch.setattr(usecases, "apply_tg_webhook", _noop_apply)
    monkeypatch.setattr(usecases, "_sync_mediahelp_token", lambda *a, **k: _noop())
    monkeypatch.setattr(usecases, "_rebuild_netdisk_rapid_if_needed", _fake_rebuild)

    result = await usecases.apply_runtime_settings(
        SimpleNamespace(state=SimpleNamespace()),
        ["NETDISK_RAPID_OPENLIST_BASE_URL"],
        log=_Log(),
    )

    assert result.ok is True
    assert called["changed_keys"] == ["NETDISK_RAPID_OPENLIST_BASE_URL"]


async def _noop() -> None:
    return None


async def _noop_list() -> list[str]:
    return []

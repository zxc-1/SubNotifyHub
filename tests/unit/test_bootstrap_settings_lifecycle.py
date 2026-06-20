from __future__ import annotations

from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
async def test_shutdown_hooks_clear_settings_singleton(monkeypatch) -> None:
    import settings.runtime as settings_runtime
    from bootstrap import lifecycle_hooks

    calls: list[object] = []
    monkeypatch.setattr(settings_runtime, "set_settings", lambda value: calls.append(value))

    hook = next(hook for hook in lifecycle_hooks.shutdown_hooks() if hook.name == "settings: clear")

    await hook.fn(SimpleNamespace(state=SimpleNamespace()), SimpleNamespace())

    assert calls == [None]

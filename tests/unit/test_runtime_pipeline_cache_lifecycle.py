from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest


class _Log:
    def warn(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def warn_once(self, *_args: Any, **_kwargs: Any) -> None:
        return None


@pytest.mark.asyncio
@pytest.mark.parametrize("changed_key", ["PIPELINE_STEPS", "PIPELINE_STEPS_BY_SOURCE"])
async def test_apply_runtime_settings_invalidates_default_and_per_source_step_runner_caches(
    monkeypatch: pytest.MonkeyPatch,
    changed_key: str,
) -> None:
    from notifier.service import dispatch, step_runner
    from services.runtime import usecases

    default_runner = object()
    per_source_runner = object()
    monkeypatch.setattr(step_runner, "_DEFAULT_RUNNER", default_runner)
    monkeypatch.setattr(dispatch, "_RUNNERS", {"emby": per_source_runner})

    async def _skip_tg_polling(_app: Any, _changed_keys: list[str], *, log: Any = None) -> None:
        return None

    monkeypatch.setattr(usecases, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(usecases, "build_base_notifier", lambda _settings: object())
    monkeypatch.setattr(usecases, "HookedNotifier", lambda _base, _on_sent: object())
    monkeypatch.setattr(usecases, "build_notifier", lambda _settings, *, downstream, task_registry: object())
    monkeypatch.setattr(usecases, "apply_tg_polling", _skip_tg_polling)

    app = SimpleNamespace(state=SimpleNamespace())

    await usecases.apply_runtime_settings(app, [changed_key], log=_Log())

    assert step_runner._DEFAULT_RUNNER is None
    assert dispatch._RUNNERS == {}

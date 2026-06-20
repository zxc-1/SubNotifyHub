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
async def test_apply_runtime_settings_respects_string_false_dedup_persistent(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.runtime import usecases

    captured: dict[str, Any] = {}

    class _Deduper:
        def __init__(self, **kwargs: Any) -> None:
            captured.update(kwargs)

    async def _noop_apply(_app: Any, _changed_keys: list[str], *, log: Any = None) -> None:
        return None

    monkeypatch.setattr(
        usecases,
        "get_settings",
        lambda: SimpleNamespace(
            DEDUP_TTL_SECONDS=60,
            DEDUP_MAX_SIZE=10,
            DEDUP_PERSISTENT="false",
        ),
    )
    monkeypatch.setattr(usecases, "build_base_notifier", lambda _settings: object())
    monkeypatch.setattr(usecases, "HookedNotifier", lambda _base, _on_sent: object())
    monkeypatch.setattr(usecases, "build_notifier", lambda _settings, *, downstream, task_registry: object())
    monkeypatch.setattr(usecases, "Deduper", _Deduper)
    monkeypatch.setattr(usecases, "apply_tg_polling", _noop_apply)
    monkeypatch.setattr(usecases, "apply_tg_webhook", _noop_apply)

    result = await usecases.apply_runtime_settings(
        SimpleNamespace(state=SimpleNamespace()),
        ["DEDUP_PERSISTENT"],
        log=_Log(),
    )

    assert result.ok is True
    assert captured["persistent"] is False

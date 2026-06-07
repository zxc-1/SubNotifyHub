from __future__ import annotations

from bootstrap import lifecycle_hooks


def _tg_webhook_hook():
    return next(hook for hook in lifecycle_hooks.startup_hooks() if hook.name == "tg_webhook: ensure")


def test_tg_webhook_ensure_hook_runs_on_api_role(monkeypatch) -> None:
    monkeypatch.setattr(lifecycle_hooks, "is_api_role", lambda: True)
    monkeypatch.setattr(lifecycle_hooks, "is_worker_role", lambda: False)

    hook = _tg_webhook_hook()

    assert hook.when is not None
    assert hook.when(None, None) is True


def test_tg_webhook_ensure_hook_skips_worker_only_role(monkeypatch) -> None:
    monkeypatch.setattr(lifecycle_hooks, "is_api_role", lambda: False)
    monkeypatch.setattr(lifecycle_hooks, "is_worker_role", lambda: True)

    hook = _tg_webhook_hook()

    assert hook.when is not None
    assert hook.when(None, None) is False

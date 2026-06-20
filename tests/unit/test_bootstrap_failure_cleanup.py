from __future__ import annotations

from types import SimpleNamespace

import pytest

from bootstrap import bootstrap_lifespan


@pytest.mark.asyncio
async def test_failed_startup_runs_cleanup_for_already_initialized_globals(monkeypatch) -> None:
    calls: list[tuple[str, tuple[str, ...]]] = []

    async def fake_run_hooks(_app, _bag, hooks, *, phase: str):
        calls.append((phase, tuple(hooks)))
        if phase == "startup":
            raise RuntimeError("startup boom")

    monkeypatch.setattr(bootstrap_lifespan, "run_hooks", fake_run_hooks)
    monkeypatch.setattr(bootstrap_lifespan, "startup_hooks", lambda: ["startup-hook"])
    monkeypatch.setattr(bootstrap_lifespan, "shutdown_hooks", lambda: ["shutdown-hook"])

    lifespan = bootstrap_lifespan.build_lifespan(
        settings=SimpleNamespace(),
        poster_cache_dir="/tmp/poster",
        recent_store_path="/tmp/recent.json",
        store_max=10,
        display_max=10,
        api_max=10,
    )
    app = SimpleNamespace(state=SimpleNamespace())

    with pytest.raises(RuntimeError, match="startup boom"):
        async with lifespan(app):
            pytest.fail("startup should fail before yielding")

    assert calls == [
        ("startup", ("startup-hook",)),
        ("shutdown", ("shutdown-hook",)),
    ]

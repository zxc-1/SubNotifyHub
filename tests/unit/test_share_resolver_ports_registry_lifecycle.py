from __future__ import annotations

from types import SimpleNamespace

import pytest

from application.usecases.share_resolver import port_registry


@pytest.mark.asyncio
async def test_share_resolver_port_registry_cleared_on_shutdown() -> None:
    from bootstrap.lifecycle_hooks import shutdown_hooks

    matcher = object()
    gateway = object()
    port_registry.set_tmdb_matcher(matcher)  # type: ignore[arg-type]
    port_registry.set_share115_gateway(gateway)  # type: ignore[arg-type]

    try:
        hook = next(hook for hook in shutdown_hooks() if hook.name == "share_resolver_ports: clear")
        await hook.fn(SimpleNamespace(state=SimpleNamespace()), SimpleNamespace())

        assert port_registry.get_tmdb_matcher() is None
        assert port_registry.get_share115_gateway() is None
    finally:
        port_registry.set_tmdb_matcher(None)
        port_registry.set_share115_gateway(None)

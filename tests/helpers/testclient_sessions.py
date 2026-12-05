from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi.testclient import TestClient


@contextmanager
def session_client_pair(app: Any) -> Iterator[tuple[TestClient, TestClient]]:
    """Provide two cookie-isolated clients while owning exactly one app lifespan."""
    owner = TestClient(app)
    peer = TestClient(app)
    try:
        with owner:
            yield owner, peer
    finally:
        peer.close()


class StartupCtxTestClient(TestClient):
    """Put the startup ``app.state.ctx`` back before the lifespan shuts down.

    Probe tests swap ``app.state.ctx`` for a stub. The shutdown hook clears the process-wide context only
    while it is still the one on ``app.state``, so without this the real AppContext stays set and later
    tests on the same worker (``get_kv_store`` for example) read it.
    """

    def __enter__(self) -> StartupCtxTestClient:
        client = super().__enter__()
        self._startup_ctx = getattr(self.app.state, "ctx", None)
        return client

    def __exit__(self, *args: Any) -> None:
        self.app.state.ctx = self._startup_ctx
        super().__exit__(*args)


__all__ = ["StartupCtxTestClient", "session_client_pair"]

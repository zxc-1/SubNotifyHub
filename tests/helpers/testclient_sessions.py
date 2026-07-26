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


__all__ = ["session_client_pair"]

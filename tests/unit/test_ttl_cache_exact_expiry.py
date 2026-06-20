from __future__ import annotations

from core.cache import ttl_cache as ttl_cache_module
from core.cache.ttl_cache import TTLCache


def test_ttl_cache_treats_exact_expiry_as_expired(monkeypatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(ttl_cache_module.time, "monotonic", lambda: now[0])

    cache = TTLCache(maxsize=4, default_ttl=10)
    cache.set("k", 1)
    assert cache.get("k") == 1

    now[0] += 10.0

    assert cache.get("k") is None

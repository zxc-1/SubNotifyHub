import asyncio

from integrations.share115 import share115_resolve
from integrations.share115 import share115_resolve_helpers as helpers


def test_log_samples_enabled_treats_false_string_as_false(monkeypatch) -> None:
    class _Settings:
        SHARE115_LOG_SAMPLES = "false"

    monkeypatch.setattr(helpers, "get_settings", lambda: _Settings())

    assert helpers._log_samples_enabled() is False


def test_cache_resolve_result_treats_persistent_store_failure_as_best_effort(monkeypatch) -> None:
    class _BrokenStore:
        async def set_json(self, *_args, **_kwargs) -> None:
            raise RuntimeError("store unavailable")

    helpers._RESOLVE_CACHE.clear()
    monkeypatch.setattr(share115_resolve, "get_kv_store_async", lambda: _BrokenStore())

    out = {"ok": True, "filename": "Demo.mkv"}
    result = asyncio.run(
        helpers.cache_resolve_result(
            out,
            mem_key=("sc", "", 3, 10),
            persistent_key="persist-key",
            root_sig="root-sig",
        )
    )

    assert result is out
    assert helpers._RESOLVE_CACHE.get(("sc", "", 3, 10))["filename"] == "Demo.mkv"


def test_load_persistent_cache_hit_treats_store_failure_as_cache_miss(monkeypatch) -> None:
    class _BrokenStore:
        async def get_json(self, *_args, **_kwargs):
            raise RuntimeError("store unavailable")

    monkeypatch.setattr(share115_resolve, "get_kv_store_async", lambda: _BrokenStore())

    assert asyncio.run(helpers.load_persistent_cache_hit(persistent_key="persist-key", root_sig="root-sig")) is None

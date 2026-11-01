from __future__ import annotations

import asyncio

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.native.spool import SpoolStore

pytestmark = pytest.mark.asyncio


async def test_concurrent_materialization_cannot_overbook_spool_quota(tmp_path):
    started = asyncio.Queue()
    release = asyncio.Event()

    class Content:
        size = 800

        async def iter_bytes(self, _offset):
            started.put_nowait(True)
            await release.wait()
            yield b"x" * self.size

    store = SpoolStore(tmp_path / "spool", max_bytes=1024, min_free_bytes=0)
    first = asyncio.create_task(store.materialize("first", Content(), expected_size=800))
    await asyncio.wait_for(started.get(), timeout=1)
    second = asyncio.create_task(store.materialize("second", Content(), expected_size=800))
    await asyncio.sleep(0)
    release.set()
    results = await asyncio.gather(first, second, return_exceptions=True)
    errors = [result for result in results if isinstance(result, NetdiskRapidError)]
    assert len(errors) == 1 and errors[0].code == "SPOOL_QUOTA_EXCEEDED"
    assert sum(path.stat().st_size for path in (tmp_path / "spool").rglob("*.ready")) == 800


async def test_cancelled_materialization_releases_capacity_for_next_task(tmp_path):
    started = asyncio.Event()

    class BlockedContent:
        size = 800

        async def iter_bytes(self, _offset):
            started.set()
            await asyncio.Event().wait()
            yield b"unused"

    class ReadyContent:
        size = 800

        async def iter_bytes(self, _offset):
            yield b"x" * self.size

    store = SpoolStore(tmp_path / "spool", max_bytes=1024, min_free_bytes=0)
    first = asyncio.create_task(store.materialize("first", BlockedContent(), expected_size=800))
    await asyncio.wait_for(started.wait(), timeout=1)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    ready = await store.materialize("next", ReadyContent(), expected_size=800)
    assert ready.size == 800
    assert not tuple((tmp_path / "spool").rglob("*.part"))

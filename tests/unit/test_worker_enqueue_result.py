import logging
from core.logging import get_biz_logger_adapter
logger = get_biz_logger_adapter(__name__)

import asyncio


from notifier.worker import NotificationWorker
from ports.worker import EnqueueStatus


async def _noop_handler(_payload):
    return


def test_enqueue_returns_queue_full_when_timeout_zero(monkeypatch, tmp_path):
    # Make queue-full behavior deterministic: no waiting.
    monkeypatch.setenv("NOTIFIER_ENQUEUE_TIMEOUT", "0")
    monkeypatch.setenv("NOTIFIER_MAX_QUEUE_SIZE", "10")
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(tmp_path / "deadletters"))

    try:
        from settings.runtime import reload_settings

        reload_settings()
    except (ImportError, AttributeError, RuntimeError):
        logger.debug(f"测试环境配置重载失败（已忽略） - 使用默认配置")

    w = NotificationWorker(handler=_noop_handler)

    async def _run():
        # Fill to capacity
        for i in range(10):
            r = await w.enqueue({"Event": "library.new", "Item": {"Id": str(i), "Name": f"A{i}", "Path": f"/{i}.mkv"}})
            assert r.ok is True
        # Next enqueue should fail fast
        r2 = await w.enqueue({"Event": "library.new", "Item": {"Id": "x", "Name": "B", "Path": "/b.mkv"}})
        assert r2.ok is False
        assert r2.status == EnqueueStatus.QUEUE_FULL

    asyncio.run(_run())


def test_enqueue_returns_duplicate_when_dedup_hits(monkeypatch, tmp_path):
    monkeypatch.setenv("NOTIFIER_ENQUEUE_TIMEOUT", "0")
    monkeypatch.setenv("NOTIFIER_MAX_QUEUE_SIZE", "10")
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(tmp_path / "deadletters"))

    try:
        from settings.runtime import reload_settings

        reload_settings()
    except (ImportError, AttributeError, RuntimeError):
        logger.debug(f"测试环境配置重载失败（已忽略） - 使用默认配置")

    w = NotificationWorker(handler=_noop_handler)

    payload = {"Event": "library.new", "Item": {"Id": "1", "Name": "A", "Path": "/a.mkv"}}

    async def _run():
        r1 = await w.enqueue(payload)
        assert r1.ok is True
        r2 = await w.enqueue(payload)
        assert r2.ok is True
        assert r2.status == EnqueueStatus.DUPLICATE

    asyncio.run(_run())

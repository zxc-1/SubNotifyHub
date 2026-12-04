"""Share one account request clock and freeze pacing while a durable job runs."""

import asyncio
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from time import monotonic
from urllib.parse import urlsplit

from services.media_workflows.config import Pan115Config

_FROZEN: ContextVar[Pan115Config | None] = ContextVar("media_cloud_pacing", default=None)


def current_pacing(fallback: Pan115Config) -> Pan115Config:
    return _FROZEN.get() or fallback


@contextmanager
def pacing_scope(config):
    token = _FROZEN.set(config)
    try:
        yield
    finally:
        _FROZEN.reset(token)


def transfer_wait_seconds(config, provider, count, *, batch=False):
    if batch:
        base = (
            10
            if count <= 10
            else 10 + ((count - 10) // 10 + 1) * 5
            if count <= 50
            else 35 + ((count - 50) // 10 + 1) * 10
            if count <= 100
            else 85 + ((count - 100) // 20 + 1) * 15
        )
    else:
        base = min(15, 5 + count * 0.1) if provider == "cloud189" else min(8, 3 + count * 0.05)
    return min(base * config.transfer_wait_multiplier, config.transfer_wait_max)


def operation_field(method, url, options):
    path = urlsplit(url).path.lower()
    data = options.get("data") or options.get("json") or {}
    kind = str(data.get("type", "")).lower() if isinstance(data, dict) else ""
    if "checkbatchtask" in path or path.endswith("/task"):
        return "task_status_check_seconds"
    if "rename" in path:
        return "rename_seconds"
    if "delete" in path or kind in {"delete", "recycle_delete", "recycle_clear"}:
        return "delete_seconds"
    if "createfolder" in path or method.upper() == "POST" and path.endswith("/file"):
        return "folder_create_seconds"
    if "sharepage/save" in path or kind == "share_save":
        return "share_save_seconds"
    if "createbatchtask" in path or path.endswith(("/file/move", "/file/copy")):
        return "file_operation_seconds"
    return "path_lookup_seconds"


class CloudPacer:
    def __init__(self):
        self.config = Pan115Config()
        self.sleep, self.clock = asyncio.sleep, monotonic
        self._last = None
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def request(self, method, url, options):
        async with self._lock:
            if self._last is not None:
                stamp, delay = self._last
                remaining = stamp + delay - self.clock()
                if remaining > 0:
                    await self.sleep(remaining)
            config = current_pacing(self.config)
            delay = getattr(config, operation_field(method, url, options)) * config.delay_multiplier
            try:
                yield
            finally:
                self._last = self.clock(), delay

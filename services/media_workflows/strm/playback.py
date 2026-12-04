import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import monotonic, time_ns

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import PlaybackTarget
from integrations.media_workflows.playback_http import PlaybackHttp
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.stores.strm import StrmStore
from services.media_workflows.strm.grants import GrantService
from services.media_workflows.strm.play_roots import copy_root_spec


def select_playback_mode(target: PlaybackTarget, configured_mode: str, client_ua_matches: bool) -> str:
    if configured_mode in {"stream", "proxy"}:
        return "stream"
    headers = {k.lower() for k in target.headers}
    stream = target.requires_cookie or bool(headers - {"user-agent", "accept", "accept-encoding"}) or (target.ua_bound and not client_ua_matches)
    if configured_mode == "redirect" and stream or configured_mode not in {"auto", "redirect"}:
        raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "当前播放器无法直接使用该下载地址")
    return "stream" if stream else "redirect"


class PlaybackService:
    def __init__(
        self,
        grants: GrantService,
        artifacts: StrmStore,
        drive: MediaDrivePort,
        http: PlaybackHttp,
        *,
        max_streams: int = 4,
        max_total_bytes_per_second: int = 0,
        copies=None,
    ):
        self.grants = grants
        self.artifacts = artifacts
        self.drive = drive
        self.http = http
        self.copies = copies
        self._streams = 0
        self._rate = 0
        self._next_send = 0.0
        self.configure(max_streams, max_total_bytes_per_second)

    def configure(self, max_streams: int, max_total_bytes_per_second: int) -> None:
        self._max_streams = max_streams
        if self._rate != max_total_bytes_per_second:
            self._rate = max_total_bytes_per_second
            self._next_send = 0.0

    async def resolve_mode(self, artifact_id: str, grant_id: str, token: str, user_agent: str) -> tuple[PlaybackTarget, str]:
        target, mode, _ = await self.resolve_session(artifact_id, grant_id, token, user_agent)
        return target, mode

    async def resolve_session(self, artifact_id, grant_id, token, user_agent, user=None, device=None):
        await self.grants.validate(artifact_id, grant_id, token)
        artifact = await self.artifacts.lookup_playback(artifact_id)
        if not artifact:
            raise MediaWorkflowError("PLAYBACK_FORBIDDEN", "该播放授权不可用")
        binding_id, file_id = artifact["binding_id"], artifact["file_id"]
        await self.drive.verify_binding(binding_id)
        entry = await self.drive.stat(binding_id, file_id)
        if entry.binding_id != binding_id or entry.file_id != file_id or entry.is_dir:
            raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "文件归属校验失败")
        lease = None
        if self.copies and user and device:
            from services.media_workflows.stores.config import ConfigStore

            cfg = (await ConfigStore(self.copies.db).get())["values"]["playback"]
            if cfg["concurrent_copy_enabled"]:
                file_id, lease = await self.copies.owned_file(entry, user, device, root=copy_root_spec(cfg, binding_id), limit=cfg["max_streams"])
        target = await self.drive.resolve_playback(binding_id, file_id, user_agent)
        if target.expires_at_ms is not None and target.expires_at_ms <= time_ns() // 1_000_000:
            raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "临时下载地址已过期")
        upstream_agent = next((v for k, v in target.headers.items() if k.lower() == "user-agent"), None)
        mode = select_playback_mode(target, artifact["play_mode"], bool(user_agent) and user_agent == upstream_agent)
        return target, mode, lease

    async def resolve(self, artifact_id: str, grant_id: str, token: str, user_agent: str) -> PlaybackTarget:
        target, _ = await self.resolve_mode(artifact_id, grant_id, token, user_agent)
        return target

    @asynccontextmanager
    async def stream_slot(self):
        if self._streams >= self._max_streams:
            raise MediaWorkflowError("PLAYBACK_LIMIT_REACHED", "并发播放数已达上限", retryable=True)
        self._streams += 1
        try:
            yield
        finally:
            self._streams -= 1

    async def stream_body(self, response) -> AsyncIterator[bytes]:
        chunk_size = min(64 * 1024, max(1, self._rate // 4)) if self._rate else 64 * 1024
        async for chunk in response.aiter_raw(chunk_size=chunk_size):
            if self._rate:
                now = monotonic()
                self._next_send = max(self._next_send, now) + len(chunk) / self._rate
                await asyncio.sleep(self._next_send - now)
            yield chunk

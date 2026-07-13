from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import replace
from typing import Any

from services.netdisk_rapid.models import DetectedShare, OpenListInput
from services.netdisk_rapid.openlist_fallback import OpenListFallbackResult
from services.netdisk_rapid.quark_share_client import QuarkShareEntry

_SAFE_OWNER_RE = re.compile(r"[^0-9A-Za-z_-]+")


class QuarkShareBridge:
    def __init__(self, credential_gateway: Any, quark_client: Any, openlist_adapter: Any, *, poll_attempts: int = 10, poll_interval: float = 0.5) -> None:
        self.credential_gateway = credential_gateway
        self.quark_client = quark_client
        self.openlist_adapter = openlist_adapter
        self.poll_attempts = max(1, poll_attempts)
        self.poll_interval = max(0.0, poll_interval)

    async def resolve(self, detected: DetectedShare, *, owner_id: str) -> OpenListFallbackResult:
        credential = await self.credential_gateway.get_quark()
        session = await self.quark_client.open_share(detected.share_id, detected.password, credential.cookie)
        entry = await self._first_file(session, credential.cookie)
        folder_name = f"SubNotifyHub-Rapid-{self._safe_owner(owner_id)}"
        folder_fid = await self.quark_client.create_folder("0", folder_name, credential.cookie)
        try:
            await self.quark_client.save_entry(session, entry, folder_fid, credential.cookie)
            folder_path = f"{credential.mount_path.rstrip('/')}/{folder_name}"
            await self.openlist_adapter.refresh_directory(credential.mount_path)
            await self.openlist_adapter.refresh_directory(folder_path)
            path = f"{folder_path}/{entry.name}"
            source = await self._poll_source(path)
            identity_hash = hashlib.sha256(f"{detected.share_id}:{entry.fid}:{entry.size}".encode()).hexdigest()[:32]
            source = replace(source, provider="quark_share", identity=f"quark-share:{identity_hash}")
            reader = await self.openlist_adapter.range_reader_for(source)
        except BaseException:
            await self.quark_client.delete_entry(folder_fid, credential.cookie)
            raise

        async def release() -> None:
            current = await self.credential_gateway.get_quark()
            await self.quark_client.delete_entry(folder_fid, current.cookie)

        return OpenListFallbackResult(source, reader, release)

    async def _first_file(self, session: Any, cookie: str) -> QuarkShareEntry:
        queue = ["0"]
        files: list[QuarkShareEntry] = []
        while queue:
            parent = queue.pop(0)
            entries = await self.quark_client.list_entries(session, parent, cookie)
            for entry in sorted(entries, key=lambda item: (item.name.casefold(), item.fid)):
                if entry.is_dir:
                    queue.append(entry.fid)
                else:
                    files.append(entry)
        if not files:
            from services.netdisk_rapid.errors import NetdiskRapidError

            raise NetdiskRapidError("QUARK_SHARE_NO_FILE", "夸克分享中没有可处理文件")
        return files[0]

    async def _poll_source(self, path: str):
        last_error: BaseException | None = None
        for attempt in range(self.poll_attempts):
            try:
                return await self.openlist_adapter.object_for_input(OpenListInput("path", path, None, None, None))
            except BaseException as exc:
                last_error = exc
                if attempt + 1 < self.poll_attempts:
                    await asyncio.sleep(self.poll_interval)
        assert last_error is not None
        raise last_error

    def _safe_owner(self, owner_id: str) -> str:
        cleaned = _SAFE_OWNER_RE.sub("-", owner_id).strip("-")[:64]
        if cleaned:
            return cleaned
        return hashlib.sha256(owner_id.encode()).hexdigest()[:24]

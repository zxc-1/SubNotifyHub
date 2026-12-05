from dataclasses import replace
from itertools import count

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, DirectoryPage
from domain.media_workflows.strm import PlaybackTarget


class FakeDrive:
    """In-memory account-scoped objects, independently injected leaves/pages and operation trace."""

    def __init__(self, *, free_bytes=10**12):
        self.entries = {}
        self.pages = {}
        self.calls = []
        self.free_bytes = free_bytes
        self.playback = {}
        self._ids = count(10000)
        self._created = {}

    def add(self, entry):
        self.entries[entry.binding_id, entry.file_id] = entry

    async def verify_binding(self, binding_id):
        return f"principal:{binding_id}"

    async def list_page(self, binding_id, parent_id, cursor, page_size):
        key = (binding_id, parent_id, cursor)
        self.calls.append(("list", *key))
        value = self.pages.get(key)
        if isinstance(value, Exception):
            raise value
        if value is not None:
            return value
        entries = [entry for entry in self.entries.values() if entry.binding_id == binding_id and entry.parent_id == parent_id and entry.file_id != parent_id]
        offset = int(cursor or 0)
        chunk = entries[offset : offset + page_size]
        end = offset + len(chunk)
        return DirectoryPage(tuple(chunk), str(end) if end < len(entries) else None, end >= len(entries))

    async def stat(self, binding_id, file_id):
        self.calls.append(("stat", binding_id, file_id))
        entry = self.entries.get((binding_id, file_id))
        if entry is None and file_id == "0":
            return CloudEntry(binding_id, "0", "0", "", True, 0, None, None, None)
        if entry is None:
            raise MediaWorkflowError("NOT_FOUND", "Cloud file does not exist")
        return entry

    async def free_space_bytes(self, binding_id):
        self.calls.append(("free_space", binding_id))
        if isinstance(self.free_bytes, Exception):
            raise self.free_bytes
        return self.free_bytes

    def _new_id(self, binding_id):
        for next_id in self._ids:
            if (binding_id, str(next_id)) not in self.entries:
                return str(next_id)

    async def mkdir(self, binding_id, parent_id, name, operation_key):
        self.calls.append(("mkdir", binding_id, parent_id, name, operation_key))
        entry = CloudEntry(binding_id, self._new_id(binding_id), parent_id, name, True, 0, None, None, None)
        self.add(entry)
        self._created[operation_key] = entry
        return entry

    async def rename(self, binding_id, file_id, name, operation_key):
        self.calls.append(("rename", binding_id, file_id, name, operation_key))
        entry = replace(await self.stat(binding_id, file_id), name=name)
        self.add(entry)
        return entry

    async def move(self, binding_id, file_id, parent_id, operation_key):
        self.calls.append(("move", binding_id, file_id, parent_id, operation_key))
        entry = replace(await self.stat(binding_id, file_id), parent_id=parent_id)
        self.add(entry)
        return entry

    async def copy(self, binding_id, file_id, parent_id, operation_key):
        self.calls.append(("copy", binding_id, file_id, parent_id, operation_key))
        copied = replace(await self.stat(binding_id, file_id), file_id=self._new_id(binding_id), parent_id=parent_id)
        self.add(copied)

    async def remove_empty_dir(self, binding_id, file_id, operation_key):
        self.calls.append(("remove_empty_dir", binding_id, file_id, operation_key))
        entry = await self.stat(binding_id, file_id)
        if self._created.get(operation_key) != entry:
            raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "Cloud directory is not managed")
        page = await self.list_page(binding_id, file_id, None, 1)
        if page.entries or not page.complete:
            raise MediaWorkflowError("STAGING_DIRECTORY_NOT_EMPTY", "Cloud directory is not empty")
        del self.entries[binding_id, file_id]

    async def resolve_playback(self, binding_id, file_id, user_agent):
        self.calls.append(("playback", binding_id, file_id, user_agent))
        await self.stat(binding_id, file_id)
        if (target := self.playback.get((binding_id, file_id))) is not None:
            return target
        return PlaybackTarget("https://cdn.example.test/media", {"User-Agent": user_agent}, None, False, False)

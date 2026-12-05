"""Account-bound read-back rules for native 115 ingestion."""

from collections.abc import AsyncIterator

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry
from ports.media_workflows.drive import MediaDrivePort


def classify_receive_observation(*, dispatched: bool, matches: tuple[CloudEntry, ...], expected_size: int | None, expected_sha1: str | None) -> str:
    if len(matches) == 1 and not matches[0].is_dir and (expected_size is not None or expected_sha1):
        target = matches[0]
        has_size = expected_size is None or target.size == expected_size
        has_hash = not expected_sha1 or (target.sha1 or "").casefold() == expected_sha1.casefold()
        if has_size and has_hash:
            return "verified"
    return "unknown" if dispatched else "failed"


async def directory_entries(drive: MediaDrivePort, binding_id: str, parent_id: str) -> AsyncIterator[CloudEntry]:
    cursor = None
    offsets: set[str] = set()
    identities: set[str] = set()
    while True:
        page = await drive.list_page(binding_id, parent_id, cursor, 200)
        for entry in page.entries:
            if (entry.binding_id, entry.parent_id) != (binding_id, parent_id) or entry.file_id in identities:
                raise MediaWorkflowError("SCAN_INCOMPLETE", "115 目录页归属或文件身份不一致")
            identities.add(entry.file_id)
            yield entry
        cursor = page.next_cursor
        if cursor is None and page.complete:
            return
        if cursor is None or cursor in offsets:
            raise MediaWorkflowError("SCAN_INCOMPLETE", "115 目录分页未完整返回")
        offsets.add(cursor)


async def relative_directory_names(drive: MediaDrivePort, binding_id: str, parent_id: str, root_id: str) -> tuple[str, ...] | None:
    """Read a bounded, account-scoped path and require it to reach the specified root."""
    names = []
    seen = set()
    while parent_id not in seen and len(seen) < 128:
        seen.add(parent_id)
        directory = await drive.stat(binding_id, parent_id)
        if (directory.binding_id, directory.file_id, directory.is_dir) != (binding_id, parent_id, True):
            break
        if parent_id == root_id:
            return tuple(reversed(names))
        names.append(directory.name)
        parent_id = directory.parent_id
    return None


async def verified_files(drive: MediaDrivePort, binding_id: str, root_id: str, *, maximum: int = 5000) -> tuple[CloudEntry, ...]:
    folders = [root_id]
    seen = {root_id}
    files = []
    while folders:
        async for entry in directory_entries(drive, binding_id, folders.pop()):
            if entry.file_id in seen or len(seen) >= maximum + 1:
                raise MediaWorkflowError("SCAN_INCOMPLETE", "115 暂存目录包含重复对象或超出核验范围")
            seen.add(entry.file_id)
            actual = await drive.stat(binding_id, entry.file_id)
            if (actual.binding_id, actual.file_id, actual.parent_id, actual.name, actual.is_dir, actual.size, actual.sha1) != (
                binding_id,
                entry.file_id,
                entry.parent_id,
                entry.name,
                entry.is_dir,
                entry.size,
                entry.sha1,
            ):
                raise MediaWorkflowError("SCAN_INCOMPLETE", "115 输出在核验过程中发生变化")
            if actual.is_dir:
                folders.append(actual.file_id)
            else:
                files.append(actual)
    return tuple(files)

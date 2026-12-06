"""Choose the folders below a subscription's target root that its library scan reads."""

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry
from domain.media_workflows.search import SearchQuery
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.config import OrganizationConfig
from services.media_workflows.library.parser import normalized_title, season_folder_number
from services.media_workflows.library.planner import organization_folders
from services.media_workflows.library.scan_scope import ScanFilter

_MAX_DEPTH = 128


async def subscription_scan_filter(
    drive: MediaDrivePort, item: dict, metadata: dict, query: SearchQuery, organization: OrganizationConfig, files: dict | None
) -> ScanFilter:
    """The root, the folders already holding the subscription's files, its organization folders and folders named after it."""
    target = item["target"]
    directories, via = await _holding_folders(drive, target["binding_id"], target["root_id"], (files or {}).values())
    seasons = {row["episode"]["season"] for row in metadata["episodes"]}
    paths = organization_folders(organization, item["media_type"], metadata["canonical"], item["tmdb_id"], seasons)
    titles = frozenset(key for key in map(normalized_title, (query.title, query.original_title or "", *query.aliases)) if key)
    return ScanFilter(frozenset(directories), frozenset(via), paths, titles, item["tmdb_id"])


async def _holding_folders(drive: MediaDrivePort, binding_id: str, root_id: str, files) -> tuple[set[str], set[str]]:
    """The show folders that hold these files, and the folders between the root and them.

    A file in a season folder is held by the folder above it, so its other seasons are read too.
    """
    directories: set[str] = set()
    via: set[str] = set()
    known: dict[str, CloudEntry | None] = {}
    for file in files:
        if file.get("classified_path") or file["parent_id"] == root_id:
            continue
        chain = await _parents(drive, binding_id, root_id, file["parent_id"], known)
        if not chain:
            continue
        show = 1 if len(chain) > 1 and season_folder_number(chain[0].name) is not None else 0
        directories.add(chain[show].file_id)
        via.update(folder.file_id for folder in chain[show + 1 :])
    return directories, via


async def _parents(drive: MediaDrivePort, binding_id: str, root_id: str, parent_id: str, known: dict) -> list[CloudEntry] | None:
    """The folders from parent_id up to, not including, the root; None when the root is not above it."""
    chain: list[CloudEntry] = []
    current = parent_id
    while current != root_id:
        if current == "0" or len(chain) >= _MAX_DEPTH or any(folder.file_id == current for folder in chain):
            return None
        if current not in known:
            known[current] = await _folder(drive, binding_id, current)
        folder = known[current]
        if folder is None:
            return None
        chain.append(folder)
        current = folder.parent_id
    return chain


async def _folder(drive: MediaDrivePort, binding_id: str, file_id: str) -> CloudEntry | None:
    try:
        folder = await drive.stat(binding_id, file_id)
    except MediaWorkflowError as exc:
        # A folder removed since the inventory was read holds nothing to scan.
        if exc.code == "NOT_FOUND":
            return None
        raise
    if (folder.binding_id, folder.file_id, folder.is_dir) != (binding_id, file_id, True):
        return None
    return folder

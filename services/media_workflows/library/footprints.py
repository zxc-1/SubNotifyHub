"""The cloud paths an operation can change, so an operation whose outcome is unknown only holds back work on the same paths.

A footprint is a set of keys:

- ``("entry", file_id)``: the entry itself is moved, renamed or deleted, or read as a copy source.
- ``("name", parent_id, name_key)``: one name in one directory gains or loses an entry.
- ``("dir", directory_id)``: any name in that directory, for writes whose names are only known afterwards or that need
  the directory's whole listing to stay as it was.

Two footprints overlap on an equal key, or when one holds a whole directory and the other a name in it. An operation
whose paths cannot be read from its recorded intent has no footprint (``None``) and holds back the whole account.
"""

import json
from collections.abc import Iterable

from services.media_workflows.db import SqlTransaction
from services.media_workflows.library.scan_scope import name_key

type Key = tuple[str, ...]
type Footprint = frozenset[Key]

# Writes outside the cloud tree: STRM files on local disk, and the 115 recycle bin, which is no directory of the tree.
_LOCAL_KINDS = frozenset({"write_strm", "relocate_strm", "remove_strm", "strm.convert", "cloud_recycle_bin_clear"})
# The recorded intent is the identity of the one entry the operation deletes.
_DELETED_ENTRY_KINDS = frozenset(
    {"organization.remove_source_dir", "organization.remove_source_file", "organization.remove_stage", "organization.replace_old", "emby.cloud_delete"}
)
_NAMED_MKDIR_KINDS = frozenset({"staging.mkdir", "playback.root.mkdir"})
# A downloaded or rapid-uploaded batch lands under names that are only known afterwards.
_UNNAMED_WRITE_KINDS = frozenset({"offline.add", "rapid.transfer"})
# How long held-back work waits before it tries again: another job on the account usually finishes soon, while an
# unknown outcome on the same path waits for its next automatic or manual check.
BUSY_WAIT_MS = {"BINDING_BUSY": 5_000, "CLOUD_PATH_BUSY": 60_000}


class UnreadablePaths(Exception):
    """The recorded intent lacks a field that says which paths the operation changes."""


def entry(file_id: str) -> Key:
    return ("entry", file_id)


def slot(parent_id: str, name: str) -> Key:
    return ("name", parent_id, name_key(name))


def listing(directory_id: str) -> Key:
    return ("dir", directory_id)


def _text(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise UnreadablePaths
    return value


def entry_keys(identity: object, *, removed: bool = False) -> set[Key]:
    """The entry and its name in its parent; a removed directory also holds its whole listing."""
    if not isinstance(identity, dict):
        raise UnreadablePaths
    keys = {entry(_text(identity.get("file_id"))), slot(_text(identity.get("parent_id")), _text(identity.get("name")))}
    if removed and identity.get("is_dir") is True:
        keys.add(listing(identity["file_id"]))
    return keys


def organize_action_keys(kind: str, before: object, after: object) -> set[Key]:
    """One organization or share-delivery step: a new folder, or a file copied, renamed or moved into a folder."""
    if not isinstance(after, dict):
        raise UnreadablePaths
    parent_id = after.get("parent_id")
    # A parent the same plan creates has no ID yet, so nothing of another job can be in it.
    target = {slot(parent_id, _text(after.get("name")))} if isinstance(parent_id, str) and parent_id else set()
    if kind == "mkdir":
        return target
    keys = entry_keys(before)
    if kind == "skip":
        return {entry(before["file_id"])}
    if kind not in {"copy", "rename", "move"}:
        raise UnreadablePaths
    return keys | target


def directory_action_keys(operation: str, before: object, after: object, source_tree: object = ()) -> set[Key]:
    """One step of a confirmed directory action, a refetch rename or a subscription cleanup."""
    keys = set()
    if before is not None:
        keys |= entry_keys(before, removed=operation == "delete")
    elif operation != "mkdir":
        raise UnreadablePaths
    if isinstance(after, dict):
        keys.add(slot(_text(after.get("parent_id")), _text(after.get("name"))))
    elif after is not None or operation != "delete":
        raise UnreadablePaths
    if not isinstance(source_tree, list | tuple):
        raise UnreadablePaths
    for item in source_tree:
        if not isinstance(item, dict):
            raise UnreadablePaths
        keys.add(entry(_text(item.get("file_id"))))
        if item.get("is_dir") is True:
            keys.add(listing(item["file_id"]))
    return keys


def _keys(kind: str, intent: dict) -> set[Key]:
    if kind in _LOCAL_KINDS:
        return set()
    if "operation" in intent:
        return directory_action_keys(_text(intent["operation"]), intent.get("before"), intent.get("after"), intent.get("source_tree", ()))
    if kind in _DELETED_ENTRY_KINDS:
        return entry_keys(intent, removed=True)
    if kind in {"playback.delete", "playback.delete_stage"}:
        return entry_keys(intent.get("entry"), removed=True)
    if kind in _NAMED_MKDIR_KINDS:
        return {slot(_text(intent.get("parent_id")), _text(intent.get("name")))}
    if kind == "playback.copy":
        source = intent.get("source")
        return entry_keys(source) | {slot(_text(intent.get("parent_id")), source["name"])}
    if kind == "transfer.promote":
        moved = intent.get("entry")
        return entry_keys(moved) | {slot(_text(intent.get("target_parent_id")), moved["name"])}
    if kind == "share.receive":
        return {slot(_text(intent.get("target_parent_id")), _text(intent.get("name")))}
    if kind in _UNNAMED_WRITE_KINDS:
        return {listing(_text(intent.get("target_parent_id")))}
    step = kind.removeprefix("share.destination.")
    if step in {"mkdir", "copy", "rename", "move"} and "kind" in intent:
        after = {"parent_id": _text(intent.get("parent_id")), "name": intent.get("name")}
        return organize_action_keys(step, intent.get("before", intent.get("source")), after)
    raise UnreadablePaths


def operation_keys(kind: str, intent: object) -> Footprint | None:
    """The footprint of one recorded operation, or None when its intent does not say which paths it changes."""
    if not isinstance(intent, dict):
        return None
    try:
        return frozenset(_keys(kind, intent))
    except UnreadablePaths:
        return None


def plan_keys(parts: Iterable[set[Key]]) -> Footprint:
    keys: set[Key] = set()
    for part in parts:
        keys |= part
    return frozenset(keys)


def overlaps(left: Footprint, right: Footprint) -> bool:
    if left & right:
        return True
    left_listings = {key[1] for key in left if key[0] == "dir"}
    right_listings = {key[1] for key in right if key[0] == "dir"}
    return any(key[0] == "name" and key[1] in right_listings for key in left) or any(key[0] == "name" and key[1] in left_listings for key in right)


async def blocking_operation_in(tx: SqlTransaction, binding_id: str, job_id: str, keys: Footprint | None) -> dict | None:
    """The first operation of another job on this account whose outcome is still unknown and whose paths overlap ``keys``.

    ``keys=None`` means the caller's own paths are unknown, so any unsettled operation on the account holds it back.
    """
    rows = await tx.fetchall(
        """SELECT operation_key,job_id,kind,intent_json FROM mw_operation_receipts
           WHERE binding_id=? AND job_id<>? AND state IN ('dispatched','unknown') ORDER BY updated_at_ms,operation_key""",
        (binding_id, job_id),
    )
    for row in rows:
        held = operation_keys(row["kind"], json.loads(row["intent_json"]))
        if keys is None or held is None or overlaps(held, keys):
            return {"operation_key": row["operation_key"], "job_id": row["job_id"], "kind": row["kind"]}
    return None

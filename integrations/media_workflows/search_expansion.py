"""Read verified share leaves through existing 115 and native Rapid listing ports."""

import asyncio
from collections import deque
from contextlib import aclosing
from hashlib import sha256
from pathlib import PurePosixPath

from domain.media_workflows.acquisition import ExpandedShare, SourceCandidate
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import MediaEvidence
from domain.media_workflows.search import ResourceHit, SearchQuery
from domain.media_workflows.share_links import account_share_credential
from services.media_workflows.library.parser import parse_media_name
from services.media_workflows.search.normalizer import RESOURCE_SECRET_PURPOSE, build_media_evidence
from services.media_workflows.stores.events import wall_time_ms
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.provider_registry import connection_provider_id


class _ShareWalk:
    """Breadth-first listing state of one share expansion."""

    def __init__(self, hit: ResourceHit, query: SearchQuery | None, max_files: int, credential: dict, detected, native_account, native_secret) -> None:
        self.hit, self.query, self.max_files = hit, query, max_files
        self.credential, self.detected = credential, detected
        self.native_account, self.native_secret = native_account, native_secret
        self.directories = deque([("0", ())])
        self.seen = {"0"}
        self.scope_root_ref = detected.root_entry_ref if detected is not None else None
        if self.scope_root_ref is not None:
            self.seen.add(self.scope_root_ref)
        self.candidates = []
        self.native_pages_left = max_files + 512

    def stop(self, cursor, code: str) -> ExpandedShare:
        return ExpandedShare(tuple(self.candidates), False, cursor, code)


class SearchShareExpander:
    def __init__(self, secrets, share_sources, rapid=None):
        self.secrets, self.share_sources, self.rapid = secrets, share_sources, rapid

    async def _pages(self, credential, parent, dirs, detected):
        if detected is None:
            cursor = None
            while True:
                rows, cursor, complete = await self.share_sources.page(credential, parent, cursor)
                yield rows, cursor, complete
                if cursor is None or complete:
                    return
        else:
            native = self.rapid.share_lister.iter_native_pages(detected, cid=parent, parent_path="/" + "/".join(dirs))
            async with aclosing(native) as pages:
                async for entries, cursor, complete in pages:
                    rows = [{"id": entry.ref, "name": entry.name, "size": entry.size, "is_dir": entry.is_dir, "locator": locator} for entry, locator in entries]
                    yield rows, cursor, complete

    async def expand(
        self,
        hit: ResourceHit,
        deadline_ms: int,
        max_files: int,
        *,
        query: SearchQuery | None = None,
    ) -> ExpandedShare:
        if hit.resource_kind != "share" or hit.access_state != "ready" or not hit.secret_ref or not hit.provider_id:
            return ExpandedShare((), False, None, "SHARE_ACCESS_REQUIRED")
        owner = hit.source_ref.get("resource_owner_ref", "library:default")
        credential = await self.secrets.get(
            hit.secret_ref,
            purpose=RESOURCE_SECRET_PURPOSE,
            owner_ref=owner,
            now_ms=wall_time_ms(),
        )
        detected = None
        native_account = query and hit.provider_id in {"quark", "uc", "cloud189"} and hit.provider_id == query.target_provider and query.target_binding_id
        native_secret = None
        if native_account:
            parsed = account_share_credential(credential["url"], credential.get("password"))
            if not parsed or parsed["provider"] != hit.provider_id:
                return ExpandedShare((), False, None, "SHARE_ENTRY_UNSUPPORTED")
            credential = {**parsed, "binding_id": query.target_binding_id}
            native_secret = await self.secrets.put(credential, purpose=RESOURCE_SECRET_PURPOSE, owner_ref=owner, created_at_ms=wall_time_ms())
        elif hit.provider_id != "pan115":
            stop, detected = self._detect_rapid(hit, credential)
            if stop is not None:
                return stop

        walk = _ShareWalk(hit, query, max_files, credential, detected, native_account, native_secret)
        while walk.directories:
            parent, dirs = walk.directories.popleft()
            stop = await self._walk_directory(walk, parent, dirs, deadline_ms)
            if stop is not None:
                return stop
        return ExpandedShare(tuple(walk.candidates), True, None, None)

    def _detect_rapid(self, hit: ResourceHit, credential: dict):
        """Return (failure, detected share) for a share listed through native Rapid."""
        lister = getattr(self.rapid, "share_lister", None)
        if lister is None:
            return ExpandedShare((), False, None, "SHARE_VERIFICATION_UNAVAILABLE"), None
        try:
            detected = lister.detect(credential["url"], credential.get("password"))
            if connection_provider_id(detected.provider) != hit.provider_id:
                return ExpandedShare((), False, None, "SHARE_ENTRY_UNSUPPORTED"), None
        except NetdiskRapidError as exc:
            return ExpandedShare((), False, None, exc.code), None
        if not lister.is_native(detected):
            return ExpandedShare((), False, None, "SHARE_READONLY_LISTING_UNAVAILABLE"), None
        return None, detected

    async def _walk_directory(self, walk: _ShareWalk, parent: str, dirs: tuple, deadline_ms: int) -> ExpandedShare | None:
        """List one share directory page by page; return a result only when the expansion must stop."""
        cursor = None
        cursors = set()
        async with aclosing(self._pages(walk.credential, parent, dirs, walk.detected)) as pages:
            while True:
                stop, page = await self._next_page(walk, pages, cursor, deadline_ms)
                if stop is not None:
                    return stop
                rows, next_cursor, complete = page
                for row in rows:
                    stop = await self._add_row(walk, row, parent, dirs, cursor)
                    if stop is not None:
                        return stop
                if walk.detected is not None and len(walk.candidates) == walk.max_files and (next_cursor is not None or walk.directories):
                    return walk.stop(next_cursor, "SEARCH_FILE_BUDGET_EXCEEDED")
                if complete:
                    return None
                if next_cursor is None or next_cursor in cursors:
                    return walk.stop(next_cursor, "SHARE_PAGINATION_INCOMPLETE")
                cursors.add(next_cursor)
                cursor = next_cursor

    async def _next_page(self, walk: _ShareWalk, pages, cursor, deadline_ms: int):
        """Return (failure, (rows, next cursor, complete)) for the next listing page."""
        if walk.detected is not None:
            if walk.native_pages_left == 0:
                return walk.stop(cursor, "SEARCH_FILE_BUDGET_EXCEEDED"), None
            walk.native_pages_left -= 1
        time_left = (deadline_ms - wall_time_ms()) / 1000
        if time_left <= 0:
            return walk.stop(cursor, "SHARE_VERIFICATION_TIMEOUT"), None
        try:
            async with asyncio.timeout(time_left):
                rows, next_cursor, complete = await anext(pages)
        except TimeoutError:
            return walk.stop(cursor, "SHARE_VERIFICATION_TIMEOUT"), None
        except StopAsyncIteration:
            return walk.stop(cursor, "SHARE_PAGINATION_INCOMPLETE"), None
        except (MediaWorkflowError, NetdiskRapidError) as exc:
            return walk.stop(cursor, exc.code), None
        return None, (rows, next_cursor, complete)

    async def _add_row(self, walk: _ShareWalk, row: dict, parent: str, dirs: tuple, cursor) -> ExpandedShare | None:
        """Queue a listed directory or add a listed file; return a result only when the expansion must stop."""
        file_id, name = row["id"], row["name"]
        if not isinstance(file_id, str) or not file_id or not isinstance(name, str) or PurePosixPath(name).name != name or name in {"", ".", ".."}:
            return walk.stop(cursor, "SHARE_ENTRY_UNSUPPORTED")
        if file_id in walk.seen:
            return walk.stop(cursor, "SHARE_ENTRY_REPEATED")
        walk.seen.add(file_id)
        if row["is_dir"]:
            if len(walk.seen) >= walk.max_files + 512 or len(dirs) >= 64:
                return walk.stop(cursor, "SEARCH_FILE_BUDGET_EXCEEDED")
            walk.directories.append((file_id, (*dirs, name)))
            return None
        if len(walk.candidates) >= walk.max_files:
            return walk.stop(cursor, "SEARCH_FILE_BUDGET_EXCEEDED")
        walk.candidates.append(await self._candidate(walk, row, file_id, name, parent, dirs))
        return None

    async def _candidate(self, walk: _ShareWalk, row: dict, file_id: str, name: str, parent: str, dirs: tuple) -> SourceCandidate:
        hit, query = walk.hit, walk.query
        candidate_id = "leaf_" + sha256(f"{hit.hit_id}\0{file_id}".encode()).hexdigest()[:32]
        parsed = parse_media_name(name, tuple(dirs))
        evidence = (
            build_media_evidence(name, query, None, None, parent_names=tuple(dirs))
            if query
            else MediaEvidence(parsed.title, parsed.year, (), parsed.quality, 0, ())
        )
        secret_ref = walk.native_secret or hit.secret_ref
        source_ref = {"file_id": file_id, "name": name, "relative_path": "/".join((*dirs, name))}
        if walk.native_account:
            source_ref["parent_id"] = parent
        if locator := row.get("locator"):
            source_ref.update(share_id=locator.share_id, entry_ref=locator.entry_ref, entry_path=locator.entry_path)
            access = {"password": walk.credential.get("password")}
            if walk.scope_root_ref is not None:
                access["scope_root_ref"] = walk.scope_root_ref
                source_ref["scope_root_ref"] = walk.scope_root_ref
            secret_ref = await self.secrets.put(
                access,
                purpose=RESOURCE_SECRET_PURPOSE,
                owner_ref=candidate_id,
                created_at_ms=wall_time_ms(),
            )
        size = row.get("size")
        return SourceCandidate(
            candidate_id,
            hit.provider_id,
            source_ref,
            secret_ref,
            evidence,
            size if type(size) is int and size >= 0 else None,
            row.get("sha1"),
            hit.provenance,
        )

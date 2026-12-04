from __future__ import annotations

import asyncio
import inspect
import posixpath
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from httpx import HTTPError

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_connections.task_secrets import ShareAccessSecret
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, HashBundle, RapidShareEntry, RapidShareListing, RapidSharePage, TransferTaskRecord
from services.netdisk_rapid.native.content import ContentHandle, NativeTempResource, ResolvedNativeSource
from services.netdisk_rapid.native.models import SelectionPreview, SourceLocator, SourceRoot, SourceTreeEntry, SourceTreePage, scoped_source_identity
from services.netdisk_rapid.range_reader import HttpRangeReader

_SECRET_MARKERS = ("authorization", "cookie", "password", "secret", "token", "credential")
_ROOT_REFS = {"", "0", "/", "root"}
_ROOT_REF = "0"


@dataclass(frozen=True, slots=True)
class _GenericRefreshHint:
    payload: Mapping[str, object]


class _GenericContentHandle:
    def __init__(self, *, url: str, headers: Mapping[str, str], size: int, http_client: Any, allowed_hosts: set[str]) -> None:
        host = _allowed_download_host(url, allowed_hosts)
        self.size = size
        self.supports_range = True
        self._reader = HttpRangeReader(url, dict(headers), client=http_client, allowed_hosts={host})

    async def read_range(self, offset: int, length: int) -> bytes:
        return await self._reader.read_range(offset, length)

    async def iter_bytes(self, offset: int = 0) -> AsyncIterator[bytes]:
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0 or offset > self.size:
            raise NetdiskRapidError("SOURCE_RANGE_INVALID", "native content offset is invalid")
        position = offset
        while position < self.size:
            chunk = await self.read_range(position, min(1024 * 1024, self.size - position))
            if not chunk:
                raise NetdiskRapidError("SOURCE_RANGE_UNAVAILABLE", "native content ended before expected size")
            position += len(chunk)
            yield chunk


class GenericHttpSourceClient:
    """Semantic HTTP client used by the default native provider runtime."""

    request_method = "post"

    def __init__(self, transport: Any, provider: "GenericNativeSourceProvider") -> None:
        self.transport = transport
        self.provider = provider

    async def resolve_root(self, *, share_id: str, password: str | None, credential: CredentialPayload | None) -> Mapping[str, object]:
        raw = await self._request(self.provider.root_endpoint, self.provider._share_body(share_id, password), credential)
        return self.provider._root_result(raw)

    async def list_share(
        self,
        *,
        share_id: str,
        parent_ref: str,
        password: str | None,
        credential: CredentialPayload | None,
        cursor: str | None = None,
    ) -> Mapping[str, object]:
        raw = await self._request(self.provider.list_endpoint, self.provider._list_body(share_id, parent_ref, password, cursor), credential)
        return self.provider._list_result(raw)

    async def resolve(
        self,
        *,
        task: TransferTaskRecord,
        share_id: str,
        entry_ref: str,
        password: str | None,
        credential: CredentialPayload | None,
    ) -> Mapping[str, object]:
        raw = await self._request(self.provider.resolve_endpoint, self.provider._resolve_body(task, share_id, entry_ref, password), credential)
        if not isinstance(raw, Mapping):
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native resolve response is invalid")
        result = dict(raw)
        if not _text(result.get("name") or result.get("file_name")) or "size" not in result:
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native resolve metadata is incomplete")
        result.setdefault("identity", f"{self.provider.provider_id}:{share_id}:{entry_ref}")
        return result

    async def get_download_url(
        self,
        *,
        source: Mapping[str, object],
        password: str | None,
        credential: CredentialPayload | None,
    ) -> Mapping[str, object]:
        raw = await self._request(self.provider.download_endpoint, self.provider._download_body(source, password), credential)
        if not isinstance(raw, Mapping):
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "native download response is invalid")
        return self.provider._download_result(raw)

    async def _request(self, endpoint: str, body: Mapping[str, object], credential: CredentialPayload | None) -> object:
        method = getattr(self.transport, self.request_method, None)
        if not endpoint or not callable(method):
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", f"{self.provider.display_name} HTTP transport is unavailable")
        try:
            response = await _maybe_await(
                method(
                    endpoint,
                    json=dict(body),
                    headers=self.provider._credential_headers(credential),
                    follow_redirects=False,
                )
            )
        except NetdiskRapidError:
            raise
        except (HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", f"{self.provider.display_name} request failed") from exc
        status = getattr(response, "status_code", 200)
        if isinstance(status, int) and status >= 400:
            code = "NATIVE_AUTH_REQUIRED" if status in {401, 403} else "NATIVE_PROVIDER_UNAVAILABLE"
            raise NetdiskRapidError(code, f"{self.provider.display_name} request was rejected")
        try:
            parser = getattr(response, "json", None)
            raw = parser() if callable(parser) else response
            return await _maybe_await(raw)
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", f"{self.provider.display_name} returned invalid JSON") from exc


class GenericNativeSourceProvider:
    """Provider-neutral native source boundary backed by an injected API client.

    Provider integrations expose semantic methods (``list_share``, ``resolve`` and
    ``get_download_url``).  The adapter owns locator validation, pagination,
    response normalization, URL allowlisting and secret isolation.
    """

    provider_id = ""
    historical_provider_id = ""
    display_name = "网盘"
    allowed_download_hosts: tuple[str, ...] = ()
    requires_account = True
    content_handle_class = _GenericContentHandle
    source_client_class = GenericHttpSourceClient
    root_endpoint = ""
    list_endpoint = ""
    resolve_endpoint = ""
    download_endpoint = ""

    def __init__(
        self,
        *,
        client: Any | None = None,
        http_client: Any | None = None,
        client_factory: Any | None = None,
        credential_resolver: Any | None = None,
    ) -> None:
        self.client = client
        self.http_client = http_client
        self.client_factory = client_factory
        self.credential_resolver = credential_resolver
        self._http_source_client: Any | None = None
        self._factory_client: Any | None = None
        self._factory_client_lock = asyncio.Lock()

    async def resolve_root(self, share: DetectedShare, *, access_secret: ShareAccessSecret | None) -> SourceRoot:
        self._validate_share(share)
        async with self._credential_lease("share_read", None) as credential:
            scope = {"root_entry_ref": share.root_entry_ref} if share.root_entry_ref else {}
            raw = await self._call("resolve_root", share_id=share.share_id, password=_password(access_secret), credential=credential, **scope)
        if not isinstance(raw, Mapping):
            raw = {"entry_ref": "0", "entry_path": "/", "is_dir": True}
        entry_ref = _text(raw.get("entry_ref") or raw.get("id") or raw.get("ref")) or "0"
        if share.root_entry_ref and (entry_ref != share.root_entry_ref or raw.get("is_dir") is not True):
            raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "share scope is not a verified directory")
        entry_path = _safe_path(raw.get("entry_path") or raw.get("path") or "/")
        return SourceRoot(SourceLocator(self.provider_id, share.share_id, entry_ref, entry_path), bool(raw.get("is_dir", True)))

    async def list_share(
        self,
        share: DetectedShare,
        *,
        parent_ref: str | None,
        access_secret: ShareAccessSecret | None,
    ) -> RapidShareListing:
        entries = []
        total = None
        first = True
        async for page in self.iter_share_pages(share, parent_ref=parent_ref, access_secret=access_secret):
            if first:
                total = page.total
                first = False
            entries.extend(page.entries)
        return RapidShareListing(tuple(entries), total if total is not None else len(entries))

    async def iter_share_pages(
        self,
        share: DetectedShare,
        *,
        parent_ref: str | None,
        access_secret: ShareAccessSecret | None,
    ) -> AsyncIterator[RapidSharePage]:
        self._validate_share(share)
        cursor = None
        seen_cursors: set[str] = set()
        async with self._credential_lease("share_read", None) as credential:
            while True:
                items, next_cursor, total = await self._list_page(
                    share.share_id,
                    _parent_ref(parent_ref or share.root_entry_ref),
                    _password(access_secret),
                    credential,
                    cursor=cursor,
                    scoped=share.root_entry_ref is not None,
                )
                if next_cursor in seen_cursors:
                    raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native share listing cursor repeated")
                yield RapidSharePage(tuple(_rapid_entry(item) for item in items), next_cursor, total)
                if next_cursor is None:
                    return
                seen_cursors.add(next_cursor)
                cursor = next_cursor

    async def preview_selection(
        self,
        share: DetectedShare,
        *,
        entry_refs: tuple[str, ...] | list[str],
        recursive: bool,
        access_secret: ShareAccessSecret | None,
    ) -> SelectionPreview:
        self._validate_share(share)
        selected = _selected_refs(entry_refs)
        async with self._credential_lease("share_read", None) as credential:
            entries = await self._collect_selected(share.share_id, selected, recursive, _password(access_secret), credential, scope_root=share.root_entry_ref)
        files = tuple(entry for entry in entries if not entry.is_dir)
        return SelectionPreview(len(files), sum(entry.size for entry in files))

    async def expand_selection(
        self,
        locator: SourceLocator,
        *,
        cursor: str | None,
        page_size: int,
        access_secret: ShareAccessSecret | None,
    ) -> SourceTreePage:
        self._validate_locator(locator)
        limit = _page_size(page_size)
        start = _cursor_index(cursor)
        async with self._credential_lease("share_read", None) as credential:
            entries = await self._expand(locator, _password(access_secret), credential, scope_root=access_secret.scope_root_ref if access_secret else None)
        page = entries[start : start + limit]
        return SourceTreePage(tuple(page), str(start + limit) if start + limit < len(entries) else None)

    async def resolve(
        self,
        task: TransferTaskRecord,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ) -> ResolvedNativeSource:
        locator = self._task_locator(task)
        async with self._credential_lease(
            "share_read",
            credential,
            account_id=_text(getattr(task, "source_account_id", None)) or None,
        ) as active_credential:
            raw = await self._call(
                "resolve",
                task=task,
                share_id=locator.share_id,
                entry_ref=locator.entry_ref,
                password=_password(access_secret),
                credential=active_credential,
            )
        if not isinstance(raw, Mapping):
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native source response is invalid")
        name = _text(raw.get("name") or raw.get("file_name"))
        size = _integer(raw.get("size"), "NATIVE_SOURCE_RESPONSE_INVALID")
        identity = _text(raw.get("identity") or raw.get("source_identity")) or f"{self.provider_id}:{locator.share_id}:{locator.entry_ref}"
        sha1 = _normalize_hash(raw.get("sha1") or raw.get("hash"), 40)
        md5 = _normalize_hash(raw.get("md5"), 32)
        safe_payload = _safe_mapping(raw)
        safe_payload.setdefault("share_id", locator.share_id)
        safe_payload.setdefault("entry_ref", locator.entry_ref)
        if name == "":
            name = posixpath.basename(locator.entry_path.rstrip("/")) or locator.entry_ref
        return ResolvedNativeSource(
            provider_id=self.provider_id,
            identity=identity,
            name=name,
            size=size,
            hashes=HashBundle(sha1=sha1, md5=md5, provenance="native_share"),
            content=None,
            refresh_hint=_GenericRefreshHint(safe_payload),
        )

    async def refresh_content(
        self,
        source: ResolvedNativeSource,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ) -> ContentHandle:
        if source.provider_id != self.provider_id or not isinstance(getattr(source, "refresh_hint", None), _GenericRefreshHint):
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native source refresh metadata is invalid")
        payload = dict(source.refresh_hint.payload)
        url = _text(payload.get("download_url") or payload.get("downloadUrl") or payload.get("url"))
        headers = payload.get("download_headers") or payload.get("headers") or {}
        if not url:
            async with self._credential_lease("share_read", credential) as active_credential:
                raw = await self._call("get_download_url", source=payload, password=_password(access_secret), credential=active_credential)
            if isinstance(raw, Mapping):
                url = _text(raw.get("url") or raw.get("download_url") or raw.get("downloadUrl"))
                headers = raw.get("headers") or {}
        if not url or not isinstance(headers, Mapping):
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "native source download link is unavailable")
        http_client = self.http_client or await self._client()
        if http_client is None or not callable(getattr(http_client, "get", None)):
            raise NetdiskRapidError("NATIVE_DOWNLOAD_CAPABILITY_UNAVAILABLE", "native source HTTP transport is unavailable")
        return self.content_handle_class(
            url=url,
            headers={str(key): str(value) for key, value in headers.items()},
            size=source.size,
            http_client=http_client,
            allowed_hosts=set(self.allowed_download_hosts),
        )

    async def cleanup(
        self,
        resource: NativeTempResource | None,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ) -> None:
        if resource is None:
            return
        async with self._credential_lease("source_cleanup", credential) as active_credential:
            client = await self._client()
            if client is None:
                raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", f"{self.display_name} native client is unavailable")
            cleanup = getattr(client, "cleanup", None)
            if not callable(cleanup):
                raise NetdiskRapidError("NATIVE_CLEANUP_CAPABILITY_UNAVAILABLE", "native source cleanup is unavailable")
            await self._invoke(cleanup, resource=resource, password=_password(access_secret), credential=active_credential)

    async def _collect_selected(
        self,
        share_id: str,
        refs: tuple[str, ...],
        recursive: bool,
        password: str | None,
        credential: CredentialPayload | None,
        *,
        scope_root: str | None = None,
    ) -> tuple["_NormalizedEntry", ...]:
        output: list[_NormalizedEntry] = []
        seen: set[str] = set()
        visited_parents: set[str] = set()
        for ref in refs:
            if ref == scope_root:
                if not recursive:
                    continue
                queue = [ref]
            else:
                entry = await self._find_entry(share_id, ref, password, credential, scope_root=scope_root)
                if entry is None:
                    raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "native selection entry is unavailable")
                if entry.entry_id not in seen:
                    output.append(entry)
                    seen.add(entry.entry_id)
                if not recursive or not entry.is_dir:
                    continue
                queue = [entry.list_ref]
            while queue:
                parent_ref = _parent_ref(queue.pop(0))
                if parent_ref in visited_parents:
                    continue
                visited_parents.add(parent_ref)
                children = await self._list_selected_children(share_id, parent_ref, password, credential, scoped=scope_root is not None)
                for raw in children:
                    child = _normalized_entry(raw)
                    if child.entry_id in seen:
                        continue
                    seen.add(child.entry_id)
                    output.append(child)
                    if child.is_dir:
                        queue.append(child.list_ref)
        return tuple(output)

    async def _list_selected_children(
        self,
        share_id: str,
        parent_ref: str,
        password: str | None,
        credential: CredentialPayload | None,
        *,
        scoped: bool = False,
    ) -> tuple[object, ...]:
        children, next_cursor, _ = await self._list_page(share_id, parent_ref, password, credential, scoped=scoped)
        seen_cursors: set[str] = set()
        while next_cursor:
            if next_cursor in seen_cursors:
                raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native share listing cursor repeated")
            seen_cursors.add(next_cursor)
            more, following, _ = await self._list_page(share_id, parent_ref, password, credential, cursor=next_cursor, scoped=scoped)
            if following == next_cursor:
                raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native share listing cursor repeated")
            children = (*children, *more)
            next_cursor = following
        return children

    async def _expand(
        self, locator: SourceLocator, password: str | None, credential: CredentialPayload | None, *, scope_root: str | None = None
    ) -> tuple[SourceTreeEntry, ...]:
        root_ref = _parent_ref(locator.entry_ref)
        if scope_root and root_ref == "0":
            raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "share scope cannot read the whole share")
        if root_ref not in {"0", scope_root}:
            selected = await self._find_entry(locator.share_id, locator.entry_ref, password, credential, scope_root=scope_root)
            if selected is None:
                raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "native selection entry is unavailable")
            if not selected.is_dir:
                return (self._tree_entry(locator.share_id, selected, locator.entry_path, scope_root=scope_root),)
            root_ref = selected.list_ref
        output: list[SourceTreeEntry] = []
        queue: list[tuple[str, str]] = [(root_ref, locator.entry_path)]
        visited: set[str] = set()
        while queue:
            parent_ref, parent_path = queue.pop(0)
            if parent_ref in visited:
                continue
            visited.add(parent_ref)
            items, next_cursor, _ = await self._list_page(locator.share_id, parent_ref, password, credential, scoped=scope_root is not None)
            seen_cursors: set[str] = set()
            while next_cursor:
                if next_cursor in seen_cursors:
                    raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native share listing cursor repeated")
                seen_cursors.add(next_cursor)
                more, next_cursor, _ = await self._list_page(
                    locator.share_id, parent_ref, password, credential, cursor=next_cursor, scoped=scope_root is not None
                )
                items = (*items, *more)
            for raw in sorted((_normalized_entry(item) for item in items), key=lambda item: (item.name.casefold(), item.entry_id)):
                path = _child_path(parent_path, raw.name)
                if raw.is_dir:
                    queue.append((raw.list_ref, path))
                else:
                    output.append(self._tree_entry(locator.share_id, raw, path, scope_root=scope_root))
        return tuple(output)

    async def _find_entry(
        self, share_id: str, entry_ref: str, password: str | None, credential: CredentialPayload | None, *, scope_root: str | None = None
    ) -> "_NormalizedEntry | None":
        queue = [scope_root or _ROOT_REF]
        visited: set[str] = set()
        while queue:
            parent = queue.pop(0)
            if parent in visited:
                continue
            visited.add(parent)
            items, next_cursor, _ = await self._list_page(share_id, parent, password, credential, scoped=scope_root is not None)
            seen_cursors: set[str] = set()
            while next_cursor:
                if next_cursor in seen_cursors:
                    raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native share listing cursor repeated")
                seen_cursors.add(next_cursor)
                more, next_cursor, _ = await self._list_page(share_id, parent, password, credential, cursor=next_cursor, scoped=scope_root is not None)
                items = (*items, *more)
            for raw in items:
                entry = _normalized_entry(raw)
                if entry_ref in {entry.entry_id, entry.list_ref}:
                    return entry
                if entry.is_dir:
                    queue.append(entry.list_ref)
        return None

    async def _list_page(
        self,
        share_id: str,
        parent_ref: str,
        password: str | None,
        credential: CredentialPayload | None,
        *,
        cursor: str | None = None,
        scoped: bool = False,
    ) -> tuple[tuple[object, ...], str | None, int | None]:
        if scoped and _parent_ref(parent_ref) == _ROOT_REF:
            raise NetdiskRapidError("NATIVE_SELECTION_LOCATOR_NOT_FOUND", "share scope cannot read the whole share")
        scope = {"scoped": True} if scoped else {}
        raw = await self._call(
            "list_share",
            share_id=share_id,
            parent_ref=_parent_ref(parent_ref),
            password=password,
            credential=credential,
            cursor=cursor,
            **scope,
        )
        if isinstance(raw, Mapping):
            items = raw.get("items") or raw.get("entries") or raw.get("list") or ()
            next_cursor = raw.get("next_cursor") or raw.get("next") or raw.get("cursor")
            total = raw.get("total")
        else:
            items, next_cursor, total = raw, None, None
        if not isinstance(items, (list, tuple)):
            raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native share listing response is invalid")
        return tuple(items), _text(next_cursor) or None, total if isinstance(total, int) and not isinstance(total, bool) else None

    async def _call(self, name: str, **kwargs: object) -> object:
        client = await self._client()
        method = getattr(client, name, None) if client is not None else None
        if not callable(method):
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", f"{self.display_name} native client is unavailable")
        return await self._invoke(method, **kwargs)

    async def _invoke(self, method: Any, **kwargs: object) -> object:
        """Bind declared keyword arguments without swallowing internal errors."""
        try:
            signature = inspect.signature(method)
        except (TypeError, ValueError):
            return await _maybe_await(method(**kwargs))
        parameters = signature.parameters
        accepts_kwargs = any(item.kind is inspect.Parameter.VAR_KEYWORD for item in parameters.values())
        selected = kwargs if accepts_kwargs else {key: value for key, value in kwargs.items() if key in parameters}
        try:
            signature.bind(**selected)
        except TypeError as exc:
            raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", "native client method signature is incompatible") from exc
        return await _maybe_await(method(**selected))

    async def _client(self) -> Any | None:
        client = self.client
        if client is None and self.client_factory is not None:
            client = self._factory_client
            if client is None:
                async with self._factory_client_lock:
                    client = self._factory_client
                    if client is None:
                        client = self.client_factory()
                        client = await _maybe_await(client)
                        if client is not None:
                            self._factory_client = client
        client = await _maybe_await(client)
        if client is not None and not _is_semantic_client(client) and (callable(getattr(client, "post", None)) or callable(getattr(client, "get", None))):
            if self._http_source_client is None:
                self._http_source_client = self.source_client_class(client, self)
            client = self._http_source_client
        if client is None and self.http_client is not None:
            if self._http_source_client is None:
                self._http_source_client = self.source_client_class(self.http_client, self)
            client = self._http_source_client
        return client

    def _validate_share(self, share: DetectedShare) -> None:
        if share.provider not in {self.provider_id, self.historical_provider_id} or not _text(share.share_id):
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "native share locator is invalid")

    def _validate_locator(self, locator: SourceLocator) -> None:
        if locator.provider_id != self.provider_id:
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "native source provider does not match locator")

    def _task_locator(self, task: TransferTaskRecord) -> SourceLocator:
        if (
            task.source_type != "provider_share_entry"
            or task.provider not in {self.provider_id, self.historical_provider_id}
            or not _text(task.source_share_id)
            or not _text(task.source_entry_ref)
            or not _text(task.source_entry_path)
        ):
            raise NetdiskRapidError("NATIVE_LOCATOR_INVALID", "native task locator is incomplete")
        return SourceLocator(self.provider_id, str(task.source_share_id), str(task.source_entry_ref), str(task.source_entry_path))

    @asynccontextmanager
    async def _credential_lease(
        self,
        capability: str,
        explicit: CredentialPayload | None,
        *,
        account_id: str | None = None,
    ):
        from services.netdisk_connections.native_refresh import current_native_scope, native_credential_scope, native_refresh_store

        resolver = self.credential_resolver
        client = await self._client()
        recovery = getattr(client, "recover_native_credential", None)
        durable = callable(recovery) and native_refresh_store(resolver) is not None
        if explicit is not None:
            if durable:
                current = current_native_scope(explicit, provider_id=self.provider_id, account_id=account_id, store=native_refresh_store(resolver))
                owner = account_id or (current.account_id if current else None)
                if owner is None:
                    raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_OWNER_MISSING", "native credential has no account owner")
                cleanup = capability == "source_cleanup"
                async with native_credential_scope(resolver, owner, explicit=explicit, refresh_allowed=not cleanup, cleanup_only=cleanup) as scope:
                    if not cleanup:
                        await recovery(scope)
                    yield scope.credential
                return
            revision = await self._credential_revision(resolver, account_id)
            async with self._credential_scope(
                explicit,
                resolver=resolver,
                account_id=account_id,
                expected_revision=revision,
                pending_credential=explicit,
                allow_default_owner=False,
            ):
                yield explicit
            return
        if resolver is None:
            yield None
            return
        lease, account_id, expected_revision = await self._acquire_default_credential_lease(resolver, capability, durable, account_id)
        if lease is None:
            if self.requires_account:
                raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", f"{self.display_name} source account is unavailable")
            yield None
            return
        try:
            async with lease as credential:
                if durable:
                    scope = current_native_scope(credential, provider_id=self.provider_id, account_id=account_id, store=native_refresh_store(resolver))
                    if scope is None:
                        raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_OWNER_MISSING", "native credential scope is unavailable")
                    await recovery(scope)
                    yield scope.credential
                    return
                async with self._credential_scope(
                    credential,
                    resolver=resolver,
                    account_id=account_id,
                    expected_revision=expected_revision,
                    pending_credential=credential,
                ):
                    yield credential
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            if getattr(exc, "code", None) == "CREDENTIAL_REVISION_CONFLICT":
                raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "account credential refresh is in progress or requires recovery") from None
            raise

    async def _acquire_default_credential_lease(
        self,
        resolver: Any,
        capability: str,
        durable: bool,
        account_id: str | None,
    ) -> tuple[Any | None, str | None, int | None]:
        lease: Any | None = None
        expected_revision: int | None = None
        getter = getattr(resolver, "get_default_native_credential" if durable else "get_default_credential", None)
        if not self.requires_account and not durable:
            optional_getter = getattr(resolver, "get_optional_default_credential", None)
            if callable(optional_getter):
                getter = optional_getter
        if callable(getter):
            lease = getter(self.provider_id, capability=capability)
        else:
            default_getter = getattr(resolver, "get_provider_default", None)
            lease_factory = getattr(resolver, "lease", None)
            if callable(default_getter) and callable(lease_factory):
                account_id = await _maybe_await(default_getter(self.provider_id))
                if account_id:
                    account_id = str(account_id)
                    expected_revision = await self._credential_revision(resolver, account_id)
                    revision_lease = getattr(resolver, "lease_for_revision", None)
                    if durable:
                        from services.netdisk_connections.native_refresh import native_credential_lease

                        lease = native_credential_lease(resolver, account_id, expected_revision=expected_revision)
                    else:
                        lease = (
                            revision_lease(account_id, expected_revision=expected_revision)
                            if callable(revision_lease) and expected_revision is not None
                            else lease_factory(account_id)
                        )
        lease = await _maybe_await(lease)
        if lease is None:
            return None, account_id, expected_revision
        account_id = _text(getattr(lease, "account_id", None)) or account_id
        raw_revision = getattr(lease, "credential_revision", None)
        if isinstance(raw_revision, int) and not isinstance(raw_revision, bool) and raw_revision > 0:
            expected_revision = raw_revision
        if expected_revision is None:
            expected_revision = await self._credential_revision(resolver, account_id)
        return lease, account_id, expected_revision

    @asynccontextmanager
    async def _credential_scope(
        self,
        credential: CredentialPayload | None,
        *,
        resolver: Any | None,
        account_id: str | None,
        expected_revision: int | None,
        pending_credential: CredentialPayload | None = None,
        allow_default_owner: bool = True,
    ):
        body_error: BaseException | None = None
        try:
            yield credential
        except BaseException as exc:
            body_error = exc
            raise
        finally:
            try:
                await self._persist_pending_credential_update(
                    resolver=resolver,
                    account_id=account_id,
                    expected_revision=expected_revision,
                    credential=pending_credential if pending_credential is not None else credential,
                    allow_default_owner=allow_default_owner,
                )
            except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
                if body_error is not None:
                    body_error.add_note("native credential refresh persistence also failed")
                else:
                    if isinstance(exc, NetdiskRapidError):
                        raise
                    raise NetdiskRapidError(
                        "NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED",
                        f"{self.display_name} refreshed credential could not be persisted",
                    ) from exc

    async def _credential_revision(self, resolver: Any | None, account_id: str | None) -> int | None:
        if resolver is None or not account_id:
            return None
        get_account = getattr(resolver, "get_account", None)
        if not callable(get_account):
            store = getattr(resolver, "store", None)
            get_account = getattr(store, "get_account", None)
        if not callable(get_account):
            return None
        try:
            account = await _maybe_await(get_account(account_id))
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            raise NetdiskRapidError(
                "NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED",
                f"{self.display_name} credential revision is unavailable",
            ) from exc
        revision = getattr(account, "credential_revision", None)
        if isinstance(revision, int) and not isinstance(revision, bool) and revision > 0:
            return revision
        return None

    async def _persist_pending_credential_update(
        self,
        *,
        resolver: Any | None,
        account_id: str | None,
        expected_revision: int | None,
        credential: CredentialPayload | None = None,
        allow_default_owner: bool = True,
    ) -> None:
        client = await self._client()
        pending_reader = getattr(client, "pending_credential_update", None)
        if not callable(pending_reader):
            return
        pending = await _maybe_await(_read_pending_update(pending_reader, credential))
        if pending is None:
            return
        if not isinstance(pending, CredentialPayload):
            raise NetdiskRapidError(
                "NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED",
                f"{self.display_name} refreshed credential is invalid",
            )
        # A directly injected wire client can intentionally own persistence.
        # Runtime-managed providers always supply both resolver and account.
        if resolver is None:
            return
        account_id, expected_revision = await self._pending_credential_owner(resolver, account_id, expected_revision, allow_default_owner)
        writer = getattr(resolver, "update_credential", None)
        if not callable(writer):
            store = getattr(resolver, "store", None)
            writer = getattr(store, "update_credential", None)
        if not callable(writer):
            raise NetdiskRapidError(
                "NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED",
                f"{self.display_name} credential store is read-only",
            )
        try:
            await _maybe_await(writer(account_id, expected_revision, pending))
        except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            if getattr(exc, "code", None) == "CREDENTIAL_REVISION_CONFLICT":
                raise NetdiskRapidError(
                    "NATIVE_CREDENTIAL_REFRESH_CONFLICT",
                    f"{self.display_name} credential changed while its refresh was being persisted",
                ) from exc
            raise NetdiskRapidError(
                "NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED",
                f"{self.display_name} refreshed credential could not be persisted",
            ) from exc
        confirmer = getattr(client, "confirm_credential_update", None)
        if callable(confirmer):
            await _maybe_await(confirmer(pending))

    async def _pending_credential_owner(
        self,
        resolver: Any,
        account_id: str | None,
        expected_revision: int | None,
        allow_default_owner: bool,
    ) -> tuple[str, int]:
        if not account_id and allow_default_owner:
            default_getter = getattr(resolver, "get_provider_default", None)
            if callable(default_getter):
                account_id = _text(await _maybe_await(default_getter(self.provider_id))) or None
        if not account_id:
            raise NetdiskRapidError(
                "NATIVE_CREDENTIAL_REFRESH_OWNER_MISSING",
                f"{self.display_name} refreshed credential has no account owner",
            )
        if expected_revision is None:
            expected_revision = await self._credential_revision(resolver, account_id)
        if expected_revision is None:
            raise NetdiskRapidError(
                "NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED",
                f"{self.display_name} credential revision is unavailable",
            )
        return account_id, expected_revision

    def _share_body(self, share_id: str, password: str | None) -> Mapping[str, object]:
        return {"share_id": share_id, "share_pwd": password or ""}

    def _list_body(self, share_id: str, parent_ref: str, password: str | None, cursor: str | None) -> Mapping[str, object]:
        body: dict[str, object] = {"share_id": share_id, "parent_ref": parent_ref, "share_pwd": password or "", "limit": 100}
        if cursor:
            body["cursor"] = cursor
        return body

    def _resolve_body(self, task: TransferTaskRecord, share_id: str, entry_ref: str, password: str | None) -> Mapping[str, object]:
        return {"share_id": share_id, "entry_ref": entry_ref, "share_pwd": password or "", "path": task.source_entry_path}

    def _download_body(self, source: Mapping[str, object], password: str | None) -> Mapping[str, object]:
        return {
            "share_id": source.get("share_id") or source.get("shareId"),
            "entry_ref": source.get("entry_ref") or source.get("file_id") or source.get("fileId"),
            "share_pwd": password or "",
        }

    def _root_result(self, raw: object) -> Mapping[str, object]:
        if not isinstance(raw, Mapping):
            return {"entry_ref": _ROOT_REF, "entry_path": "/", "is_dir": True}
        nested = raw.get("data") if isinstance(raw.get("data"), Mapping) else raw
        if isinstance(nested.get("file_info"), Mapping):
            nested = nested["file_info"]
        result = dict(nested)
        result.setdefault("entry_ref", result.get("file_id") or result.get("id") or _ROOT_REF)
        result.setdefault("entry_path", result.get("path") or "/")
        result.setdefault("is_dir", result.get("is_directory", result.get("is_dir", True)))
        return result

    def _list_result(self, raw: object) -> Mapping[str, object]:
        if not isinstance(raw, Mapping):
            return {"items": raw}
        nested = raw.get("data") if isinstance(raw.get("data"), Mapping) else raw
        items = nested.get("items") or nested.get("entries") or nested.get("list") or nested.get("files") or ()
        return {
            "items": items,
            "next_cursor": nested.get("next_cursor") or nested.get("next") or nested.get("cursor") or nested.get("marker"),
            "total": nested.get("total") or nested.get("total_count"),
        }

    def _download_result(self, raw: Mapping[str, object]) -> Mapping[str, object]:
        nested = raw.get("data") if isinstance(raw.get("data"), Mapping) else raw
        result = dict(nested)
        if "url" not in result:
            result["url"] = result.get("download_url") or result.get("downloadUrl") or result.get("dlink")
        return result

    def _credential_headers(self, credential: CredentialPayload | None) -> dict[str, str]:
        values = credential.values if credential is not None else {}
        headers = {"Accept": "application/json", "User-Agent": "SubNotifyHub/2"}
        token = _text(values.get("access_token") or values.get("refresh_token"))
        cookie = _text(values.get("cookie"))
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if cookie:
            headers["Cookie"] = cookie
        if values.get("client_id") and values.get("client_secret"):
            headers["X-Client-Id"] = _text(values.get("client_id"))
            headers["X-Client-Secret"] = _text(values.get("client_secret"))
        return headers

    def _tree_entry(self, share_id: str, entry: "_NormalizedEntry", path: str, *, scope_root: str | None = None) -> SourceTreeEntry:
        return SourceTreeEntry(
            provider_id=self.provider_id,
            identity=scoped_source_identity(f"{self.provider_id}:{share_id}:{entry.entry_id}", scope_root),
            entry_ref=entry.entry_id,
            entry_path=path,
            name=entry.name,
            size=entry.size,
            is_dir=entry.is_dir,
        )


@dataclass(frozen=True, slots=True)
class _NormalizedEntry:
    entry_id: str
    name: str
    size: int
    is_dir: bool
    list_ref: str
    sha1: str | None = None
    md5: str | None = None


def _normalized_entry(raw: object) -> _NormalizedEntry:
    if not isinstance(raw, Mapping):
        raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native share entry is invalid")
    entry_id = _text(raw.get("id") or raw.get("ref") or raw.get("entry_ref") or raw.get("file_id") or raw.get("fileId") or raw.get("fid"))
    name = _text(raw.get("name") or raw.get("file_name") or raw.get("fileName"))
    if not entry_id or not name:
        raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native share entry is incomplete")
    size = _integer(raw.get("size", 0), "NATIVE_SOURCE_RESPONSE_INVALID")
    is_dir = _directory_flag(raw)
    list_ref = _text(raw.get("list_ref")) or entry_id
    return _NormalizedEntry(entry_id, name, size, is_dir, list_ref, _normalize_hash(raw.get("sha1"), 40), _normalize_hash(raw.get("md5"), 32))


def _rapid_entry(raw: object) -> RapidShareEntry:
    entry = _normalized_entry(raw)
    return RapidShareEntry(entry.name, entry.size, entry.is_dir, entry.list_ref if entry.is_dir else entry.entry_id)


def _safe_mapping(raw: Mapping[str, object]) -> dict[str, object]:
    return {str(key): _safe_value(value) for key, value in raw.items() if not any(marker in str(key).lower() for marker in _SECRET_MARKERS)}


def _safe_value(value: object) -> object:
    if isinstance(value, Mapping):
        return _safe_mapping(value)
    if isinstance(value, (list, tuple)):
        return tuple(_safe_value(item) for item in value)
    return value


def _is_semantic_client(client: Any) -> bool:
    return any(callable(getattr(client, name, None)) for name in ("resolve_root", "list_share", "resolve", "get_download_url"))


def _text(value: object) -> str:
    return str(value or "").strip()


def _integer(value: object, code: str) -> int:
    if isinstance(value, bool):
        raise NetdiskRapidError(code, "native source size is invalid")
    if isinstance(value, int):
        if value < 0:
            raise NetdiskRapidError(code, "native source size is invalid")
        return value
    if isinstance(value, str):
        normalized = value.strip()
        if normalized and normalized.isascii() and normalized.isdecimal():
            return int(normalized)
    raise NetdiskRapidError(code, "native source size is invalid")


def _directory_flag(raw: Mapping[str, object]) -> bool:
    for key in ("is_dir", "dir", "is_directory", "isDirectory"):
        if key in raw:
            return _boolean(raw[key])
    value = _text(raw.get("type")).casefold()
    if value in {"folder", "directory", "dir"}:
        return True
    if value in {"file", "object", "document", ""}:
        return False
    raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native share entry directory flag is invalid")


def _boolean(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"1", "true", "yes", "y", "on", "folder", "directory", "dir"}:
            return True
        if normalized in {"0", "false", "no", "n", "off", "file", "object", "document", ""}:
            return False
    raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native share entry boolean flag is invalid")


def _normalize_hash(value: object, length: int) -> str | None:
    normalized = _text(value).upper()
    return normalized if len(normalized) == length and all(char in "0123456789ABCDEF" for char in normalized) else None


def _password(secret: ShareAccessSecret | None) -> str | None:
    return None if secret is None else secret.password


def _parent_ref(value: str | None) -> str:
    normalized = _text(value)
    return "0" if normalized.casefold() in _ROOT_REFS else normalized


def _selected_refs(values: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    selected = tuple(dict.fromkeys(_text(value) for value in values if _text(value)))
    if not selected:
        raise NetdiskRapidError("RAPID_TARGETS_REQUIRED", "native source selection is empty")
    return selected


def _page_size(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise NetdiskRapidError("NATIVE_SELECTION_CURSOR_INVALID", "native selection page size is invalid")
    return min(value, 500)


def _cursor_index(cursor: str | None) -> int:
    if cursor in (None, ""):
        return 0
    try:
        result = int(str(cursor))
    except (TypeError, ValueError):
        raise NetdiskRapidError("NATIVE_SELECTION_CURSOR_INVALID", "native selection cursor is invalid") from None
    if result < 0:
        raise NetdiskRapidError("NATIVE_SELECTION_CURSOR_INVALID", "native selection cursor is invalid")
    return result


def _safe_path(value: object) -> str:
    path = _text(value) or "/"
    if not path.startswith("/") or "//" in path or any(part in {".", ".."} for part in path.split("/")):
        raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native source path is invalid")
    return path


def _child_path(parent: str, name: str) -> str:
    segment = _text(name)
    if not segment or segment in {".", ".."} or "/" in segment or "\\" in segment or any(ord(char) < 32 for char in segment):
        raise NetdiskRapidError("NATIVE_SOURCE_RESPONSE_INVALID", "native source entry name is invalid")
    return posixpath.join(parent.rstrip("/") or "/", segment)


def _allowed_download_host(url: str, allowed_hosts: set[str]) -> str:
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").rstrip(".").lower()
        port = parsed.port
    except ValueError as exc:
        raise NetdiskRapidError("SOURCE_URL_BLOCKED", "native source URL is not allowed") from exc
    if parsed.scheme != "https" or not host or parsed.username is not None or parsed.password is not None or port not in (None, 443):
        raise NetdiskRapidError("SOURCE_URL_BLOCKED", "native source URL is not allowed")
    if allowed_hosts and not any(host == item or host.endswith(item if item.startswith(".") else f".{item}") for item in allowed_hosts):
        raise NetdiskRapidError("SOURCE_URL_BLOCKED", "native source URL host is not allowed")
    return host


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


def _read_pending_update(reader: Any, credential: CredentialPayload | None) -> Any:
    """Read a keyed pending update while supporting older zero-arg clients."""

    if credential is not None:
        try:
            parameters = inspect.signature(reader).parameters
        except (TypeError, ValueError):
            parameters = None
        if parameters is not None:
            accepts_positional = any(
                parameter.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD) for parameter in parameters.values()
            ) or any(parameter.kind is inspect.Parameter.VAR_POSITIONAL for parameter in parameters.values())
            if accepts_positional:
                return reader(credential)
            return reader()
        return reader(credential)
    return reader()


__all__ = ["GenericHttpSourceClient", "GenericNativeSourceProvider"]

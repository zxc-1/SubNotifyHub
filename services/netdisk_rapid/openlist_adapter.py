from __future__ import annotations

import hashlib
import inspect
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import HashBundle, OpenListInput, ProviderMetadataBundle, RangeReader, SourceCapability, SourceObject
from services.netdisk_rapid.openlist_client import OpenListPage
from services.netdisk_rapid.provider_hash_bridge import ProviderHashBridge
from services.netdisk_rapid.range_reader import HttpRangeReader


class OpenListAdapter:
    def __init__(
        self,
        *,
        base_url: str,
        token: str,
        api_client: Any,
        http_client: Any | None = None,
        storage_key: str = "default",
        dynamic_storage_gateway: Any | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.api_client = api_client
        self.http_client = http_client
        self.storage_key = storage_key
        self.dynamic_storage_gateway = dynamic_storage_gateway or api_client
        self.base_url_hash = hashlib.sha256(self.base_url.encode("utf-8")).hexdigest()[:16]
        self.hash_bridge = ProviderHashBridge()

    async def object_for_input(self, source: OpenListInput) -> SourceObject:
        if source.kind == "path" and source.path is not None:
            if not isinstance(source.path, str):
                raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList path input path is required")
            path = source.path.strip()
            if not path:
                raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList path input path is required")
            return self.source_object_from_item(path, await maybe_await(self.api_client.get_path_item(path)), identity_kind="path")
        if source.kind == "share" and source.share_id is not None:
            if not isinstance(source.share_id, str):
                raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList share input share_id is required")
            share_id = source.share_id.strip()
            if not share_id:
                raise NetdiskRapidError("OPENLIST_REQUEST_INVALID", "OpenList share input share_id is required")
            password = self._optional_str(source.password) if source.password is not None else None
            entry_path = self._optional_str(source.path) if source.path is not None else None
            item = await self._get_share_item(share_id, password, entry_path)
            if self._to_bool(item.get("is_dir")):
                raise NetdiskRapidError("SOURCE_SHARE_ENTRY_REQUIRED" if not entry_path else "SOURCE_IS_DIRECTORY", "OpenList share entry must be a file")
            return self.source_object_from_item(entry_path or f"share:{share_id}", item, identity_kind="share", share_id=share_id)
        raise ValueError(f"unsupported OpenList input: {source}")

    async def list_directory(self, path: str, *, per_page: int = 100) -> list[SourceObject]:
        page_no = 1
        children: list[SourceObject] = []
        while True:
            raw = await self._list_path(path, page=page_no, per_page=per_page)
            if isinstance(raw, OpenListPage):
                items = raw.items
                has_more = raw.has_more is True
            else:
                if raw is None or isinstance(raw, bool) or isinstance(raw, Mapping) or isinstance(raw, (str, bytes, bytearray)):
                    raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList list response items are invalid")
                try:
                    items = tuple(raw)
                except TypeError as exc:
                    raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList list response items are invalid") from exc
                has_more = False
            for item in items:
                if not isinstance(item, Mapping):
                    raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList list response items are invalid")
                item_dict = dict(item)
                children.append(self.source_object_from_item(self._item_path(item_dict.get("path"), path), item_dict, identity_kind="path"))
            if not has_more:
                return children
            page_no += 1

    def source_object_from_item(
        self,
        path: str,
        item: dict[str, object],
        *,
        identity_kind: str = "path",
        share_id: str | None = None,
    ) -> SourceObject:
        if not isinstance(item, Mapping):
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList item response is invalid")
        item = dict(item)
        size = self._to_int(item.get("size"))
        if size < 0:
            raise NetdiskRapidError("SOURCE_METADATA_INVALID", "OpenList item size is invalid")
        normalized_path = self._normalize_path(self._item_path(item.get("path"), path))
        link_url = self._download_url(item.get("raw_url"), item.get("url"))
        is_dir = self._to_bool(item.get("is_dir"))
        provider_meta = self.hash_bridge.from_openlist_item(item)
        file_id = provider_meta.file_id or self._optional_str(item.get("id")) or self._optional_str(item.get("file_id"))
        identity = self._identity(identity_kind, normalized_path, size, share_id=share_id, file_id=file_id)
        return SourceObject(
            provider=provider_meta.provider,
            identity=identity,
            path=normalized_path,
            name=self._item_name(item.get("name"), normalized_path),
            size=size,
            is_dir=is_dir,
            hashes=provider_meta.hashes,
            capability=SourceCapability(can_list=is_dir, can_read_range=bool(link_url), can_get_download_link=bool(link_url)),
            link_url=link_url,
            link_headers=self._link_headers(item),
            provider_metadata=ProviderMetadataBundle(
                file_id=provider_meta.file_id,
                pickcode=provider_meta.pickcode,
                gcid=provider_meta.gcid,
                raw=provider_meta.raw,
            ),
        )

    async def refresh_directory(self, path: str) -> None:
        await maybe_await(self.api_client.list_path(path, page=1, per_page=100, refresh=True))

    async def range_reader_for(self, source: SourceObject) -> RangeReader | None:
        if source.link_url is None:
            return None
        return await self.range_reader_from_link(source.link_url, source.link_headers)

    async def refresh_source(self, source: SourceObject) -> SourceObject:
        item = await maybe_await(self.api_client.get_path_item(source.path))
        return self.source_object_from_item(source.path, item, identity_kind="path")

    async def create_temporary_storage(self, detected) -> object:
        return await maybe_await(self.dynamic_storage_gateway.create_temporary_storage(detected))

    async def get_dynamic_share_item(self, temporary) -> dict[str, object]:
        return await maybe_await(self.dynamic_storage_gateway.get_dynamic_share_item(temporary))

    async def delete_temporary_storage(self, temporary) -> None:
        await maybe_await(self.dynamic_storage_gateway.delete_temporary_storage(temporary))

    async def range_reader_from_link(self, url: str, headers: dict[str, str]) -> RangeReader | None:
        if self.http_client is None:
            return None
        trusted_host = urlparse(self.base_url).hostname
        allowed_hosts = {trusted_host} if trusted_host else set()
        return HttpRangeReader(url, headers, client=self.http_client, allowed_hosts=allowed_hosts)

    async def _get_share_item(self, share_id: str, password: str | None, entry_path: str | None) -> dict[str, object]:
        get_share_item = self.api_client.get_share_item
        if self._supports_share_entry_path(get_share_item):
            return await maybe_await(get_share_item(share_id, password, entry_path))
        return await maybe_await(get_share_item(share_id, password))

    async def _list_path(self, path: str, *, page: int, per_page: int):
        list_path = self.api_client.list_path
        if self._supports_list_pagination(list_path):
            return await maybe_await(list_path(path, page=page, per_page=per_page))
        return await maybe_await(list_path(path))

    def _supports_share_entry_path(self, method: Any) -> bool:
        signature = self._call_signature(method)
        if signature is None:
            return True
        parameters = tuple(signature.parameters.values())
        if any(parameter.kind in {inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD} for parameter in parameters):
            return True
        positional_kinds = {inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD}
        return len([parameter for parameter in parameters if parameter.kind in positional_kinds]) >= 3

    def _supports_list_pagination(self, method: Any) -> bool:
        signature = self._call_signature(method)
        if signature is None:
            return True
        parameters = tuple(signature.parameters.values())
        if any(parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters):
            return True
        parameter_names = set(signature.parameters)
        return {"page", "per_page"} <= parameter_names

    def _call_signature(self, method: Any) -> inspect.Signature | None:
        try:
            return inspect.signature(method)
        except (TypeError, ValueError):
            return None

    def _identity(self, kind: str, path: str, size: int, *, share_id: str | None, file_id: str | None) -> str:
        if kind == "share":
            selected = file_id or path
            return f"openlist:share:{self.base_url_hash}:{share_id}:{selected}:{size}"
        return f"openlist:path:{self.base_url_hash}:{self.storage_key}:{path}:{size}"

    def _parse_hashinfo(self, raw: object) -> HashBundle:
        values: dict[str, str] = {}
        if isinstance(raw, dict):
            values = {key.strip().lower(): value for key, value in raw.items() if isinstance(key, str) and key.strip() and isinstance(value, str)}
        elif isinstance(raw, str):
            for part in str(raw or "").replace(",", " ").split():
                if ":" not in part:
                    continue
                key, value = part.split(":", 1)
                text_key = key.strip().lower()
                if text_key:
                    values[text_key] = value.strip()
        return HashBundle(
            sha1=self._normalize_sha1(values.get("sha1")),
            md5=self._normalize_md5(values.get("md5")),
            provider_hash={key: value for key, value in values.items() if key not in {"sha1", "md5"}},
            provenance="openlist",
        )

    def _hashinfo_payload(self, item: dict[str, object]) -> object:
        for key in ("hashinfo", "hash_info", "hashes"):
            value = item.get(key)
            if isinstance(value, dict) and any(
                isinstance(hash_key, str) and hash_key.strip() and isinstance(hash_value, str) for hash_key, hash_value in value.items()
            ):
                return value
            if isinstance(value, str) and value.strip():
                return value
        return ""

    def _normalize_sha1(self, value: str | None) -> str | None:
        normalized = (value or "").strip().upper()
        if len(normalized) != 40:
            return None
        return normalized if all(ch in "0123456789ABCDEF" for ch in normalized) else None

    def _normalize_md5(self, value: str | None) -> str | None:
        normalized = (value or "").strip().lower()
        if len(normalized) != 32:
            return None
        return normalized if all(ch in "0123456789abcdef" for ch in normalized) else None

    def _to_int(self, value: object) -> int:
        if value is None:
            return 0
        if isinstance(value, bool):
            return -1
        if isinstance(value, int | str):
            try:
                return int(value)
            except (TypeError, ValueError):
                return -1
        return -1

    def _to_bool(self, value: object) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value != 0
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return False

    def _to_headers(self, value: object) -> dict[str, str]:
        if not isinstance(value, dict):
            return {}
        headers: dict[str, str] = {}
        for key, header_value in value.items():
            if not isinstance(key, str) or not isinstance(header_value, str):
                continue
            header_key = key.strip()
            if not header_key:
                continue
            headers[header_key] = header_value
        return headers

    def _link_headers(self, item: dict[str, object]) -> dict[str, str]:
        for key in ("headers", "header"):
            headers = self._to_headers(item.get(key))
            if headers:
                return headers
        return {}

    def _download_url(self, raw_url: object, url: object) -> str | None:
        for value in (raw_url, url):
            if not isinstance(value, str):
                continue
            text = value.strip()
            if text:
                return text
        return None

    def _normalize_path(self, path: str) -> str:
        text = path.strip() or "/"
        return text if text.startswith("/") or text.startswith("share:") else "/" + text

    def _item_path(self, value: object, default: str) -> str:
        if not isinstance(value, str):
            return default
        return value if value.strip() else default

    def _item_name(self, value: object, normalized_path: str) -> str:
        if not isinstance(value, str):
            return normalized_path.rsplit("/", 1)[-1]
        text = value.strip()
        return text or normalized_path.rsplit("/", 1)[-1]

    def _optional_str(self, value: object) -> str | None:
        if not isinstance(value, str):
            return None
        text = value.strip()
        return text or None

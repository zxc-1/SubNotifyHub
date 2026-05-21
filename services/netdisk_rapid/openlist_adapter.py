from __future__ import annotations

import hashlib
from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import HashBundle, OpenListInput, RangeReader, SourceCapability, SourceObject
from services.netdisk_rapid.openlist_client import OpenListPage
from services.netdisk_rapid.range_reader import HttpRangeReader


class OpenListAdapter:
    def __init__(self, *, base_url: str, token: str, api_client: Any, http_client: Any | None = None, storage_key: str = "default") -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.api_client = api_client
        self.http_client = http_client
        self.storage_key = storage_key
        self.base_url_hash = hashlib.sha256(self.base_url.encode("utf-8")).hexdigest()[:16]

    async def object_for_input(self, source: OpenListInput) -> SourceObject:
        if source.kind == "path" and source.path is not None:
            return self.source_object_from_item(source.path, await maybe_await(self.api_client.get_path_item(source.path)), identity_kind="path")
        if source.kind == "share" and source.share_id is not None:
            item = await self._get_share_item(source.share_id, source.password, source.path)
            if bool(item.get("is_dir")):
                raise NetdiskRapidError("SOURCE_SHARE_ENTRY_REQUIRED" if not source.path else "SOURCE_IS_DIRECTORY", "OpenList share entry must be a file")
            return self.source_object_from_item(source.path or f"share:{source.share_id}", item, identity_kind="share", share_id=source.share_id)
        raise ValueError(f"unsupported OpenList input: {source}")

    async def list_directory(self, path: str, *, per_page: int = 100) -> list[SourceObject]:
        page_no = 1
        children: list[SourceObject] = []
        while True:
            raw = await self._list_path(path, page=page_no, per_page=per_page)
            if isinstance(raw, OpenListPage):
                items = raw.items
                has_more = bool(raw.has_more)
            else:
                items = tuple(raw)
                has_more = False
            children.extend(self.source_object_from_item(str(item.get("path") or path), item, identity_kind="path") for item in items)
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
        size = self._to_int(item.get("size"))
        if size < 0:
            raise NetdiskRapidError("SOURCE_METADATA_INVALID", "OpenList item size is invalid")
        normalized_path = self._normalize_path(str(item.get("path") or path))
        link_url = str(item.get("raw_url") or item.get("url") or "") or None
        is_dir = bool(item.get("is_dir"))
        identity = self._identity(identity_kind, normalized_path, size, share_id=share_id, file_id=self._optional_str(item.get("id") or item.get("file_id")))
        return SourceObject(
            provider="openlist",
            identity=identity,
            path=normalized_path,
            name=str(item.get("name") or normalized_path.rsplit("/", 1)[-1]),
            size=size,
            is_dir=is_dir,
            hashes=self._parse_hashinfo(item.get("hashinfo") or item.get("hash_info") or item.get("hashes") or ""),
            capability=SourceCapability(can_list=is_dir, can_read_range=bool(link_url), can_get_download_link=bool(link_url)),
            link_url=link_url,
            link_headers=self._to_headers(item.get("headers") or item.get("header")),
        )

    async def range_reader_for(self, source: SourceObject) -> RangeReader | None:
        if source.link_url is None:
            return None
        return await self.range_reader_from_link(source.link_url, source.link_headers)

    async def refresh_source(self, source: SourceObject) -> SourceObject:
        item = await maybe_await(self.api_client.get_path_item(source.path))
        return self.source_object_from_item(source.path, item, identity_kind="path")

    async def create_temporary_storage(self, detected) -> object:
        return await maybe_await(self.api_client.create_temporary_storage(detected))

    async def get_dynamic_share_item(self, temporary) -> dict[str, object]:
        return await maybe_await(self.api_client.get_dynamic_share_item(temporary))

    async def delete_temporary_storage(self, temporary) -> None:
        await maybe_await(self.api_client.delete_temporary_storage(temporary))

    async def range_reader_from_link(self, url: str, headers: dict[str, str]) -> RangeReader | None:
        if self.http_client is None:
            return None
        return HttpRangeReader(url, headers, client=self.http_client)

    async def _get_share_item(self, share_id: str, password: str | None, entry_path: str | None) -> dict[str, object]:
        try:
            return await maybe_await(self.api_client.get_share_item(share_id, password, entry_path))
        except TypeError:
            return await maybe_await(self.api_client.get_share_item(share_id, password))

    async def _list_path(self, path: str, *, page: int, per_page: int):
        try:
            return await maybe_await(self.api_client.list_path(path, page=page, per_page=per_page))
        except TypeError:
            return await maybe_await(self.api_client.list_path(path))

    def _identity(self, kind: str, path: str, size: int, *, share_id: str | None, file_id: str | None) -> str:
        if kind == "share":
            selected = file_id or path
            return f"openlist:share:{self.base_url_hash}:{share_id}:{selected}:{size}"
        return f"openlist:path:{self.base_url_hash}:{self.storage_key}:{path}:{size}"

    def _parse_hashinfo(self, raw: object) -> HashBundle:
        values: dict[str, str] = {}
        if isinstance(raw, dict):
            values = {str(key).lower(): str(value) for key, value in raw.items()}
        else:
            for part in str(raw or "").replace(",", " ").split():
                if ":" not in part:
                    continue
                key, value = part.split(":", 1)
                values[key.strip().lower()] = value.strip()
        return HashBundle(
            sha1=self._normalize_sha1(values.get("sha1")),
            md5=self._normalize_md5(values.get("md5")),
            provider_hash={key: value for key, value in values.items() if key not in {"sha1", "md5"}},
            provenance="openlist",
        )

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
        if isinstance(value, int | str):
            return int(value)
        return 0

    def _to_headers(self, value: object) -> dict[str, str]:
        if not isinstance(value, dict):
            return {}
        return {str(key): str(header_value) for key, header_value in value.items()}

    def _normalize_path(self, path: str) -> str:
        text = path.strip() or "/"
        return text if text.startswith("/") or text.startswith("share:") else "/" + text

    def _optional_str(self, value: object) -> str | None:
        text = str(value or "").strip()
        return text or None

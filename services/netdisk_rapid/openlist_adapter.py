from __future__ import annotations

from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.models import HashBundle, OpenListInput, RangeReader, SourceCapability, SourceObject
from services.netdisk_rapid.range_reader import HttpRangeReader


class OpenListAdapter:
    def __init__(self, *, base_url: str, token: str, api_client: Any, http_client: Any | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.api_client = api_client
        self.http_client = http_client

    async def object_for_input(self, source: OpenListInput) -> SourceObject:
        if source.kind == "path" and source.path is not None:
            return self.source_object_from_item(source.path, await maybe_await(self.api_client.get_path_item(source.path)))
        if source.kind == "share" and source.share_id is not None:
            item = await maybe_await(self.api_client.get_share_item(source.share_id, source.password))
            return self.source_object_from_item(f"share:{source.share_id}", item)
        raise ValueError(f"unsupported OpenList input: {source}")

    async def list_directory(self, path: str) -> list[SourceObject]:
        items = await maybe_await(self.api_client.list_path(path))
        return [self.source_object_from_item(str(item.get("path") or path), item) for item in items]

    def source_object_from_item(self, path: str, item: dict[str, object]) -> SourceObject:
        size = self._to_int(item.get("size"))
        normalized_path = str(item.get("path") or path)
        link_url = str(item.get("raw_url") or "") or None
        return SourceObject(
            provider="openlist",
            identity=f"openlist:{self.base_url}:{normalized_path}:{size}",
            path=normalized_path,
            name=str(item.get("name") or normalized_path.rsplit("/", 1)[-1]),
            size=size,
            is_dir=bool(item.get("is_dir")),
            hashes=self._parse_hashinfo(str(item.get("hashinfo") or "")),
            capability=SourceCapability(
                can_list=bool(item.get("is_dir")),
                can_read_range=bool(link_url),
                can_get_download_link=bool(link_url),
            ),
            link_url=link_url,
            link_headers=self._to_headers(item.get("headers")),
        )

    async def range_reader_for(self, source: SourceObject) -> RangeReader | None:
        if source.link_url is None:
            return None
        return await self.range_reader_from_link(source.link_url, source.link_headers)

    async def refresh_source(self, source: SourceObject) -> SourceObject:
        item = await maybe_await(self.api_client.get_path_item(source.path))
        return self.source_object_from_item(source.path, item)

    async def range_reader_from_link(self, url: str, headers: dict[str, str]) -> RangeReader | None:
        if self.http_client is None:
            return None
        return HttpRangeReader(url, headers, client=self.http_client)

    def _parse_hashinfo(self, raw: str) -> HashBundle:
        values: dict[str, str] = {}
        for part in raw.replace(",", " ").split():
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
        return normalized if len(normalized) == 40 else None

    def _normalize_md5(self, value: str | None) -> str | None:
        normalized = (value or "").strip().lower()
        return normalized if len(normalized) == 32 else None

    def _to_int(self, value: object) -> int:
        if isinstance(value, int | str):
            return int(value)
        return 0

    def _to_headers(self, value: object) -> dict[str, str]:
        if not isinstance(value, dict):
            return {}
        return {str(key): str(header_value) for key, header_value in value.items()}

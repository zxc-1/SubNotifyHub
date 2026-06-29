from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from services.netdisk_rapid.models import HashBundle


@dataclass(frozen=True)
class ProviderMetadata:
    provider: str
    hashes: HashBundle
    file_id: str | None = None
    pickcode: str | None = None
    gcid: str | None = None
    raw: dict[str, str] = field(default_factory=dict)


class ProviderHashBridge:
    def from_openlist_item(self, item: Mapping[str, object]) -> ProviderMetadata:
        provider = self._provider(item)
        values = self._collect_hash_values(item)
        raw = self._collect_raw_metadata(item, values)
        sha1 = self._normalize_sha1(self._first(values, "sha1", "sha1_hash", "content_hash", "hash"))
        md5 = self._normalize_md5(self._first(values, "md5", "md5_hash", "etag", "content_md5", "content-md5"))
        if provider in {"baidu", "baidu_share"} and md5 is None:
            md5 = self._decode_baidu_obfuscated_md5(self._first(values, "md5", "content_md5", "content-md5"))
        gcid = self._text(self._first(values, "gcid", "gc_id"))
        provider_hash = {
            key: value
            for key, value in values.items()
            if key not in {"sha1", "sha1_hash", "content_hash", "hash", "md5", "md5_hash", "etag", "content_md5", "content-md5"}
        }
        if gcid:
            provider_hash["gcid"] = gcid
        return ProviderMetadata(
            provider=provider,
            hashes=HashBundle(sha1=sha1, md5=md5, gcid=gcid, provider_hash=provider_hash, provenance="openlist"),
            file_id=self._file_id(item),
            pickcode=self._text(item.get("pickcode") or item.get("pick_code")),
            gcid=gcid,
            raw=raw,
        )

    def _provider(self, item: Mapping[str, object]) -> str:
        for key in ("provider", "driver", "driver_name", "storage", "storage_type"):
            text = self._text(item.get(key))
            if text:
                return text.lower()
        return "openlist"

    def _file_id(self, item: Mapping[str, object]) -> str | None:
        return self._text(item.get("file_id") or item.get("fid") or item.get("id") or item.get("fileId"))

    def _collect_hash_values(self, item: Mapping[str, object]) -> dict[str, str]:
        values: dict[str, str] = {}
        for key in ("hashinfo", "hash_info", "hashes"):
            raw = item.get(key)
            if isinstance(raw, Mapping):
                for raw_key, raw_value in raw.items():
                    text_key = self._text(raw_key)
                    text_value = self._text(raw_value)
                    if text_key and text_value:
                        values[text_key.lower()] = text_value
            elif isinstance(raw, str):
                for part in raw.replace(",", " ").split():
                    if ":" not in part:
                        continue
                    raw_key, raw_value = part.split(":", 1)
                    text_key = raw_key.strip()
                    text_value = raw_value.strip()
                    if text_key and text_value:
                        values[text_key.lower()] = text_value
        for key in ("sha1", "sha1_hash", "content_hash", "hash", "md5", "md5_hash", "etag", "content_md5", "content-md5", "gcid", "gc_id"):
            text = self._text(item.get(key))
            if text:
                values[key.lower()] = text
        return values

    def _collect_raw_metadata(self, item: Mapping[str, object], values: Mapping[str, str]) -> dict[str, str]:
        raw = dict(values)
        for key in (
            "file_id",
            "fid",
            "id",
            "fileId",
            "pickcode",
            "pick_code",
            "share_code",
            "share_id",
            "receive_code",
            "snap_id",
            "cid",
        ):
            text = self._text(item.get(key))
            if text:
                raw[key.lower()] = text
        file_id = self._file_id(item)
        if file_id:
            raw["file_id"] = file_id
        pickcode = self._text(item.get("pickcode") or item.get("pick_code"))
        if pickcode:
            raw["pickcode"] = pickcode
        return raw

    def _first(self, values: Mapping[str, str], *keys: str) -> str | None:
        for key in keys:
            value = values.get(key.lower())
            if value:
                return value
        return None

    def _normalize_sha1(self, value: str | None) -> str | None:
        text = (value or "").strip().upper()
        if len(text) == 40 and all(ch in "0123456789ABCDEF" for ch in text):
            return text
        return None

    def _normalize_md5(self, value: str | None) -> str | None:
        text = (value or "").strip().lower()
        if len(text) == 32 and all(ch in "0123456789abcdef" for ch in text):
            return text
        return None

    def _decode_baidu_obfuscated_md5(self, value: str | None) -> str | None:
        text = (value or "").strip().lower()
        if len(text) != 32:
            return None
        chars = list(text)
        if "g" <= chars[9] <= "v":
            chars[9] = "0123456789abcdef"[ord(chars[9]) - ord("g")]
        decoded: list[str] = []
        for index, char in enumerate(chars):
            if char not in "0123456789abcdef":
                return None
            value_int = int(char, 16)
            decoded.append("0123456789abcdef"[(value_int ^ (index & 0xF)) & 0xF])
        candidate = "".join(decoded[8:16] + decoded[0:8] + decoded[24:32] + decoded[16:24])
        return self._normalize_md5(candidate)

    def _text(self, value: object) -> str | None:
        if isinstance(value, bool) or value is None:
            return None
        text = str(value).strip()
        return text or None

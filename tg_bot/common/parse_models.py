from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

URL_SETS_LEGACY_FIELDS = frozenset(
    {
        "kind",
        "share_urls",
        "telegra_urls",
        "offline_urls",
        "hdhive_urls",
        "http_other_urls",
        "http_other_ctx",
        "wp_path_id",
        "hint_text",
        "hint_text_raw",
        "tmdb_id",
        "season",
    }
)

_LEGACY_FIELD_EXPORTERS = {
    "cmd": lambda message: message.cmd,
    "args": lambda message: list(message.args),
    "arg_text": lambda message: message.arg_text,
    "text": lambda message: message.text,
    "share_url": lambda message: message.share_url,
    "share_urls": lambda message: list(message.share_urls),
    "telegra_urls": lambda message: list(message.telegra_urls),
    "offline_urls": lambda message: list(message.offline_urls),
    "hdhive_urls": lambda message: list(message.hdhive_urls),
    "http_other_urls": lambda message: list(message.http_other_urls),
    "http_other_ctx": lambda message: dict(message.http_other_ctx),
    "wp_path_id": lambda message: message.wp_path_id,
    "hint_text": lambda message: message.hint_text,
    "hint_text_raw": lambda message: message.hint_text_raw,
    "tmdb_id": lambda message: message.tmdb_id,
    "season": lambda message: message.season,
}

_LEGACY_NONE_SKIP_FIELDS = frozenset({"cmd", "arg_text", "text", "share_url"})


@dataclass(frozen=True, slots=True)
class ParseWarning:
    code: str
    message: str = ""


@dataclass(slots=True)
class ParsedInboundMessage:
    kind: str
    cmd: str | None = None
    args: list[str] = field(default_factory=list)
    arg_text: str | None = None
    text: str | None = None
    share_url: str | None = None
    share_urls: list[str] = field(default_factory=list)
    telegra_urls: list[str] = field(default_factory=list)
    offline_urls: list[str] = field(default_factory=list)
    hdhive_urls: list[str] = field(default_factory=list)
    http_other_urls: list[str] = field(default_factory=list)
    http_other_ctx: dict[str, str] = field(default_factory=dict)
    wp_path_id: int | None = None
    hint_text: str | None = None
    hint_text_raw: str | None = None
    tmdb_id: int | None = None
    season: int | None = None
    warnings: list[ParseWarning] = field(default_factory=list)
    _legacy_fields: frozenset[str] = field(default_factory=frozenset, repr=False)

    @classmethod
    def from_legacy_dict(cls, data: Mapping[str, Any]) -> "ParsedInboundMessage":
        keys = frozenset(str(key) for key in data.keys())
        if str(data.get("kind") or "") == "url_sets":
            keys = URL_SETS_LEGACY_FIELDS
        return cls(
            kind=str(data.get("kind") or "unknown"),
            cmd=_as_optional_str(data.get("cmd")),
            args=_as_str_list(data.get("args")),
            arg_text=_as_optional_str(data.get("arg_text")),
            text=_as_optional_str(data.get("text")),
            share_url=_as_optional_str(data.get("share_url")),
            share_urls=_as_str_list(data.get("share_urls")),
            telegra_urls=_as_str_list(data.get("telegra_urls")),
            offline_urls=_as_str_list(data.get("offline_urls")),
            hdhive_urls=_as_str_list(data.get("hdhive_urls")),
            http_other_urls=_as_str_list(data.get("http_other_urls")),
            http_other_ctx=_as_ctx_dict(data.get("http_other_ctx")),
            wp_path_id=_as_optional_int(data.get("wp_path_id")),
            hint_text=_as_optional_str(data.get("hint_text")),
            hint_text_raw=_as_optional_str(data.get("hint_text_raw")),
            tmdb_id=_as_optional_int(data.get("tmdb_id")),
            season=_as_optional_int(data.get("season")),
            _legacy_fields=keys,
        )

    @classmethod
    def url_sets(
        cls,
        *,
        share_urls: Iterable[str],
        telegra_urls: Iterable[str],
        offline_urls: Iterable[str],
        hdhive_urls: Iterable[str],
        http_other_urls: Iterable[str],
        http_other_ctx: Mapping[str, str] | None = None,
        wp_path_id: int | None = None,
        hint_text: str | None = None,
        hint_text_raw: str | None = None,
        tmdb_id: int | None = None,
        season: int | None = None,
    ) -> "ParsedInboundMessage":
        return cls(
            kind="url_sets",
            share_urls=list(share_urls),
            telegra_urls=list(telegra_urls),
            offline_urls=list(offline_urls),
            hdhive_urls=list(hdhive_urls),
            http_other_urls=list(http_other_urls),
            http_other_ctx=_as_ctx_dict(http_other_ctx),
            wp_path_id=wp_path_id,
            hint_text=_as_optional_str(hint_text),
            hint_text_raw=_as_optional_str(hint_text_raw),
            tmdb_id=tmdb_id,
            season=season,
            _legacy_fields=URL_SETS_LEGACY_FIELDS,
        )

    @classmethod
    def text_message(cls, text: str) -> "ParsedInboundMessage":
        return cls(kind="text", text=str(text or ""), _legacy_fields=frozenset({"kind", "text"}))

    def to_legacy_dict(self) -> dict[str, Any]:
        fields = self._legacy_fields or frozenset({"kind"})
        out: dict[str, Any] = {"kind": self.kind}
        for field_name in fields:
            if field_name == "kind":
                continue
            exporter = _LEGACY_FIELD_EXPORTERS.get(field_name)
            if exporter is None:
                continue
            value = exporter(self)
            if value is None and field_name in _LEGACY_NONE_SKIP_FIELDS:
                continue
            out[field_name] = value
        return out


ParseResult = ParsedInboundMessage


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _as_ctx_dict(value: Any) -> dict[str, str]:
    if not isinstance(value, Mapping):
        return {}
    out: dict[str, str] = {}
    for key, raw in value.items():
        key_s = str(key or "").strip()
        raw_s = str(raw or "").strip()
        if key_s:
            out[key_s] = raw_s
    return out


def _as_optional_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text if text != "" else ""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping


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
        fields = {
            "kind",
            "share_urls",
            "telegra_urls",
            "offline_urls",
            "hdhive_urls",
            "http_other_urls",
        }
        if http_other_ctx:
            fields.add("http_other_ctx")
        if wp_path_id is not None:
            fields.add("wp_path_id")
        if hint_text:
            fields.add("hint_text")
        if hint_text_raw:
            fields.add("hint_text_raw")
        if tmdb_id is not None:
            fields.add("tmdb_id")
        if season is not None:
            fields.add("season")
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
            _legacy_fields=frozenset(fields),
        )

    @classmethod
    def text_message(cls, text: str) -> "ParsedInboundMessage":
        return cls(kind="text", text=str(text or ""), _legacy_fields=frozenset({"kind", "text"}))

    def to_legacy_dict(self) -> dict[str, Any]:
        fields = set(self._legacy_fields) if self._legacy_fields else {"kind"}
        out: dict[str, Any] = {"kind": self.kind}

        if "cmd" in fields and self.cmd is not None:
            out["cmd"] = self.cmd
        if "args" in fields:
            out["args"] = list(self.args)
        if "arg_text" in fields and self.arg_text is not None:
            out["arg_text"] = self.arg_text
        if "text" in fields and self.text is not None:
            out["text"] = self.text
        if "share_url" in fields and self.share_url is not None:
            out["share_url"] = self.share_url
        if "share_urls" in fields:
            out["share_urls"] = list(self.share_urls)
        if "telegra_urls" in fields:
            out["telegra_urls"] = list(self.telegra_urls)
        if "offline_urls" in fields:
            out["offline_urls"] = list(self.offline_urls)
        if "hdhive_urls" in fields:
            out["hdhive_urls"] = list(self.hdhive_urls)
        if "http_other_urls" in fields:
            out["http_other_urls"] = list(self.http_other_urls)
        if "http_other_ctx" in fields:
            out["http_other_ctx"] = dict(self.http_other_ctx)
        if "wp_path_id" in fields and self.wp_path_id is not None:
            out["wp_path_id"] = self.wp_path_id
        if "hint_text" in fields and self.hint_text is not None:
            out["hint_text"] = self.hint_text
        if "hint_text_raw" in fields and self.hint_text_raw is not None:
            out["hint_text_raw"] = self.hint_text_raw
        if "tmdb_id" in fields and self.tmdb_id is not None:
            out["tmdb_id"] = self.tmdb_id
        if "season" in fields and self.season is not None:
            out["season"] = self.season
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

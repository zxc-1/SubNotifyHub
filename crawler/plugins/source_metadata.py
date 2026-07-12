from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

_FALLBACK_SECTIONS: dict[str, list[str]] = {
    "sehuatang": [
        "国产原创",
        "亚洲无码原创",
        "亚洲有码原创",
        "高清中文字幕",
        "素人有码系列",
        "4K原版",
        "VR视频区",
        "欧美无码",
        "动漫原创",
        "三级写真",
        "韩国主播",
    ],
    "t66y": ["亚洲无码原创", "亚洲有码原创", "欧美原创", "动漫原创", "国产原创", "中字原创", "AI破解原创"],
    "x1080x": ["中文字幕", "有码HD", "无码HD", "FC2HD", "MGSHD", "国产品牌", "探花精选", "主播精选"],
}


@dataclass(frozen=True, slots=True)
class SourceMeta:
    id: str
    label: str
    sections: list[str]
    default_page_limit: int
    max_page_limit: int
    supports_page_limit: bool
    discover_modes: list[str]


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _clamp(value: Any, *, default: int, maximum: int) -> int:
    return max(1, min(maximum, _as_int(value, default)))


def _ordered_sections(value: Any, *, fallback: list[str]) -> list[str]:
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",")]
    else:
        try:
            items = [str(part).strip() for part in (value or [])]
        except TypeError:
            items = []
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not item or item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out or list(fallback)


def _meta_by_source(cfg: Any) -> dict[str, SourceMeta]:
    sehuatang_default = _clamp(getattr(cfg, "sehuatang_page_limit", 9), default=9, maximum=200)
    x1080x_default = _clamp(getattr(cfg, "x1080x_page_limit", 9), default=9, maximum=200)
    return {
        "sehuatang": SourceMeta(
            id="sehuatang",
            label="色花堂",
            sections=_ordered_sections(getattr(cfg, "sehuatang_sections", ()), fallback=_FALLBACK_SECTIONS["sehuatang"]),
            default_page_limit=sehuatang_default,
            max_page_limit=200,
            supports_page_limit=True,
            discover_modes=["stop_tid", "by_date"],
        ),
        "t66y": SourceMeta(
            id="t66y",
            label="T66Y",
            sections=_ordered_sections(getattr(cfg, "t66y_sections", ()), fallback=_FALLBACK_SECTIONS["t66y"]),
            default_page_limit=1,
            max_page_limit=1,
            supports_page_limit=False,
            discover_modes=["by_date"],
        ),
        "x1080x": SourceMeta(
            id="x1080x",
            label="x1080x",
            sections=_ordered_sections(getattr(cfg, "x1080x_sections", ()), fallback=_FALLBACK_SECTIONS["x1080x"]),
            default_page_limit=x1080x_default,
            max_page_limit=200,
            supports_page_limit=True,
            discover_modes=["stop_tid"],
        ),
    }


def build_sources_meta_from_config(cfg: Any) -> dict[str, Any]:
    by_source = _meta_by_source(cfg)
    source_order = ["sehuatang", "t66y", "x1080x"]
    sources = [asdict(by_source[source]) for source in source_order]

    configured_sources = []
    try:
        configured_sources = [str(source or "").strip() for source in (getattr(cfg, "sources", None) or [])]
    except TypeError:
        configured_sources = []
    configured_sources = [source for source in configured_sources if source in by_source]
    default_source = configured_sources[0] if configured_sources else "x1080x"
    default_meta = by_source.get(default_source) or by_source["x1080x"]

    return {
        "sources": sources,
        "sections_by_source": {item["id"]: list(item["sections"]) for item in sources},
        "defaults": {"source": default_source, "page_limit": default_meta.default_page_limit},
    }


def clamp_page_limit_for_sources(value: Any, sources: list[Any] | tuple[Any, ...], meta: dict[str, Any] | None = None) -> int:
    metadata = meta or build_sources_meta_from_config(None)
    source_meta = {str(item.get("id") or ""): item for item in metadata.get("sources", []) if isinstance(item, dict) and str(item.get("id") or "")}
    selected = [str(source or "").strip() for source in sources or [] if str(source or "").strip()]
    supported_items = [item for source in selected if (item := source_meta.get(source)) and bool(item.get("supports_page_limit"))]
    if not supported_items:
        return 1
    supported_limits = [int(item.get("max_page_limit") or 1) for item in supported_items]
    max_limit = max(1, min(supported_limits))
    default_limit = int(supported_items[0].get("default_page_limit") or 1)
    return _clamp(value, default=default_limit, maximum=max_limit)

"""Pure media quality and acquisition eligibility rules."""

import re
from dataclasses import dataclass
from math import log2

from .library import MediaEvidence
from .search import ResourceHit

_RELEASE_RANK = {"remux": 25, "bluray": 20, "web-dl": 16, "webrip": 12, "hdtv": 8, "dvd": 6, "cam": 2}
_AUDIO_RANK = {"atmos": 10, "flac": 9, "dts-x": 8, "truehd": 7, "dts-hd": 7, "dts": 6, "eac3": 5, "ac3": 4, "aac": 3, "mp3": 2}
_HDR_TAGS = {
    "dolbyvision": "dolby_vision",
    "dovi": "dolby_vision",
    "dv": "dolby_vision",
    "hdr10+": "hdr10_plus",
    "hdr10plus": "hdr10_plus",
    "hdrvivid": "hdr_vivid",
    "hdr10": "hdr10",
    "hdr": "hdr",
    "sdr": "sdr",
}
_VIDEO_CODEC_TAGS = {"avc": "avc", "h264": "avc", "x264": "avc", "hevc": "hevc", "h265": "hevc", "x265": "hevc", "av1": "av1", "vp9": "vp9"}


@dataclass(frozen=True, slots=True)
class QualityPolicy:
    revision: int
    min_resolution: str | None = None
    excluded_keywords: tuple[str, ...] = ()
    preferred_hdr: tuple[str, ...] = ()
    preferred_video_codecs: tuple[str, ...] = ()
    legacy_scoring: dict | None = None

    def __post_init__(self) -> None:
        if self.min_resolution is not None and _resolution_height(self.min_resolution) is None:
            raise ValueError("invalid min_resolution")


@dataclass(frozen=True, slots=True)
class QualityDecision:
    allowed: bool
    reason_codes: tuple[str, ...]
    rank_components: dict[str, int | float | None]
    policy_revision: int


def _resolution_height(value: object) -> int | None:
    if type(value) is int:
        return value if value > 0 else None
    if isinstance(value, str):
        value = value.strip().casefold()
        if value == "4k":
            return 2160
        if value == "8k":
            return 4320
        match = re.fullmatch(r"([1-9][0-9]{1,3})p", value)
        if match is not None:
            return int(match[1])
    return None


def _preference_rank(value: object, preferences: tuple[str, ...], aliases: dict[str, str]) -> int | None:
    if not isinstance(value, str) or not value.strip():
        return None

    def normalized(label: str) -> str:
        lowered = label.strip().casefold()
        return aliases.get(re.sub(r"[ ._-]+", "", lowered), lowered)

    known = normalized(value)
    return next((position for position, preference in enumerate(reversed(preferences), 1) if known == normalized(preference)), 0)


def technical_exclusion(value: object) -> tuple[str, str | int] | None:
    """Resolve a complete technical label from the flat excluded_keywords policy."""
    if (height := _resolution_height(value)) is not None:
        return "resolution", height
    if isinstance(value, str):
        label = re.sub(r"[ ._-]+", "", value.strip().casefold())
        if label in _HDR_TAGS:
            return "hdr", _HDR_TAGS[label]
        if label in _VIDEO_CODEC_TAGS:
            return "video_codec", _VIDEO_CODEC_TAGS[label]
    return None


def _matches_exclusion(keyword: str, title: str, quality: dict) -> bool:
    keyword = keyword.strip().casefold()
    if tag := technical_exclusion(keyword):
        return technical_exclusion(quality.get(tag[0])) == tag
    return bool(keyword) and keyword in title


def _legacy_priority_score(value: object, priorities: list, fallback: int, maximum: int) -> int:
    tag = technical_exclusion(value)
    if tag is None or not priorities:
        return fallback
    if tag == ("hdr", "sdr") or tag[0] == "resolution" and tag[1] not in {480, 720, 1080, 2160}:
        return fallback
    tags = [technical_exclusion(label) for label in priorities]
    if tag not in tags:
        return max(5, maximum // 5)
    position = tags.index(tag)
    ratio = 1 if len(tags) == 1 else 1 - 0.6 * position / (len(tags) - 1)
    return max(5, int(maximum * ratio))


def _legacy_score(quality: dict, size_bytes: int | None, config: dict) -> float:
    height = _resolution_height(quality.get("resolution"))
    codec = technical_exclusion(quality.get("video_codec"))
    hdr = technical_exclusion(quality.get("hdr"))
    size_gib = (size_bytes or 0) / 1024**3
    components = {
        "file_size": min(30, 30 * log2(size_gib + 1) / log2(101)) if size_gib > 0.1 else 3,
        "resolution": _legacy_priority_score(
            quality.get("resolution"), config.get("resolution_priority", []), {2160: 40, 1080: 20, 720: 12, 480: 6}.get(height, 2), 40
        ),
        "codec": _legacy_priority_score(
            quality.get("video_codec"),
            config.get("codec_priority", []),
            {"hevc": 15, "avc": 10, "av1": 16, "vp9": 12}.get(codec[1], 0) if codec else 0,
            16,
        ),
        "hdr": _legacy_priority_score(
            quality.get("hdr"),
            config.get("hdr_priority", []),
            {"dolby_vision": 25, "hdr10_plus": 21, "hdr_vivid": 17, "hdr10": 13, "hdr": 10}.get(hdr[1], 0) if hdr else 0,
            25,
        ),
        "source": _RELEASE_RANK.get(str(quality.get("release_source")).casefold(), 0),
        "audio": _AUDIO_RANK.get(str(quality.get("audio_codec")).casefold(), 0),
    }
    factors = config.get("scoring_factors") or dict.fromkeys(components, True)
    primary = sum(value for name, value in components.items() if name != "audio" and factors.get(name, False))
    audio = components["audio"] / 100 if factors.get("audio", False) else 0
    return min(primary, 115) + audio


def evaluate_quality(evidence: MediaEvidence, policy: QualityPolicy, *, size_bytes: int | None = None) -> QualityDecision:
    height = _resolution_height(evidence.quality.get("resolution"))
    minimum = _resolution_height(policy.min_resolution)
    title = evidence.title.casefold()
    reasons = []
    if any(_matches_exclusion(keyword, title, evidence.quality) for keyword in policy.excluded_keywords):
        reasons.append("QUALITY_EXCLUDED_KEYWORD")
    if minimum is not None:
        if height is None:
            reasons.append("QUALITY_RESOLUTION_UNKNOWN")
        elif height < minimum:
            reasons.append("QUALITY_RESOLUTION_BELOW_MINIMUM")
    return QualityDecision(
        allowed=not reasons,
        reason_codes=tuple(reasons),
        rank_components={
            "resolution": height,
            "hdr": _preference_rank(evidence.quality.get("hdr"), policy.preferred_hdr, _HDR_TAGS),
            "video_codec": _preference_rank(evidence.quality.get("video_codec"), policy.preferred_video_codecs, _VIDEO_CODEC_TAGS),
            "release_source": _RELEASE_RANK.get(str(evidence.quality.get("release_source")).casefold()),
            "audio_codec": _AUDIO_RANK.get(str(evidence.quality.get("audio_codec")).casefold()),
            **({"legacy_score": _legacy_score(evidence.quality, size_bytes, policy.legacy_scoring)} if policy.legacy_scoring is not None else {}),
        },
        policy_revision=policy.revision,
    )


def acquisition_mode(
    hit: ResourceHit,
    *,
    enable_rapid: bool = False,
    source_providers: tuple[str, ...] = ("pan115",),
    resource_kinds: tuple[str, ...] = ("share", "magnet"),
) -> str | None:
    """Find the allowed path for a ready hit using the effective provider allowlist."""
    if hit.access_state != "ready" or hit.resource_kind not in resource_kinds:
        return None
    if hit.resource_kind == "magnet":
        return "pan115_offline"
    if hit.resource_kind != "share" or hit.provider_id not in source_providers:
        return None
    if hit.provider_id == "pan115":
        return "pan115_receive"
    return "rapid" if enable_rapid else None

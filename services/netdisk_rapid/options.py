from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RapidOptions:
    allow_hybrid_hash: bool = False
    allow_upload_fallback: bool = False
    hybrid_max_bytes: int | None = None
    upload_fallback_max_bytes: int | None = None


@dataclass(frozen=True)
class RapidBatchOptions(RapidOptions):
    recursive: bool = False
    concurrency: int | None = None


@dataclass(frozen=True)
class RapidGlobalOptions:
    allow_hybrid_hash: bool = False
    hybrid_max_bytes: int = 0
    upload_fallback_enabled: bool = False
    upload_fallback_max_bytes: int = 0
    batch_max_concurrency: int = 2


@dataclass(frozen=True)
class EffectiveRapidOptions:
    allow_hybrid_hash: bool
    hybrid_max_bytes: int
    allow_upload_fallback: bool
    upload_fallback_max_bytes: int
    recursive: bool = False
    concurrency: int = 2


def build_effective_options(
    global_options: RapidGlobalOptions,
    request_options: RapidOptions | RapidBatchOptions | None,
) -> EffectiveRapidOptions:
    request_options = request_options or RapidOptions()
    global_hybrid_max = max(0, int(global_options.hybrid_max_bytes or 0))
    request_hybrid_max = _optional_non_negative(request_options.hybrid_max_bytes, global_hybrid_max)
    global_upload_max = max(0, int(global_options.upload_fallback_max_bytes or 0))
    request_upload_max = _optional_non_negative(request_options.upload_fallback_max_bytes, global_upload_max)

    max_concurrency = min(max(1, int(global_options.batch_max_concurrency or 2)), 8)
    request_concurrency = getattr(request_options, "concurrency", None)
    if request_concurrency is None:
        concurrency = min(2, max_concurrency)
    else:
        concurrency = min(max(1, int(request_concurrency)), max_concurrency)

    return EffectiveRapidOptions(
        allow_hybrid_hash=bool(global_options.allow_hybrid_hash and request_options.allow_hybrid_hash),
        hybrid_max_bytes=min(global_hybrid_max, request_hybrid_max),
        allow_upload_fallback=bool(global_options.upload_fallback_enabled and request_options.allow_upload_fallback),
        upload_fallback_max_bytes=min(global_upload_max, request_upload_max),
        recursive=bool(getattr(request_options, "recursive", False)),
        concurrency=concurrency,
    )


def _optional_non_negative(value: int | None, default: int) -> int:
    if value is None:
        return default
    return max(0, int(value))

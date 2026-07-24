from __future__ import annotations

from dataclasses import dataclass

_DEFAULT_HYBRID_MAX_BYTES = 2 * 1024 * 1024 * 1024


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
    # 单文件确认软阈值（确认点 A）：0 = 关闭确认（直传）；>0 = 单文件超此值先 TG 确认。
    single_confirm_max_bytes: int = 0
    # 上传兜底确认（确认点 B）：True = 需真实上传前先 TG 确认；False = 沿用现状静默放行。
    upload_fallback_confirm: bool = False


@dataclass(frozen=True)
class EffectiveRapidOptions:
    allow_hybrid_hash: bool
    hybrid_max_bytes: int
    allow_upload_fallback: bool
    upload_fallback_max_bytes: int
    recursive: bool = False
    concurrency: int = 2
    # 确认点 A 软阈值；0 表示关闭。
    single_confirm_max_bytes: int = 0
    # 单次确认放行标记：确认恢复执行时置 True，跳过大小闸门避免二次询问。
    skip_confirm_gate: bool = False
    # 确认点 B：True 表示需真实上传前先 TG 确认。
    upload_fallback_confirm: bool = False
    # 确认点 B 单次放行标记：确认恢复执行时置 True，放行真实上传兜底。
    upload_fallback_confirmed: bool = False


def build_effective_options(
    global_options: RapidGlobalOptions,
    request_options: RapidOptions | RapidBatchOptions | None,
) -> EffectiveRapidOptions:
    request_options = request_options or RapidOptions()
    global_hybrid_max = _non_negative_int(global_options.hybrid_max_bytes)
    if _option_bool(global_options.allow_hybrid_hash) and type(global_options.hybrid_max_bytes) is int and global_options.hybrid_max_bytes == 0:
        global_hybrid_max = _DEFAULT_HYBRID_MAX_BYTES
    request_hybrid_max = _optional_non_negative(request_options.hybrid_max_bytes, global_hybrid_max)
    global_upload_max = _non_negative_int(global_options.upload_fallback_max_bytes)
    request_upload_max = _optional_non_negative(request_options.upload_fallback_max_bytes, global_upload_max)

    global_batch_max = global_options.batch_max_concurrency if type(global_options.batch_max_concurrency) is int else 2
    max_concurrency = min(max(1, int(global_batch_max or 2)), 8)
    request_concurrency = getattr(request_options, "concurrency", None)
    if request_concurrency is None or type(request_concurrency) is not int:
        concurrency = min(2, max_concurrency)
    else:
        concurrency = min(max(1, int(request_concurrency)), max_concurrency)

    return EffectiveRapidOptions(
        allow_hybrid_hash=bool(_option_bool(global_options.allow_hybrid_hash) and _option_bool(request_options.allow_hybrid_hash)),
        hybrid_max_bytes=min(global_hybrid_max, request_hybrid_max),
        allow_upload_fallback=bool(_option_bool(global_options.upload_fallback_enabled) and _option_bool(request_options.allow_upload_fallback)),
        upload_fallback_max_bytes=min(global_upload_max, request_upload_max),
        recursive=_option_bool(getattr(request_options, "recursive", False)),
        concurrency=concurrency,
        single_confirm_max_bytes=_non_negative_int(global_options.single_confirm_max_bytes),
        upload_fallback_confirm=_option_bool(global_options.upload_fallback_confirm),
    )


def _optional_non_negative(value: int | None, default: int) -> int:
    if value is None:
        return default
    return _non_negative_int(value)


def _non_negative_int(value: int) -> int:
    if type(value) is not int:
        return 0
    return max(0, value)


def _option_bool(value: object) -> bool:
    if isinstance(value, str) and value.strip().lower() == "false":
        return False
    return bool(value)

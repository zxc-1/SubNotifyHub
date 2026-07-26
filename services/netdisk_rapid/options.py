from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RapidBatchOptions:
    recursive: bool = False
    concurrency: int | None = None


@dataclass(frozen=True)
class RapidGlobalOptions:
    batch_max_concurrency: int = 2


@dataclass(frozen=True)
class EffectiveRapidBatchOptions:
    recursive: bool
    concurrency: int


def build_effective_batch_options(
    global_options: RapidGlobalOptions,
    request_options: RapidBatchOptions | None,
) -> EffectiveRapidBatchOptions:
    request_options = request_options or RapidBatchOptions()
    global_batch_max = global_options.batch_max_concurrency if type(global_options.batch_max_concurrency) is int else 2
    max_concurrency = min(max(1, int(global_batch_max or 2)), 8)
    request_concurrency = request_options.concurrency
    if request_concurrency is None or type(request_concurrency) is not int:
        concurrency = min(2, max_concurrency)
    else:
        concurrency = min(max(1, int(request_concurrency)), max_concurrency)

    return EffectiveRapidBatchOptions(
        recursive=_option_bool(request_options.recursive),
        concurrency=concurrency,
    )


def _option_bool(value: object) -> bool:
    if isinstance(value, str) and value.strip().lower() == "false":
        return False
    return bool(value)

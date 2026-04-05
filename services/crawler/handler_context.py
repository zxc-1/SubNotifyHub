from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

ReadOverridesFn = Callable[[], dict[str, Any]]
WriteOverridesFn = Callable[[dict[str, Any]], None]
DeepMergeFn = Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
SanitizeUiConfigTreeFn = Callable[[dict[str, Any]], dict[str, Any]]
LoadUiConfigFn = Callable[[], dict[str, Any]]


@dataclass(frozen=True)
class CrawlerConfigHandlerContext:
    read_overrides: ReadOverridesFn
    write_overrides: WriteOverridesFn
    deep_merge: DeepMergeFn
    sanitize_ui_config_tree: SanitizeUiConfigTreeFn
    load_ui_config: LoadUiConfigFn

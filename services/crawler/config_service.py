from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from services.crawler.handler_context import CrawlerConfigHandlerContext


@dataclass(frozen=True)
class CrawlerConfigService:
    context: CrawlerConfigHandlerContext

    def get_ui_config(self) -> dict[str, Any]:
        return self.context.load_ui_config()

    def update_ui_config(self, patch: dict[str, Any] | None) -> dict[str, Any]:
        current = self.context.read_overrides()
        merged = self.context.deep_merge(current, patch or {})
        sanitized = self.context.sanitize_ui_config_tree(merged)
        self.context.write_overrides(sanitized)
        return self.get_ui_config()

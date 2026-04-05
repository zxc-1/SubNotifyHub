from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from services.crawler.handler_context import ensure_response_envelope


@dataclass(slots=True)
class CrawlerConfigService:
    read_overrides: Callable[[], dict[str, Any]]
    write_overrides: Callable[[dict[str, Any]], None]
    deep_merge: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
    sanitize_ui_config_tree: Callable[[dict[str, Any]], dict[str, Any]]
    load_ui_config: Callable[[], dict[str, Any]]
    default_config_from_env: Callable[[], dict[str, Any]]
    resp_ok: Callable[..., dict[str, Any]]

    def _public_config(self, config: Any) -> dict[str, Any]:
        base = self.default_config_from_env()
        merged = self.deep_merge(
            base if isinstance(base, dict) else {},
            config if isinstance(config, dict) else {},
        )
        return self.sanitize_ui_config_tree(merged)

    async def config_get(self) -> dict[str, Any]:
        config = self._public_config(self.load_ui_config())
        return ensure_response_envelope(self.resp_ok(config), resp_ok=self.resp_ok)

    async def config_update(self, patch: dict[str, Any]) -> dict[str, Any]:
        current = self.read_overrides()
        merged = self.sanitize_ui_config_tree(self.deep_merge(current, patch or {}))
        self.write_overrides(merged)
        config = self._public_config(self.load_ui_config())
        return ensure_response_envelope(self.resp_ok(config), resp_ok=self.resp_ok)

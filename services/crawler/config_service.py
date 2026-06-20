from __future__ import annotations

from typing import Any, Callable

from services.crawler.handler_context import (
    CrawlerConfigHandlerContext,
    ensure_response_envelope,
)


class CrawlerConfigService:
    def __init__(
        self,
        *,
        context: CrawlerConfigHandlerContext | None = None,
        read_overrides: Callable[[], dict[str, Any]] | None = None,
        write_overrides: Callable[[dict[str, Any]], None] | None = None,
        deep_merge: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None = None,
        sanitize_ui_config_tree: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        load_ui_config: Callable[[], dict[str, Any]] | None = None,
        default_config_from_env: Callable[[], dict[str, Any]] | None = None,
        resp_ok: Callable[..., dict[str, Any]] | None = None,
        resp_err: Callable[..., dict[str, Any]] | None = None,
    ) -> None:
        if context is not None:
            read_overrides = context.read_overrides
            write_overrides = context.write_overrides
            deep_merge = context.deep_merge
            sanitize_ui_config_tree = context.sanitize_ui_config_tree
            load_ui_config = context.load_ui_config

        if not all([read_overrides, write_overrides, deep_merge, sanitize_ui_config_tree, load_ui_config]):
            raise TypeError("CrawlerConfigService requires context or explicit config dependencies")

        self.read_overrides = read_overrides
        self.write_overrides = write_overrides
        self.deep_merge = deep_merge
        self.sanitize_ui_config_tree = sanitize_ui_config_tree
        self.load_ui_config = load_ui_config
        self.default_config_from_env = default_config_from_env or (lambda: {})
        self.resp_ok = resp_ok
        self.resp_err = resp_err

    def _public_config(self, config: Any) -> dict[str, Any]:
        base = self.default_config_from_env()
        merged = self.deep_merge(
            base if isinstance(base, dict) else {},
            config if isinstance(config, dict) else {},
        )
        return self.sanitize_ui_config_tree(merged)

    def _wrap_ok(self, payload: Any) -> dict[str, Any]:
        if self.resp_ok is None:
            return {
                "ok": True,
                "data": payload,
                "meta": {},
                "error": None,
            }
        return ensure_response_envelope(self.resp_ok(payload), resp_ok=self.resp_ok)

    def _wrap_err(self, code: str, message: str, *, details: Any = None) -> dict[str, Any]:
        if self.resp_err is None:
            return {
                "ok": False,
                "data": None,
                "meta": {},
                "error": {"code": code, "message": message or code, "details": details},
            }
        payload = self.resp_err(code, message, details=details)
        if isinstance(payload, dict):
            normalized = dict(payload)
            normalized.setdefault("ok", False)
            normalized.setdefault("data", None)
            normalized.setdefault("meta", {})
            normalized.setdefault("error", {"code": code, "message": message or code, "details": details})
            return normalized
        return {
            "ok": False,
            "data": None,
            "meta": {},
            "error": {"code": code, "message": message or code, "details": details},
        }

    def _invalid_top_level_sections(self, patch: Any) -> list[str]:
        if patch is None:
            return []
        if not isinstance(patch, dict):
            return ["<root>"]
        return sorted(str(key) for key, value in patch.items() if not isinstance(value, dict))

    def _invalid_nested_object_sections(self, patch: Any) -> list[str]:
        if not isinstance(patch, dict):
            return []
        invalid: list[str] = []
        crawler_patch = patch.get("crawler")
        if isinstance(crawler_patch, dict) and "web_access" in crawler_patch and not isinstance(crawler_patch.get("web_access"), dict):
            invalid.append("crawler.web_access")
        return sorted(invalid)

    def get_ui_config(self) -> dict[str, Any]:
        return self.load_ui_config()

    def update_ui_config(self, patch: dict[str, Any] | None) -> dict[str, Any]:
        current = self.read_overrides()
        merged = self.deep_merge(current, patch or {})
        sanitized = self.sanitize_ui_config_tree(merged)
        self.write_overrides(sanitized)
        return self.get_ui_config()

    async def config_get(self) -> dict[str, Any]:
        config = self._public_config(self.get_ui_config())
        return self._wrap_ok(config)

    async def config_update(self, patch: dict[str, Any]) -> dict[str, Any]:
        invalid_sections = self._invalid_top_level_sections(patch)
        invalid_sections.extend(self._invalid_nested_object_sections(patch))
        if invalid_sections:
            return self._wrap_err(
                "invalid_config_patch",
                "crawler config patch sections must be objects",
                details={"sections": invalid_sections},
            )
        self.update_ui_config(patch)
        config = self._public_config(self.get_ui_config())
        return self._wrap_ok(config)

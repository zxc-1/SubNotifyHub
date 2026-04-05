from __future__ import annotations

from typing import Any

from services.crawler.config_service import CrawlerConfigService
from services.crawler.handler_context import CrawlerConfigHandlerContext


def _build_context_from_legacy_deps(
    *,
    read_overrides: Any,
    write_overrides: Any,
    deep_merge: Any,
    sanitize_ui_config_tree: Any,
    load_ui_config: Any,
) -> CrawlerConfigHandlerContext:
    missing: list[str] = []
    if read_overrides is None:
        missing.append("read_overrides")
    if write_overrides is None:
        missing.append("write_overrides")
    if deep_merge is None:
        missing.append("deep_merge")
    if sanitize_ui_config_tree is None:
        missing.append("sanitize_ui_config_tree")
    if load_ui_config is None:
        missing.append("load_ui_config")
    if missing:
        raise TypeError(f"missing config deps: {', '.join(missing)}")
    return CrawlerConfigHandlerContext(
        read_overrides=read_overrides,
        write_overrides=write_overrides,
        deep_merge=deep_merge,
        sanitize_ui_config_tree=sanitize_ui_config_tree,
        load_ui_config=load_ui_config,
    )


def _resolve_config_service(
    *,
    context: CrawlerConfigHandlerContext | None,
    service: CrawlerConfigService | None,
    read_overrides: Any,
    write_overrides: Any,
    deep_merge: Any,
    sanitize_ui_config_tree: Any,
    load_ui_config: Any,
) -> CrawlerConfigService:
    if service is not None:
        return service
    if context is None:
        context = _build_context_from_legacy_deps(
            read_overrides=read_overrides,
            write_overrides=write_overrides,
            deep_merge=deep_merge,
            sanitize_ui_config_tree=sanitize_ui_config_tree,
            load_ui_config=load_ui_config,
        )
    return CrawlerConfigService(context=context)


async def config_get(
    *,
    resp_ok: Any,
    context: CrawlerConfigHandlerContext | None = None,
    service: CrawlerConfigService | None = None,
    read_overrides: Any = None,
    write_overrides: Any = None,
    deep_merge: Any = None,
    sanitize_ui_config_tree: Any = None,
    load_ui_config: Any = None,
    **_unused: Any,
) -> dict[str, Any]:
    cfg_service = _resolve_config_service(
        context=context,
        service=service,
        read_overrides=read_overrides,
        write_overrides=write_overrides,
        deep_merge=deep_merge,
        sanitize_ui_config_tree=sanitize_ui_config_tree,
        load_ui_config=load_ui_config,
    )
    return resp_ok(cfg_service.get_ui_config())


async def config_update(
    *,
    patch: dict[str, Any],
    resp_ok: Any,
    context: CrawlerConfigHandlerContext | None = None,
    service: CrawlerConfigService | None = None,
    read_overrides: Any = None,
    write_overrides: Any = None,
    deep_merge: Any = None,
    sanitize_ui_config_tree: Any = None,
    load_ui_config: Any = None,
    **_unused: Any,
) -> dict[str, Any]:
    cfg_service = _resolve_config_service(
        context=context,
        service=service,
        read_overrides=read_overrides,
        write_overrides=write_overrides,
        deep_merge=deep_merge,
        sanitize_ui_config_tree=sanitize_ui_config_tree,
        load_ui_config=load_ui_config,
    )
    return resp_ok(cfg_service.update_ui_config(patch))

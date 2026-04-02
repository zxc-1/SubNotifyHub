from __future__ import annotations

from typing import Any


async def config_get(*, load_ui_config: Any, resp_ok: Any, **_unused: Any) -> dict[str, Any]:
    return resp_ok(load_ui_config())


async def config_update(
    *,
    patch: dict[str, Any],
    read_overrides: Any,
    write_overrides: Any,
    deep_merge: Any,
    sanitize_ui_config_tree: Any,
    load_ui_config: Any,
    resp_ok: Any,
    **_unused: Any,
) -> dict[str, Any]:
    current = read_overrides()
    merged = sanitize_ui_config_tree(deep_merge(current, patch or {}))
    write_overrides(merged)
    return resp_ok(load_ui_config())

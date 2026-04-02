"""Response parsing helpers for Cloud115 offline submit.

Cloud115 API responses are often deeply nested dict/list payloads. This module
contains best-effort extraction helpers shared by the offline submit flow and
its duplicate-confirm callbacks.
"""

from __future__ import annotations

from typing import Any, Iterable

# Common keys that may hold a human-friendly title.
_TITLE_KEYS = ("name", "title", "task_name", "file_name", "display_name")


def deep_walk(obj: Any) -> Iterable[Any]:
    """Yield nested nodes from dict/list structures (best-effort)."""
    yield obj
    if isinstance(obj, dict):
        for v in obj.values():
            yield from deep_walk(v)
    elif isinstance(obj, list):
        for it in obj:
            yield from deep_walk(it)


def extract_title_from_resp(resp: Any) -> str:
    """Best-effort: extract a human title/name from Cloud115 API responses."""
    for node in deep_walk(resp):
        if isinstance(node, dict):
            for k in _TITLE_KEYS:
                v = node.get(k)
                if isinstance(v, str) and v.strip():
                    vv = v.strip()
                    if vv.lower() in {"ok", "success", "true"}:
                        continue
                    return vv
    return ""


__all__ = ["deep_walk", "extract_title_from_resp"]

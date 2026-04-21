from __future__ import annotations

from typing import Any


def resp_ok(data: Any = None, *, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": True, "data": data, "meta": meta or {}, "error": None}


def resp_err(code: str, message: str = "", *, meta: dict[str, Any] | None = None, details: Any = None) -> dict[str, Any]:
    return {
        "ok": False,
        "data": None,
        "meta": meta or {},
        "error": {"code": code, "message": message or code, "details": details},
    }


__all__ = ["resp_err", "resp_ok"]

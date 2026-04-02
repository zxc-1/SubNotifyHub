"""ENV value codec helpers.

Purpose
-------
把 UI/HTTP payload/form 输入转换为 .env 可持久化的字符串值。

原则
----
- 读时兼容多格式（settings.parsers 负责）
- **写时统一 JSON 数组**：所有 list 字段持久化到 .env 时都写成 JSON 数组字符串
- 不允许静默吞没：如果输入值不符合预期（例如 list 字段传了奇怪的类型），必须记录日志

注意：日志不要泄露敏感信息。
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional, Set

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

_SEP_RE = re.compile(r"[\n\r,;]+")


def _is_sensitive_key(key: str) -> bool:
    k = str(key or "").upper()
    return any(x in k for x in ["TOKEN", "SECRET", "PASSWORD", "API_KEY", "KEY", "COOKIE", "AUTH"])


def _preview(key: str, raw: Any, *, max_len: int = 160) -> str:
    if _is_sensitive_key(key):
        return "<hidden>"
    s = str(raw or "").replace("\n", "\\n")
    return s if len(s) <= max_len else s[: max_len - 1] + "…"


def normalize_list_items(raw: Any) -> list[str]:
    """Normalize a user-provided value into list[str] (best-effort).

    Accepts:
    - list/tuple/set
    - JSON array string
    - comma/newline/semicolon separated string
    - scalar -> single item list
    """

    if raw is None:
        return []

    if isinstance(raw, (list, tuple, set)):
        return [str(x).strip() for x in raw if str(x).strip()]

    if not isinstance(raw, str):
        s = str(raw).strip()
        return [s] if s else []

    s = raw.strip()
    if not s:
        return []

    if s.lstrip().startswith("["):
        try:
            data = json.loads(s)
            if isinstance(data, list):
                return [str(x).strip() for x in data if str(x).strip()]
            # json but not list
            return [str(data).strip()] if str(data).strip() else []
        except Exception:
            # salvage: strip [] then split
            s2 = s.strip().strip("[]")
            return [p.strip().strip("\"'") for p in _SEP_RE.split(s2) if p.strip()]

    # legacy split
    if any(x in s for x in [",", ";", "\n", "\r"]):
        return [p.strip().strip("\"'") for p in _SEP_RE.split(s) if p.strip()]

    # single token
    return [s]


def to_env_value(key: str, value: Any, *, list_keys: Set[str] | None = None) -> Optional[str]:
    """Convert a form/payload value into a .env string.

    - None -> None (delete)
    - bool -> "true"/"false"
    - list keys -> JSON array string (canonical)
    - otherwise -> trimmed string
    """

    kk = str(key or "").strip()
    if not kk:
        return None

    if value is None:
        return None

    if isinstance(value, bool):
        return "true" if value else "false"

    if list_keys and kk in list_keys:
        items = normalize_list_items(value)
        if not items:
            # treat empty as delete to keep .env clean
            return None
        try:
            return json.dumps(items, ensure_ascii=False)
        except Exception:
            biz.warn(
                "⚠️ 列表配置持久化失败：无法序列化为 JSON 数组，已降级为删除该配置项。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "可能原因：元素包含不可序列化类型。建议检查输入并重新保存。",
                配置项=kk,
                当前值=_preview(kk, value),
                exc_info=True,
            )
            return None

    # non-list keys
    try:
        s = str(value).strip()
        return s
    except Exception:
        biz.warn(
            "⚠️ 配置持久化失败：无法将值转换为字符串，已忽略该配置项。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查输入类型并重新保存。",
            配置项=kk,
            当前值=_preview(kk, value),
            exc_info=True,
        )
        return None

"""Small parsers for settings values.

要求（人话版业务日志）
--------------------
本模块负责把环境变量/.env 中的配置值解析为 Settings 需要的 Python 类型。

由于本项目支持“管理后台 UI 在线改配置 + 热重载”，因此解析策略必须满足：
1) **读时兼容多格式**：JSON 数组 / 逗号分隔 / 换行分隔 / 单值，都能尽量解析
2) **写时统一 JSON 数组**：UI/API 保存时应把 list 字段写成 JSON 数组
3) **不允许静默吞没**：任何降级/丢弃/兼容行为，都必须在日志中可见（便于排查）

注意：日志中不得泄露敏感信息（TOKEN/SECRET/PASSWORD/KEY/COOKIE 等）。
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, List, TypeVar

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

T = TypeVar("T")


_SEP_RE = re.compile(r"[\n\r,;]+")


def _clip(s: Any, *, max_len: int = 180) -> str:
    raw = str(s or "")
    raw = raw.replace("\n", "\\n")
    if len(raw) <= max_len:
        return raw
    return raw[: max(0, max_len - 1)] + "…"


def _is_sensitive_field(field: str) -> bool:
    f = str(field or "").upper()
    return any(x in f for x in ["TOKEN", "SECRET", "PASSWORD", "API_KEY", "KEY", "COOKIE", "AUTH"])  # conservative


def _preview(field: str, raw: Any) -> str:
    if _is_sensitive_field(field):
        return "<hidden>"
    return _clip(raw)


def _split_legacy_tokens(raw: str) -> list[str]:
    s = str(raw or "").strip()
    if not s:
        return []

    # strip outer brackets to salvage bad JSON like "[1,2" or "[a,b]"
    s2 = s
    if s2.startswith("["):
        s2 = s2[1:]
    if s2.endswith("]"):
        s2 = s2[:-1]

    parts = [p.strip().strip("\"'") for p in _SEP_RE.split(s2) if p.strip()]
    # Also tolerate whitespace-only separation when no comma/semicolon/newline
    if not parts and s2 and not any(x in s2 for x in [",", ";", "\n", "\r"]):
        parts = [p.strip().strip("\"'") for p in s2.split() if p.strip()]
    return parts


def _cast_items(items: Any, *, item_cast: Callable[[Any], T]) -> tuple[List[T], int]:
    out: List[T] = []
    dropped = 0
    for item in items:
        if item is None:
            continue
        try:
            out.append(item_cast(item))
        except Exception:
            dropped += 1
    return out, dropped


def _parse_iterable_env_list(v: Any, *, item_cast: Callable[[Any], T], field: str) -> List[T]:
    out, dropped = _cast_items(v, item_cast=item_cast)
    if dropped:
        biz.warn(
            "⚠️ 列表配置解析出现无效元素：部分元素无法转换，已自动忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：列表里混入了空值/非数字/非字符串。建议检查并重新保存配置。",
            配置项=field or "(unknown)",
            忽略数量=dropped,
            当前值=_preview(field, v),
        )
    return out


def _parse_scalar_env_list(v: Any, *, item_cast: Callable[[Any], T], field: str) -> List[T]:
    try:
        one = item_cast(v)
        biz.warn(
            "⚠️ 列表配置使用了单值：已自动转换为单元素数组。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议在 UI 中使用 JSON 数组格式（例如 [..]）以避免歧义。",
            配置项=field or "(unknown)",
            当前值=_preview(field, v),
        )
        return [one]
    except Exception:
        biz.warn(
            "⚠️ 列表配置解析失败：单值无法转换为目标类型，已降级为空列表。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查配置值格式并重新保存。",
            配置项=field or "(unknown)",
            当前值=_preview(field, v),
            目标类型=str(getattr(item_cast, "__name__", "cast")),
        )
        return []


def _json_like_tokens(s: str, *, field: str) -> list[Any]:
    try:
        data = json.loads(s)
    except Exception as e:
        biz.warn(
            "⚠️ 列表配置 JSON 解析失败：将尝试按旧格式（逗号/换行/分号分隔）兼容解析。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：缺少方括号、引号不匹配、多余逗号。建议在 UI 中重新保存以自动规范化为 JSON 数组。",
            配置项=field or "(unknown)",
            当前值=_preview(field, s),
            原因=type(e).__name__,
        )
        return _split_legacy_tokens(s)
    if isinstance(data, list):
        return data
    biz.warn(
        "⚠️ 列表配置看起来像 JSON，但解析结果不是数组：已按单值处理。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。建议用 [...] 包裹多个值。",
        配置项=field or "(unknown)",
        当前值=_preview(field, s),
        解析类型=type(data).__name__,
    )
    return [data]


def _legacy_or_single_tokens(s: str, *, field: str) -> list[Any]:
    if any(x in s for x in [",", ";", "\n", "\r"]):
        biz.warn(
            "⚠️ 检测到旧格式列表配置：已按逗号/换行/分号分隔解析。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            '建议在 UI 中重新保存，让系统写入标准 JSON 数组格式（例如 ["a","b"]）。',
            配置项=field or "(unknown)",
            当前值=_preview(field, s),
        )
        return _split_legacy_tokens(s)
    biz.warn(
        "⚠️ 列表配置使用了单个字符串：已自动转换为单元素数组。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        '建议在 UI 中使用 JSON 数组格式（例如 ["x"]）以避免歧义。',
        配置项=field or "(unknown)",
        当前值=_preview(field, s),
    )
    return [s]


def _string_env_tokens(s: str, *, field: str) -> list[Any]:
    if s.lstrip().startswith("["):
        return _json_like_tokens(s, field=field)
    return _legacy_or_single_tokens(s, field=field)


def _cast_string_tokens(
    tokens: list[Any],
    *,
    item_cast: Callable[[Any], T],
    field: str,
    source: str,
) -> List[T]:
    out, dropped = _cast_items(tokens, item_cast=item_cast)
    if dropped:
        biz.warn(
            "⚠️ 列表配置解析出现无效元素：部分元素无法转换，已自动忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：输入包含非法字符/类型不匹配。建议检查并重新保存配置。",
            配置项=field or "(unknown)",
            忽略数量=dropped,
            当前值=_preview(field, source),
            目标类型=str(getattr(item_cast, "__name__", "cast")),
        )
    if (not out) and tokens:
        biz.warn(
            "⚠️ 列表配置解析结果为空：所有元素都无效或被忽略。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。建议检查配置值并重新保存。",
            配置项=field or "(unknown)",
            当前值=_preview(field, source),
        )
    return out


def parse_env_list(v: Any, *, item_cast: Callable[[Any], T], field: str = "") -> List[T]:
    """Parse env-provided value into a list (best-effort, with visible logs).

    Supported inputs:
    - list/tuple/set: cast each item
    - JSON array string: "[1,2]" / "[\"a\",\"b\"]"
    - legacy string: "1,2,3" / "a\nb\nc" / "a;b"
    - scalar: 123 / "abc" (treated as single-item list)

    Any compatibility/downgrade behavior will be logged.
    """

    if v is None:
        return []

    if isinstance(v, (list, tuple, set)):
        return _parse_iterable_env_list(v, item_cast=item_cast, field=field)

    if not isinstance(v, str):
        return _parse_scalar_env_list(v, item_cast=item_cast, field=field)

    s = v.strip()
    if not s:
        return []
    tokens = _string_env_tokens(s, field=field)
    return _cast_string_tokens(tokens, item_cast=item_cast, field=field, source=s)


def parse_env_str_list(v: Any, *, field: str = "") -> List[str]:
    items = parse_env_list(v, item_cast=str, field=field)
    out: List[str] = []
    for x in items:
        sx = str(x).strip()
        if sx:
            out.append(sx)
    return out


def parse_env_int_list(v: Any, *, field: str = "") -> List[int]:
    out: List[int] = []
    for x in parse_env_list(v, item_cast=int, field=field):
        try:
            out.append(int(x))
        except Exception:
            # parse_env_list 已记录丢弃日志；这里不重复
            continue

    # de-dup while keeping order
    seen = set()
    uniq: List[int] = []
    for n in out:
        if n in seen:
            continue
        seen.add(n)
        uniq.append(n)
    return uniq

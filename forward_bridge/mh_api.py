"""Forward-Bridge: MediaHelp API thin client.

This module wraps MediaHelp endpoint URLs and request/response unwrapping.
Business logic (cache refresh, subscription ops) should live in sub_cache/sub_ops.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from urllib.parse import quote

from core.logging import get_biz_logger
from settings.timeouts import TimeoutCategory, get_timeout

from .config import get_mediahelp_base, log
from .http_client import mh_request_json
from .mediahelp_instance import assert_mediahelp_target_current, mediahelp_target_base
from .subscription_identity import remote_subscription_uuid

biz = get_biz_logger(__name__)


# URL 构造（运行时读取 MEDIAHELP_BASE，支持热更新）
def _mh_url(path: str) -> str:
    assert_mediahelp_target_current()
    base = mediahelp_target_base(get_mediahelp_base())
    return f"{base}{path}" if base else path


def _url_search_movies() -> str:
    return _mh_url("/api/v1/subscription/search-movies")


def _url_search_tv_shows() -> str:
    return _mh_url("/api/v1/subscription/search-tv-shows")


def _url_defaults() -> str:
    return _mh_url("/api/v1/subscription/config/defaults")


def _url_create_sub() -> str:
    return _mh_url("/api/v1/subscription/create")


def _url_list_sub() -> str:
    return _mh_url("/api/v1/subscription/list")


def _url_subscription_base() -> str:
    return _mh_url("/api/v1/subscription")


def build_subscription_execute_url(uuid: str) -> str:
    return _mh_url(f"/api/v1/subscription/{uuid}/execute")


def _url_cloud_accounts() -> str:
    return _mh_url("/api/v1/cloud-accounts")


def _url_cloud_account_detail(external_id: str) -> str:
    return _mh_url(f"/api/v1/cloud-accounts/{quote(str(external_id or '').strip(), safe='')}")


def _extract_cloud_accounts(root: Any) -> list[dict[str, Any]]:
    """从 envelope 中取出云账号列表，兼容 data.accounts / data(list) / 顶层 accounts。"""
    if not isinstance(root, dict):
        return []
    data = root.get("data")
    if isinstance(data, dict):
        items = data.get("accounts") or data.get("items") or data.get("rows") or []
    elif isinstance(data, list):
        items = data
    else:
        items = root.get("accounts") or []
    return [it for it in items if isinstance(it, dict)] if isinstance(items, list) else []


def _drive115_account_candidates(accounts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """挑选 115 账号候选：要求 cloud_type==drive115、is_active；优先 is_default。"""
    candidates = [acc for acc in accounts if str(acc.get("cloud_type") or "").strip() == "drive115" and bool(acc.get("is_active"))]
    return sorted(candidates, key=lambda acc: 0 if bool(acc.get("is_default")) else 1)


def _extract_cloud_account_cookie(account: dict[str, Any]) -> str:
    cookie = str(account.get("cookie") or "").strip()
    if cookie:
        return cookie
    session = account.get("session")
    if isinstance(session, dict):
        return str(session.get("cookie") or "").strip()
    return ""


async def _fetch_cloud_account_detail(external_id: str) -> dict[str, Any]:
    if not str(external_id or "").strip():
        return {}
    status_code, root, err, text_snip = await mh_request_json(
        "GET",
        _url_cloud_account_detail(external_id),
        ctx="cloud-accounts/detail",
        default={},
        timeout=int(get_timeout(TimeoutCategory.MH_API)),
    )
    if status_code != 200:
        log(f"❌ cloud-account detail 拉取失败: {status_code} {text_snip}")
        return {}
    if err or not isinstance(root, dict):
        return {}
    data = root.get("data")
    return data if isinstance(data, dict) else root


async def mh_fetch_default_115_cookie() -> Dict[str, Any]:
    """从 MediaHelp 拉取默认 115（drive115）账号的 cookie。

    Returns: {"ok": bool, "cookie"?, "external_id"?, "account_name"?, "detail"?}
    选取规则：cloud_type==drive115 且 is_active 且 cookie 非空，优先 is_default。
    """
    base = get_mediahelp_base()
    if not base:
        return {"ok": False, "detail": "MEDIAHELP_BASE 未配置"}

    status_code, root, err, text_snip = await mh_request_json(
        "GET",
        _url_cloud_accounts(),
        ctx="cloud-accounts/list",
        default={},
        timeout=int(get_timeout(TimeoutCategory.MH_API)),
    )
    if status_code != 200:
        log(f"❌ cloud-accounts 拉取失败: {status_code} {text_snip}")
        return {"ok": False, "detail": f"http_{status_code}"}
    if err:
        return {"ok": False, "detail": str(err)}

    accounts = _extract_cloud_accounts(root)
    candidates = _drive115_account_candidates(accounts)
    if not candidates:
        return {"ok": False, "detail": "MediaHelp 中未找到可用的 115 账号"}

    for selected in candidates:
        cookie = _extract_cloud_account_cookie(selected)
        external_id = str(selected.get("external_id") or "").strip()
        if not cookie:
            detail = await _fetch_cloud_account_detail(external_id)
            cookie = _extract_cloud_account_cookie(detail)
        if cookie:
            return {
                "ok": True,
                "cookie": cookie,
                "external_id": external_id,
                "account_name": str(selected.get("name") or ""),
            }

    return {"ok": False, "detail": "MediaHelp 中未找到带 cookie 的可用 115 账号"}


def _first_non_empty_str(*values: Optional[str]) -> Optional[str]:
    """返回第一个非空非空格字符串，没有就 None。"""
    for v in values:
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _search_endpoint(media_type: str) -> tuple[str, str]:
    if (media_type or "").strip().lower() == "tv":
        return _url_search_tv_shows(), "search-tv-shows"
    return _url_search_movies(), "search-movies"


def _norm_int(v: Any) -> int | None:
    try:
        if v is None or v == "" or isinstance(v, bool):
            return None
        return int(v)
    except (ValueError, TypeError):
        biz.detail("整数转换失败（已降级）", raw_value=repr(v))
        return None


def _extract_item_year(item: dict) -> str | None:
    if not isinstance(item, dict):
        return None
    year = item.get("year")
    if isinstance(year, (int, float)) and not isinstance(year, bool):
        try:
            return str(int(year))
        except (ValueError, TypeError):
            biz.detail("年份转换失败（已降级）", raw_value=repr(year))
    if isinstance(year, str) and year.strip()[:4].isdigit():
        return year.strip()[:4]
    return _extract_year_from_date_fields(item)


def _extract_year_from_date_fields(item: dict) -> str | None:
    for key in ("release_date", "first_air_date", "air_date"):
        value = item.get(key)
        if isinstance(value, str) and len(value.strip()) >= 4 and value.strip()[:4].isdigit():
            return value.strip()[:4]
    return None


def _prefer_by_tmdb_id(items: list[Any], prefer_tmdb_id: int | None) -> tuple[dict | None, int | None]:
    pref_id = _norm_int(prefer_tmdb_id)
    if pref_id is None:
        return None, None
    for item in items:
        if not isinstance(item, dict):
            continue
        cand = _norm_int(item.get("id"))
        cand2 = _norm_int(item.get("tmdb_id") or item.get("tmdbid"))
        if cand == pref_id or cand2 == pref_id:
            return item, pref_id
    return None, pref_id


def _normalize_prefer_year(prefer_year: str | int | None) -> str:
    if prefer_year is None:
        return ""
    try:
        value = str(int(prefer_year)) if isinstance(prefer_year, (int, float)) and not isinstance(prefer_year, bool) else str(prefer_year)
    except (ValueError, TypeError):
        biz.detail("年份解析失败（已降级）", raw_value=repr(prefer_year))
        return ""
    value = (value or "").strip()
    return value[:4] if value[:4].isdigit() else value


def _prefer_by_year(items: list[Any], prefer_year: str | int | None) -> dict | None:
    year = _normalize_prefer_year(prefer_year)
    if not year or not year[:4].isdigit():
        return None
    for item in items:
        if isinstance(item, dict) and _extract_item_year(item) == year[:4]:
            return item
    return None


def _log_search_hit(label: str, best: Any, *, pref_id: int | None, prefer_year: str | int | None) -> None:
    try:
        log(
            f"✅ {label} 命中: id={best.get('id') if isinstance(best, dict) else None} "
            f"name={(best.get('name') or best.get('title')) if isinstance(best, dict) else None} "
            f"(prefer_id={pref_id}, prefer_year={prefer_year})"
        )
    except (ValueError, TypeError, AttributeError):
        biz.detail("日志打印失败（已降级）", label=label)
        log(f"✅ {label} 命中")


async def _request_mediahelp_search(name: str, url: str, label: str) -> Optional[list[Any]]:
    status_code, data, err, text_snip = await mh_request_json(
        "GET",
        url,
        ctx=label,
        default={},
        params={"query": name},
        timeout=int(get_timeout(TimeoutCategory.MH_API)),
    )
    if status_code != 200:
        log(f"❌ {label} 失败: {status_code} {text_snip}")
        return None
    if err:
        log(f"⚠️ {err}")
        return None
    items = (data or {}).get("data") or []
    if not items:
        log(f"⚠️ {label} 返回空列表")
        return None
    return items if isinstance(items, list) else None


async def mh_search_media_by_name(
    name: str,
    media_type: str,
    prefer_tmdb_id: int | None = None,
    prefer_year: str | int | None = None,
) -> Optional[dict]:
    """Search media in MediaHelp by name with better disambiguation."""
    if not name:
        return None

    url, label = _search_endpoint(media_type)
    items = await _request_mediahelp_search(name, url, label)
    if not items:
        return None

    best, pref_id = _prefer_by_tmdb_id(items, prefer_tmdb_id)
    if best is None:
        best = _prefer_by_year(items, prefer_year)
    if best is None:
        best = items[0]

    _log_search_hit(label, best, pref_id=pref_id, prefer_year=prefer_year)
    return best


async def mh_get_defaults() -> Dict[str, Any]:
    """Get MediaHelp defaults (config/defaults), unwrapping common envelope shapes."""
    status_code, root, err, text_snip = await mh_request_json(
        "GET",
        _url_defaults(),
        ctx="config/defaults",
        default={},
        timeout=int(get_timeout(TimeoutCategory.MH_API)),
    )

    if status_code != 200:
        log(f"❌ config/defaults 失败: {status_code} {text_snip}")
        return {}

    if err:
        log(f"⚠️ {err}")
        return {}

    if not isinstance(root, dict):
        return {}

    # Common envelope shape
    data = root.get("data")
    if isinstance(data, dict):
        return data

    # Some deployments return defaults at the top-level (no "data" envelope).
    known_keys = {
        "cloud_type",
        "account_identifier",
        "save_dir",
        "target_directory",
        "cron",
        "quality",
        "quality_preference",
    }
    if any(k in root for k in known_keys):
        envelope_keys = {"code", "message", "success", "timestamp"}
        meaningful = {k: root.get(k) for k in known_keys if k in root}
        if meaningful:
            for v in meaningful.values():
                if v is None:
                    continue
                if isinstance(v, (str, int, bool)):
                    continue
                return {}
            return root
        if set(root.keys()).issubset(envelope_keys):
            return {}

    return {}


def _page_int(value: Any, fallback: Optional[int] = None) -> Optional[int]:
    try:
        return int(value) if value is not None else fallback
    except (ValueError, TypeError):
        biz.detail("分页字段转换失败（已降级）", raw_value=repr(value))
        return fallback


async def _request_subscription_page(page: int, page_size: int) -> tuple[dict[str, Any] | None, bool]:
    # default=None：200 但响应不是 JSON（如反代错误页）要算这一页失败，不能当成「没有订阅」
    status_code, root, err, text_snip = await mh_request_json(
        "GET",
        _url_list_sub(),
        ctx="subscriptions/list",
        default=None,
        params={"page": page, "page_size": page_size},
        timeout=int(get_timeout(TimeoutCategory.HTTP_LONG)),
    )
    if status_code != 200:
        log(f"❌ subscriptions/list 失败: {status_code} {text_snip}")
        return None, False
    if err:
        log(f"⚠️ {err}")
        return None, False
    if not isinstance(root, dict):
        log(f"⚠️ subscriptions/list 第 {page} 页响应不是 JSON 对象，按读取失败处理：{text_snip[:200]}")
        return None, False
    code = root.get("code")
    if code not in (None, 0, 200):
        log(f"⚠️ subscriptions/list 第 {page} 页返回失败：code={code}，message={str(root.get('message') or '')[:200]}")
        return None, False
    return root, True


def _subscription_page_int(data: dict, key: str, fallback: Optional[int], *, minimum: int, strict: bool) -> Optional[int]:
    from .subscription_identity import SubscriptionStateUnavailable

    if key not in data:
        return fallback
    raw = data[key]
    value = _page_int(raw)
    if strict and (isinstance(raw, bool) or not isinstance(raw, (int, str)) or value is None or value < minimum):
        raise SubscriptionStateUnavailable(f"state_unavailable: invalid subscription {key}")
    return value if value is not None and value >= minimum else fallback


def _extract_subscription_items(root: dict[str, Any], page_size: int, *, strict: bool = False) -> tuple[list[dict], Optional[int], int]:
    from .subscription_identity import SubscriptionStateUnavailable

    data = root.get("data", root)
    for envelope in (root, data):
        if strict and isinstance(envelope, dict):
            if envelope.get("code") not in (None, 0, 200) or envelope.get("success") is False or envelope.get("error") or envelope.get("errors"):
                raise SubscriptionStateUnavailable("state_unavailable: subscription list rejected")
    if isinstance(data, list):
        items_obj = data
    elif isinstance(data, dict):
        items_obj = next((data[key] for key in ("items", "subscriptions", "rows", "list") if key in data), None)
    else:
        items_obj = None
    if strict and (not isinstance(items_obj, list) or any(not isinstance(item, dict) for item in items_obj)):
        raise SubscriptionStateUnavailable("state_unavailable: invalid subscription list structure")
    metadata = data if isinstance(data, dict) else root
    total = _subscription_page_int(metadata, "total", None, minimum=0, strict=strict)
    next_size = _subscription_page_int(metadata, "page_size", page_size, minimum=1, strict=strict)
    items = [item for item in items_obj if isinstance(item, dict)] if isinstance(items_obj, list) else []
    return items, total, int(next_size or page_size)


def _append_unique_subscriptions(out: List[dict], seen: set[str], items: List[dict]) -> None:
    for item in items:
        uid = remote_subscription_uuid(item) or str(item.get("id") or "")
        if uid and uid in seen:
            continue
        if uid:
            seen.add(uid)
        out.append(item)


def _is_last_subscription_page(items: List[dict], out: List[dict], *, page_size: int, total: Optional[int]) -> bool:
    if not items or len(items) < page_size:
        return True
    return bool(total is not None and len(out) >= total)


async def mh_list_subscriptions(*, strict: bool = False) -> Optional[List[dict]]:
    """List subscriptions; strict callers require complete validated pagination.

    不 strict 时（后台刷新订阅缓存）任一页失败返回 None，不返回已读到的部分：调用方会拿结果整体替换订阅缓存，
    少了的订阅会显示成「未订阅」。strict 时同样的情况抛 SubscriptionStateUnavailable。
    """
    from .subscription_identity import SubscriptionStateUnavailable

    page, page_size = 1, 20
    out: List[dict] = []
    seen: set[str] = set()
    for _ in range(50):
        root, ok = await _request_subscription_page(page, page_size)
        if not ok or root is None:
            if strict:
                raise SubscriptionStateUnavailable("state_unavailable: subscription page request failed")
            return None
        items, total, page_size = _extract_subscription_items(root, page_size, strict=strict)
        before = len(out)
        _append_unique_subscriptions(out, seen, items)
        if _is_last_subscription_page(items, out, page_size=page_size, total=total):
            if strict and total is not None and len(out) < total:
                raise SubscriptionStateUnavailable("state_unavailable: incomplete subscription list")
            return out
        if strict and len(out) == before:
            raise SubscriptionStateUnavailable("state_unavailable: repeated subscription page")
        page += 1
    if strict:
        raise SubscriptionStateUnavailable("state_unavailable: subscription pagination limit")
    return out


__all__ = [
    "_mh_url",
    "_url_search_movies",
    "_url_search_tv_shows",
    "_url_defaults",
    "_url_create_sub",
    "_url_list_sub",
    "_url_subscription_base",
    "build_subscription_execute_url",
    "mh_search_media_by_name",
    "mh_get_defaults",
    "mh_list_subscriptions",
    "mh_fetch_default_115_cookie",
]

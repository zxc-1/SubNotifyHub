"""HDHive encrypt/decrypt server-actionId selection (override + discovery + cache).

Hdhive 的 Go API 流程需要两次 Server Action：
- encrypt: 将参数加密为 query/data
- decrypt: 将 Go API 返回的 data 解密为结构化 JSON

这些 actionId 会随站点部署变化，因此必须支持：
- 可配置 override
- 自动识别 + 缓存
- 404/动作不存在时的自愈（由 client.py 触发 force_refresh）

日志遵循 .kiro/specs/human-readable-logs。
"""

from __future__ import annotations

from typing import Optional

from core.bool_flags import parse_bool_flag
from core.cache import kv_cache_delete, kv_cache_get_json, kv_cache_set_json
from core.logging import get_biz_logger
from ports.settings_provider import get_settings

from .action_discovery import discover_resource_cipher_action_id
from .auth import build_token_cookies, get_token
from .constants import DECRYPT_ACTION_ID, ENCRYPT_ACTION_ID

biz = get_biz_logger(__name__)


def _route_kind(referer_path: str) -> str:
    p = (referer_path or "").split("?", 1)[0].strip("/")
    seg = [s for s in p.split("/") if s]
    if len(seg) == 3 and seg[0] == "resource":
        return "resource_pan"
    if len(seg) == 2 and seg[0] == "resource":
        return "resource_slug"
    return "generic"


def _cache_ttl_sec(kind: str) -> int:
    s = get_settings()
    if kind == "encrypt":
        raw_ttl = getattr(s, "HDHIVE_ENCRYPT_DISCOVERY_TTL_SEC", 30 * 86400)
    else:
        raw_ttl = getattr(s, "HDHIVE_DECRYPT_DISCOVERY_TTL_SEC", 30 * 86400)
    try:
        ttl = int(raw_ttl or 30 * 86400)
    except (TypeError, ValueError):
        ttl = 30 * 86400
    return max(3600, ttl)


def _enabled(kind: str) -> bool:
    s = get_settings()
    if kind == "encrypt":
        return parse_bool_flag(getattr(s, "HDHIVE_ENCRYPT_DISCOVERY_ENABLED", True), default=True)
    return parse_bool_flag(getattr(s, "HDHIVE_DECRYPT_DISCOVERY_ENABLED", True), default=True)


def _override(kind: str) -> str:
    s = get_settings()
    if kind == "encrypt":
        return str(getattr(s, "HDHIVE_ENCRYPT_ACTION_ID_OVERRIDE", "") or "").strip()
    return str(getattr(s, "HDHIVE_DECRYPT_ACTION_ID_OVERRIDE", "") or "").strip()


def _pinned(kind: str) -> str:
    return ENCRYPT_ACTION_ID if kind == "encrypt" else DECRYPT_ACTION_ID


def _cache_key_last(kind: str, route_kind: str) -> str:
    return f"hdhive:{kind}_action_id:last:{route_kind}"


def _cache_get_last(kind: str, route_kind: str) -> Optional[str]:
    v = kv_cache_get_json(_cache_key_last(kind, route_kind))
    if not isinstance(v, dict):
        return None
    aid = str(v.get("action_id") or "").strip()
    return aid or None


def _cache_set_last(*, kind: str, route_kind: str, action_id: str, build_id: str | None, score: int, ts: int) -> None:
    kv_cache_set_json(
        _cache_key_last(kind, route_kind),
        {"action_id": action_id, "build_id": build_id, "score": score, "ts": ts},
        ttl_sec=_cache_ttl_sec(kind),
    )


def invalidate_cipher_action_id_cache(*, kind: str, referer_path: str) -> None:
    rk = _route_kind(referer_path)
    try:
        kv_cache_delete(_cache_key_last(kind, rk))
    except Exception:
        biz.warn_once(
            "⚠️ 清理 HDHive 动作ID缓存失败：将继续尝试使用现有动作ID（可能导致后续请求失败）。建议：检查 KV 存储/权限。",
            key=f"hdhive:{kind}_action_id:invalidate_failed:{rk}",
            exc_info=True,
        )


def get_cipher_action_id(*, kind: str, referer_path: str, force_refresh: bool = False) -> str:
    """Return encrypt/decrypt actionId for a given resource route."""

    kind = (kind or "").strip().lower()
    if kind not in ("encrypt", "decrypt"):
        raise ValueError(f"invalid kind: {kind}")

    override = _override(kind)
    if override:
        return override

    if not _enabled(kind):
        return _pinned(kind)

    rk = _route_kind(referer_path)

    if not force_refresh:
        cached = _cache_get_last(kind, rk)
        if cached:
            return cached

    if force_refresh:
        invalidate_cipher_action_id_cache(kind=kind, referer_path=referer_path)

    token = get_token()
    if not token:
        biz.warn(
            "⚠️ 无法识别 HDHive 动作ID：当前未登录（token 缺失），将回退到内置常量（可能失败）。建议：检查 HDHIVE_ACCOUNTS 或登录日志。",
            动作=kind,
            路由=referer_path,
        )
        return _pinned(kind)

    with biz.entry(domain="HDHive", action=f"识别{'加密' if kind == 'encrypt' else '解密'}动作ID"):
        res = discover_resource_cipher_action_id(kind=kind, referer_path=referer_path, cookies=build_token_cookies(token))
        if res and res.action_id:
            _cache_set_last(kind=kind, route_kind=rk, action_id=res.action_id, build_id=res.build_id, score=res.score, ts=res.ts)
            return res.action_id

        biz.warn_once(
            "⚠️ 动作ID识别失败：将回退到内置常量（可能导致 404/动作不存在）。建议：如持续失败请在后台配置对应的 *_ACTION_ID_OVERRIDE 或更新程序。",
            key=f"hdhive:{kind}_action_id:discover_failed:{rk}",
            动作=kind,
            路由=referer_path,
            备用动作ID=_pinned(kind)[:10] + "…",
        )
        return _pinned(kind)


def get_encrypt_action_id(*, referer_path: str, force_refresh: bool = False) -> str:
    return get_cipher_action_id(kind="encrypt", referer_path=referer_path, force_refresh=force_refresh)


def get_decrypt_action_id(*, referer_path: str, force_refresh: bool = False) -> str:
    return get_cipher_action_id(kind="decrypt", referer_path=referer_path, force_refresh=force_refresh)

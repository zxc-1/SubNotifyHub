"""Cache stage for share->TMDB resolver.

Centralizes the "resolve_from_caches" behavior:
- fast-return on strong mapping without signature
- signature validation for strong mapping with v2 content-hash matching
- v1 signature row one-time migration to v2

This module does not call TMDB; it only validates mappings using share signatures.
"""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger
from core.suppress import safe_int

from .repo import upsert_mapping
from .signatures import compute_share_file_sig_v1

biz = get_biz_logger(__name__)


def _normalized_strength(mapping: Dict[str, Any]) -> str:
    strength = str(mapping.get("strength") or "strong").strip().lower() or "strong"
    return strength if strength in {"strong", "medium"} else "strong"


def _cached_tmdb_id(mapping: Optional[Dict[str, Any]]) -> int | None:
    if not mapping:
        return None
    tid = safe_int(mapping.get("tmdb_id"))
    return tid if tid and tid > 0 else None


def _build_cache_hit(
    *,
    cached: Dict[str, Any],
    share_code: str,
    receive_code: str,
    from_source: str,
    share_title: str = "",
    filename: str = "",
    hint_name: str = "",
    file_sig: str = "",
    decision_trace: Optional[List[str]] = None,
) -> Dict[str, Any]:
    tmdb_id = _cached_tmdb_id(cached)
    if tmdb_id is None:
        raise ValueError("cached mapping missing valid tmdb_id")
    return {
        "ok": True,
        "tmdb_id": tmdb_id,
        "share_code": share_code,
        "receive_code": receive_code,
        "from": from_source,
        "cached_title": cached.get("title"),
        "cached_year": cached.get("year"),
        "media_type": cached.get("media_type"),
        "season": cached.get("season"),
        "strength": _normalized_strength(cached),
        "confidence": cached.get("confidence"),
        "share_title": share_title,
        "filename": filename,
        "hint_name": hint_name,
        "file_sig": file_sig,
        "decision_trace": decision_trace or [],
    }


def _compare_signature_content(exp_sig: str, cur_sig: str) -> bool:
    if not (exp_sig.startswith("v2:") and cur_sig.startswith("v2:")):
        return False
    try:
        exp_c = exp_sig.split(":", 2)[1]
        cur_c = cur_sig.split(":", 2)[1]
    except (ValueError, IndexError) as e:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：签名内容哈希提取失败（已忽略） - exp_sig={exp_sig}, cur_sig={cur_sig}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return False
    return bool(exp_c and cur_c and exp_c == cur_c)


async def _migrate_legacy_signature(
    *,
    cached_strong: Dict[str, Any],
    share_code: str,
    receive_code: str,
    best: Dict[str, Any],
    cur_sig: str,
) -> bool:
    try:
        cur_v1 = compute_share_file_sig_v1(share_code=share_code, receive_code=receive_code, best=(best or {}))
    except (ValueError, TypeError, KeyError) as e:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：v1 签名计算失败（已忽略） - share_code={share_code}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return False
    if not cur_v1 or str(cached_strong.get("file_sig") or "").strip() != cur_v1:
        return False

    if cur_sig.startswith("v2:"):
        try:
            await asyncio.to_thread(
                upsert_mapping,
                share_code=share_code,
                receive_code=(receive_code or cached_strong.get("receive_code")),
                tmdb_id=int(cached_strong.get("tmdb_id") or 0),
                media_type=str(cached_strong.get("media_type") or "movie"),
                title=str(cached_strong.get("title") or ""),
                year=cached_strong.get("year"),
                season=cached_strong.get("season"),
                strength=str(cached_strong.get("strength") or "strong"),
                confidence=cached_strong.get("confidence"),
                evidence_title=cached_strong.get("evidence_title"),
                evidence_year=cached_strong.get("evidence_year"),
                file_sig=cur_sig,
            )
        except Exception as e:
            biz.warn_once("cache v1->v2 migrate 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
    return True


async def _signature_matched(
    *,
    exp_sig: str,
    cur_sig: str,
    cached_strong: Dict[str, Any],
    share_code: str,
    receive_code: str,
    best: Dict[str, Any],
) -> bool:
    if _compare_signature_content(exp_sig, cur_sig):
        return True
    return await _migrate_legacy_signature(
        cached_strong=cached_strong,
        share_code=share_code,
        receive_code=receive_code,
        best=best,
        cur_sig=cur_sig,
    )


def resolve_from_caches_initial(
    *,
    cached_strong: Optional[Dict[str, Any]],
    share_code: str,
    receive_code: str,
    decision_trace: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Fast path before evidence fetch.

    Keep v1.6.12.47 behavior: if we have a strong mapping without file_sig,
    short-circuit immediately.
    """
    if not cached_strong:
        return None
    if str(cached_strong.get("file_sig") or "").strip():
        return None
    if _cached_tmdb_id(cached_strong) is None:
        return None
    if isinstance(decision_trace, list):
        decision_trace.append("cache_fast")
    return _build_cache_hit(
        cached=cached_strong,
        share_code=share_code,
        receive_code=receive_code,
        from_source="cache",
        decision_trace=decision_trace,
    )


async def resolve_from_caches_with_sig(
    *,
    cached_strong: Optional[Dict[str, Any]],
    cached_weak: Optional[Dict[str, Any]],
    share_code: str,
    receive_code: str,
    file_sig: Optional[str],
    best: Dict[str, Any],
    share_title: str,
    filename: str,
    hint_name: str,
    decision_trace: Optional[List[str]] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], Optional[Dict[str, Any]], bool]:
    """Validate strong cached mapping using file_sig if present.

    Returns:
      (hit_result_or_none, new_cached_strong, new_cached_weak, sig_mismatch)

    Behavior mirrors v1.6.12.47:
    - If cannot compute current sig -> keep using cache (unchecked)
    - If mismatch -> downgrade strong to weak and continue
    - If match -> return cache_sig hit
    """
    if not cached_strong or not str(cached_strong.get("file_sig") or "").strip():
        return None, cached_strong, cached_weak, False
    if _cached_tmdb_id(cached_strong) is None:
        return None, None, cached_weak, False

    exp_sig = str(cached_strong.get("file_sig") or "").strip()
    if not file_sig:
        if isinstance(decision_trace, list):
            decision_trace.append("cache_sig_unchecked")
        return (
            _build_cache_hit(
                cached=cached_strong,
                share_code=share_code,
                receive_code=receive_code,
                from_source="cache_sig_unchecked",
                share_title=share_title,
                filename=filename,
                hint_name=hint_name,
                file_sig="",
                decision_trace=decision_trace,
            ),
            cached_strong,
            cached_weak,
            False,
        )

    cur_sig = str(file_sig).strip()
    matched = await _signature_matched(
        exp_sig=exp_sig,
        cur_sig=cur_sig,
        cached_strong=cached_strong,
        share_code=share_code,
        receive_code=receive_code,
        best=best,
    )
    if matched:
        if isinstance(decision_trace, list):
            decision_trace.append("cache_sig_hit")
        return (
            _build_cache_hit(
                cached=cached_strong,
                share_code=share_code,
                receive_code=receive_code,
                from_source="cache_sig",
                share_title=share_title,
                filename=filename,
                hint_name=hint_name,
                file_sig=cur_sig,
                decision_trace=decision_trace,
            ),
            cached_strong,
            cached_weak,
            False,
        )

    try:
        share_code_hash = hashlib.sha1(str(share_code).encode("utf-8")).hexdigest()[:10]
    except (ValueError, TypeError) as e:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：分享码哈希计算失败（已忽略） - share_code={share_code}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        share_code_hash = str(share_code)[-6:]

    biz.warn(
        "⚠️ 缓存签名不匹配：分享内容可能已更新，将重新识别。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
        分享码哈希=share_code_hash,
        期望签名=str(exp_sig or "")[:24],
        当前签名=str(cur_sig or "")[:24],
    )
    if isinstance(decision_trace, list):
        decision_trace.append("cache_sig_mismatch")
    return None, None, cached_strong, True

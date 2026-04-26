from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger
from ports.stores import get_kv_store, get_kv_store_async

biz = get_biz_logger(__name__)


# NOTE: extracted from tg_bot.app.text_handlers to keep that module smaller.

_PENDING_SHARE_PWD: dict[tuple[int, int], dict[str, Any]] = {}
_PENDING_SHARE_PWD_TTL_SEC: int = 10 * 60
_PENDING_SHARE_PWD_MAX: int = 2000


def _pending_cleanup(*, now: int | None = None) -> None:
    """Best-effort cleanup for in-memory pending share-password cache.

    This cache is only consulted when a user follows up with a password message.
    If a user never follows up, stale entries would otherwise accumulate.
    We keep the persistent kv_cache as the source of truth, and bound the
    in-memory cache by both TTL and a hard cap.
    """
    try:
        if now is None:
            now = int(__import__("time").time())
        ttl = int(_PENDING_SHARE_PWD_TTL_SEC)
        # Drop expired
        dead: list[tuple[int, int]] = []
        for k, rec in list(_PENDING_SHARE_PWD.items()):
            try:
                ts = int((rec or {}).get("ts") or 0)
            except Exception:
                biz.detail(
                    "ℹ️ [待处理密码]解析待处理分享密码时间戳失败：无法从记录中提取时间戳。"
                    "可能原因：记录数据结构异常、时间戳字段缺失、或数据类型不匹配。"
                    "影响：该记录会被视为过期并清理",
                    exc_info=True,
                )
                ts = 0
            if ts <= 0 or (now - ts) > ttl:
                dead.append(k)
        for k in dead[:4000]:
            _PENDING_SHARE_PWD.pop(k, None)

        # Cap size: keep most recent by ts
        if len(_PENDING_SHARE_PWD) > int(_PENDING_SHARE_PWD_MAX):
            items: list[tuple[int, tuple[int, int]]] = []
            for k, rec in _PENDING_SHARE_PWD.items():
                try:
                    ts = int((rec or {}).get("ts") or 0)
                except Exception:
                    biz.detail(
                        "ℹ️ [待处理密码]解析待处理分享密码时间戳失败：无法从记录中提取时间戳用于排序。"
                        "可能原因：记录数据结构异常、时间戳字段缺失、或数据类型不匹配。"
                        "影响：该记录的排序位置可能不准确",
                        exc_info=True,
                    )
                    ts = 0
                items.append((ts, k))
            items.sort(key=lambda item: item[0], reverse=True)
            keep = set(k for _, k in items[: int(_PENDING_SHARE_PWD_MAX)])
            for k in list(_PENDING_SHARE_PWD.keys()):
                if k not in keep:
                    _PENDING_SHARE_PWD.pop(k, None)
    except Exception:
        biz.detail(
            "ℹ️ [待处理密码]清理待处理分享密码缓存失败：无法清理过期或超量的缓存记录。"
            "可能原因：字典操作异常、时间戳比较失败、或内存操作错误。"
            "影响：过期记录可能残留在内存中,占用少量内存空间",
            exc_info=True,
        )
        pass


def _pending_key(chat_id: int, user_id: int) -> tuple[int, int]:
    return (int(chat_id), int(user_id))


def _pending_cache_key(chat_id: int, user_id: int) -> str:
    return f"tg_pending_share_pwd:{int(chat_id)}:{int(user_id)}"


async def _pending_set_async(
    chat_id: int,
    user_id: int,
    *,
    share_code: str,
    share_host: str | None = None,
    hint_text: str | None = None,
    hint_text_raw: str | None = None,
    season: int | None = None,
) -> None:
    """Async version of _pending_set that avoids blocking the event loop."""
    try:
        _pending_cleanup()
        rec = {
            "ts": int(__import__("time").time()),
            "share_code": str(share_code or "").strip().lower(),
            "share_host": str(share_host or "").strip().lower(),
            "hint_text": str(hint_text or "").strip(),
            "hint_text_raw": str(hint_text_raw or "").strip(),
            "season": int(season) if season is not None else None,
        }
        _PENDING_SHARE_PWD[_pending_key(chat_id, user_id)] = rec
        try:
            await get_kv_store_async().set_json(_pending_cache_key(chat_id, user_id), rec, ttl_sec=int(_PENDING_SHARE_PWD_TTL_SEC))
        except Exception:
            biz.detail(
                "ℹ️ [待处理密码]持久化待处理分享密码失败：无法将待处理密码信息保存到持久化存储。"
                "可能原因：KV 存储不可用、序列化失败、或存储空间不足。"
                "影响：重启后该待处理密码信息会丢失,用户需要重新发送分享链接",
                exc_info=True,
            )
            pass
    except Exception:
        biz.detail(
            "ℹ️ [待处理密码]设置待处理分享密码失败：无法保存待处理密码信息到内存缓存。"
            "可能原因：数据结构构建失败、时间戳获取失败、或内存操作异常。"
            "影响：用户后续发送提取码时无法自动关联到分享链接",
            exc_info=True,
        )
        pass


async def _pending_pop_if_valid_async(chat_id: int, user_id: int) -> dict[str, Any] | None:
    """Async version of _pending_pop_if_valid that avoids blocking the event loop."""
    try:
        _pending_cleanup()
        k = _pending_key(chat_id, user_id)
        rec = _PENDING_SHARE_PWD.get(k)
        if not isinstance(rec, dict):
            rec = None
        if rec is None:
            try:
                rec2 = await get_kv_store_async().get_json(_pending_cache_key(chat_id, user_id))
                if isinstance(rec2, dict):
                    rec = rec2
                    _PENDING_SHARE_PWD[k] = dict(rec2)
            except Exception:
                biz.detail(
                    "ℹ️ [待处理密码]从持久化存储读取待处理分享密码失败：无法从 KV 存储中恢复待处理密码信息。"
                    "可能原因：KV 存储不可用、数据已过期、或反序列化失败。"
                    "影响：内存中没有该记录时无法恢复,用户需要重新发送分享链接",
                    exc_info=True,
                )
                rec = None
        if not isinstance(rec, dict):
            return None
        ts = int(rec.get("ts") or 0)
        now = int(__import__("time").time())
        if ts <= 0 or now - ts > int(_PENDING_SHARE_PWD_TTL_SEC):
            await _pending_clear_async(chat_id, user_id)
            return None
        return dict(rec)
    except Exception:
        biz.detail(
            "ℹ️ [待处理密码]获取待处理分享密码失败：无法读取待处理密码信息。"
            "可能原因：缓存清理失败、数据读取异常、或时间戳验证失败。"
            "影响：用户后续发送提取码时无法自动关联到分享链接",
            exc_info=True,
        )
        return None


async def _pending_clear_async(chat_id: int, user_id: int) -> None:
    """Async version of _pending_clear that avoids blocking the event loop."""
    try:
        _PENDING_SHARE_PWD.pop(_pending_key(chat_id, user_id), None)
    except Exception:
        biz.detail(
            "ℹ️ [待处理密码]清除内存中待处理分享密码失败：无法从内存缓存中删除待处理密码记录。"
            "可能原因：字典操作异常、键不存在、或内存操作错误。"
            "影响：记录可能残留在内存中,但会在下次清理时被移除",
            exc_info=True,
        )
        pass
    try:
        await get_kv_store_async().delete(_pending_cache_key(chat_id, user_id))
    except Exception:
        biz.detail(
            "ℹ️ [待处理密码]清除持久化待处理分享密码失败：无法从持久化存储中删除待处理密码记录。"
            "可能原因：KV 存储不可用、键不存在、或删除操作失败。"
            "影响：记录可能残留在持久化存储中,但会在 TTL 过期后自动清理",
            exc_info=True,
        )
        pass


def _pending_set(
    chat_id: int,
    user_id: int,
    *,
    share_code: str,
    share_host: str | None = None,
    hint_text: str | None = None,
    season: int | None = None,
) -> None:
    try:
        _pending_cleanup()
        rec = {
            "ts": int(__import__("time").time()),
            "share_code": str(share_code or "").strip().lower(),
            "share_host": str(share_host or "").strip().lower(),
            "hint_text": str(hint_text or "").strip(),
            "season": int(season) if season is not None else None,
        }
        _PENDING_SHARE_PWD[_pending_key(chat_id, user_id)] = rec
        # Persist across restarts (best-effort)
        try:
            get_kv_store().set_json(_pending_cache_key(chat_id, user_id), rec, ttl_sec=int(_PENDING_SHARE_PWD_TTL_SEC))
        except Exception:
            biz.detail(
                "ℹ️ [待处理密码]持久化待处理分享密码失败：无法将待处理密码信息保存到持久化存储。"
                "可能原因：KV 存储不可用、序列化失败、或存储空间不足。"
                "影响：重启后该待处理密码信息会丢失,用户需要重新发送分享链接",
                exc_info=True,
            )
            pass
    except Exception:
        biz.detail(
            "ℹ️ [待处理密码]设置待处理分享密码失败：无法保存待处理密码信息到内存缓存。"
            "可能原因：数据结构构建失败、时间戳获取失败、或内存操作异常。"
            "影响：用户后续发送提取码时无法自动关联到分享链接",
            exc_info=True,
        )
        pass


def _pending_pop_if_valid(chat_id: int, user_id: int) -> dict[str, Any] | None:
    try:
        _pending_cleanup()
        k = _pending_key(chat_id, user_id)
        rec = _PENDING_SHARE_PWD.get(k)
        if not isinstance(rec, dict):
            rec = None
        # Fall back to persistent cache if in-memory missing (e.g. after restart)
        if rec is None:
            try:
                rec2 = get_kv_store().get_json(_pending_cache_key(chat_id, user_id))
                if isinstance(rec2, dict):
                    rec = rec2
                    _PENDING_SHARE_PWD[k] = dict(rec2)
            except Exception:
                biz.detail(
                    "ℹ️ [待处理密码]从持久化存储读取待处理分享密码失败：无法从 KV 存储中恢复待处理密码信息。"
                    "可能原因：KV 存储不可用、数据已过期、或反序列化失败。"
                    "影响：内存中没有该记录时无法恢复,用户需要重新发送分享链接",
                    exc_info=True,
                )
                rec = None
        if not isinstance(rec, dict):
            return None
        ts = int(rec.get("ts") or 0)
        now = int(__import__("time").time())
        if ts <= 0 or now - ts > int(_PENDING_SHARE_PWD_TTL_SEC):
            _pending_clear(chat_id, user_id)
            return None
        return dict(rec)
    except Exception:
        biz.detail(
            "ℹ️ [待处理密码]获取待处理分享密码失败：无法读取待处理密码信息。"
            "可能原因：缓存清理失败、数据读取异常、或时间戳验证失败。"
            "影响：用户后续发送提取码时无法自动关联到分享链接",
            exc_info=True,
        )
        return None


def _pending_clear(chat_id: int, user_id: int) -> None:
    try:
        _PENDING_SHARE_PWD.pop(_pending_key(chat_id, user_id), None)
    except Exception:
        biz.detail(
            "ℹ️ [待处理密码]清除内存中待处理分享密码失败：无法从内存缓存中删除待处理密码记录。"
            "可能原因：字典操作异常、键不存在、或内存操作错误。"
            "影响：记录可能残留在内存中,但会在下次清理时被移除",
            exc_info=True,
        )
        pass
    try:
        get_kv_store().delete(_pending_cache_key(chat_id, user_id))
    except Exception:
        biz.detail(
            "ℹ️ [待处理密码]清除持久化待处理分享密码失败：无法从持久化存储中删除待处理密码记录。"
            "可能原因：KV 存储不可用、键不存在、或删除操作失败。"
            "影响：记录可能残留在持久化存储中,但会在 TTL 过期后自动清理",
            exc_info=True,
        )
        pass


pending_set_async = _pending_set_async
pending_pop_if_valid_async = _pending_pop_if_valid_async
pending_set = _pending_set
pending_pop_if_valid = _pending_pop_if_valid


__all__ = [
    "_pending_clear",
    "_pending_clear_async",
    "_pending_pop_if_valid",
    "_pending_pop_if_valid_async",
    "_pending_set",
    "_pending_set_async",
]

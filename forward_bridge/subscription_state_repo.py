from __future__ import annotations

import asyncio
import copy
from typing import Any

from core.logging import get_biz_logger
from core.task_registry import create_task_logged

from .mediahelp_instance import assert_mediahelp_target_current, mediahelp_target
from .sub_cache import SUB_CACHE as SUB_CACHE
from .sub_cache import get_subscriptions_snapshot, refresh_sub_cache, refresh_sub_cache_strict
from .subscription_identity import SubscriptionStateUnavailable, lookup_entry
from .subscription_receipts import clear_state, confirm_subscription, load_state, params_match_entry, receipt_entry

biz = get_biz_logger(__name__)


def _copy_entry(entry: dict[str, Any] | None) -> dict[str, Any] | None:
    return copy.deepcopy(entry) if entry is not None else None


def _parse_tmdb_id(tmdb_id: int) -> int | None:
    try:
        return int(tmdb_id)
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ Forward 订阅状态读取忽略无效 TMDB ID：无法将输入转换为整数。",
            tmdb_id=repr(tmdb_id),
            原因=type(e).__name__,
        )
        return None


class SubscriptionStateRepo:
    """订阅状态读取边界。"""

    async def get_entry(self, tmdb_id: int, media_type: str = "") -> dict[str, Any] | None:
        with mediahelp_target():
            return await self._get_entry(tmdb_id, media_type)

    async def _get_entry(self, tmdb_id: int, media_type: str = "") -> dict[str, Any] | None:
        tmdb_int = _parse_tmdb_id(tmdb_id)
        if tmdb_int is None:
            return None

        entry = lookup_entry(get_subscriptions_snapshot(), tmdb_int, media_type)
        if entry is not None:
            return _copy_entry(entry)

        try:
            await asyncio.wait_for(asyncio.shield(refresh_sub_cache()), timeout=0.25)
        except asyncio.TimeoutError:
            pass
        except SubscriptionStateUnavailable:
            raise
        except Exception as e:
            biz.detail(
                "ℹ️ Forward 订阅缓存短刷新失败：已降级为读取当前缓存并安排后台刷新。",
                原因=type(e).__name__,
            )

        assert_mediahelp_target_current()
        entry = lookup_entry(get_subscriptions_snapshot(), tmdb_int, media_type)
        if entry is not None:
            return _copy_entry(entry)

        try:
            create_task_logged(refresh_sub_cache(), name="refresh_sub_cache", log=biz)
        except (RuntimeError, ValueError):
            pass
        return _copy_entry(lookup_entry(get_subscriptions_snapshot(), tmdb_int, media_type))

    async def refresh_remote_entry(self, tmdb_id: int, media_type: str = "") -> dict[str, Any] | None:
        """Read current remote facts without synthesizing or clearing local receipts."""
        with mediahelp_target():
            snapshot = await refresh_sub_cache_strict()
            assert_mediahelp_target_current()
            return _copy_entry(lookup_entry(snapshot, tmdb_id, media_type, strict=True))

    async def refresh_entry(self, tmdb_id: int, media_type: str = "") -> dict[str, Any] | None:
        """强制刷新远端订阅缓存后读取指定条目。"""
        with mediahelp_target():
            return await self._refresh_entry(tmdb_id, media_type)

    async def _refresh_entry(self, tmdb_id: int, media_type: str = "") -> dict[str, Any] | None:
        tmdb_int = _parse_tmdb_id(tmdb_id)
        if tmdb_int is None:
            return None

        entry = await self.refresh_remote_entry(tmdb_int, media_type)
        if not media_type:
            return entry
        state = load_state(media_type, tmdb_int)
        if state and state.get("state") == "uncertain" and entry and len(entry.get("subscriptions") or []) > 1:
            raise SubscriptionStateUnavailable("state_unavailable: multiple remote UUIDs cannot confirm the uncertain creation")
        # A TMDB cache entry can aggregate several UUIDs. Only the receipt's own record proves a write.
        receipt_record = entry
        if state and entry and entry.get("subscriptions") and state.get("uuid"):
            receipt_record = next((record for record in entry["subscriptions"] if record.get("uuid") == state["uuid"]), None)
        if state and state.get("execute_pending") and not params_match_entry(state, receipt_record):
            raise SubscriptionStateUnavailable("state_unavailable: pending execution requires remote subscription reconciliation")
        if state and state.get("state") == "updating":
            if not params_match_entry(state, receipt_record):
                raise SubscriptionStateUnavailable("state_unavailable: subscription update requires remote params reconciliation")
            if state.get("execute_pending"):
                confirm_subscription(
                    media_type, tmdb_int, state["uuid"], state["selected_seasons"], params=receipt_record["raw"]["params"], execute_pending=True
                )
                state = load_state(media_type, tmdb_int)
            else:
                clear_state(media_type, tmdb_int)
                return entry
        receipt = receipt_entry(state)
        if receipt and (not receipt_record or not _entry_covers_receipt(receipt_record, receipt)):
            return receipt
        if state and state.get("params_digest") and not params_match_entry(state, receipt_record):
            raise SubscriptionStateUnavailable("state_unavailable: subscription params reconciliation required")
        if entry and state and not state.get("execute_pending") and isinstance(entry.get("uuid"), str) and entry["uuid"].strip():
            clear_state(media_type, tmdb_int)
        return entry


def _entry_covers_receipt(entry: dict, receipt: dict) -> bool:
    if receipt.get("params_digest") and not params_match_entry(receipt, entry):
        return False
    if str(entry.get("uuid")) != str(receipt.get("uuid")):
        return False
    actual, confirmed = entry.get("selected_seasons") or [], receipt.get("selected_seasons") or []
    return not actual or (bool(confirmed) and set(confirmed).issubset(actual))

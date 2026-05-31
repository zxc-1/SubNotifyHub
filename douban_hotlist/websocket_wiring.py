"""WebSocket 实时推送注入逻辑（Hotlist 快照更新）。

在 Hotlist 服务启动时调用 wire_hotlist_realtime_push()，将 WebSocket 推送回调注入到
store_snapshot_ops 模块，使得快照更新时自动推送事件到前端。
"""

from __future__ import annotations


def wire_hotlist_realtime_push() -> None:
    """为 Hotlist store 注入 WebSocket 实时推送回调。"""
    from core.env_utils import env_bool

    if not env_bool("WEBSOCKET_ENABLED", True):
        return

    from core.logging import get_biz_logger
    from core.websocket.channels import HOTLIST_SNAPSHOTS
    from core.websocket.event_bus import get_event_bus

    from . import store_snapshot_ops

    biz = get_biz_logger(__name__)

    def _on_snapshot_change(data: dict) -> None:
        """快照变更回调：推送到 WebSocket 频道。"""
        try:
            event_bus = get_event_bus()
            if not event_bus.is_active:
                return

            list_key = data.get("list_key", "")
            status = data.get("status", "unknown")

            # 构造前端需要的快照数据
            snapshot_data = {
                "list_key": list_key,
                "status": status,
            }

            if status == "success":
                snapshot_data.update(
                    {
                        "list_title": data.get("list_title", ""),
                        "last_success_ts": data.get("last_success_ts", 0.0),
                        "last_items": data.get("last_items", []),
                        "last_hash": data.get("last_hash", ""),
                    }
                )
            elif status == "error":
                snapshot_data.update(
                    {
                        "last_error_ts": data.get("last_error_ts", 0.0),
                        "last_error_reason": data.get("last_error_reason", ""),
                        "last_error_detail": data.get("last_error_detail", ""),
                    }
                )

            from core.suppress import suppress

            suppress(
                site="hotlist:websocket_push",
                exc=None,
                logger=None,
                fallback=None,
                call=lambda: event_bus.emit(HOTLIST_SNAPSHOTS, "snapshot.updated", {"snapshot": snapshot_data}),
            )
            biz.detail("Hotlist 快照变更已推送", list_key=list_key, status=status)
        except Exception as e:
            # 外层异常：导入失败等，静默忽略（WebSocket 推送是非阻塞增强功能）
            from core.suppress import suppress

            suppress(site="hotlist:websocket_outer", exc=e, logger=None, fallback=None)

    store_snapshot_ops.set_on_snapshot_change(_on_snapshot_change)

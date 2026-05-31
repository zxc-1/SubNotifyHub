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

    from core.logging.bizlog import biz
    from core.websocket.channels import HOTLIST_SNAPSHOTS
    from core.websocket.event_bus import event_bus

    from . import store_snapshot_ops

    def _on_snapshot_change(data: dict) -> None:
        """快照变更回调：推送到 WebSocket 频道。"""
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

        event_bus.emit(HOTLIST_SNAPSHOTS, "snapshot.updated", {"snapshot": snapshot_data})
        biz.detail("Hotlist 快照变更已推送", list_key=list_key, status=status)

    store_snapshot_ops.set_on_snapshot_change(_on_snapshot_change)

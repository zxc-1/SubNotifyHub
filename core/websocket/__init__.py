"""WebSocket 实时推送基础设施。

模块组成：
- ``models``：WSEvent / WSControlMessage 消息模型
- ``channels``：频道常量与参数化构造函数
- ``manager``：ConnectionManager 连接注册 + 频道订阅 + 广播
- ``event_bus``：模块级单例 EventBus + 顶层 ``emit()``（业务层入口）
- ``service``：WebSocketDispatchService 分发服务（实现 Service 协议）
- ``auth``：get_admin_user_ws 握手鉴权

业务层只需 ``from core.websocket import emit``；端点/接线层按需取其余符号。
懒加载导出（仿 ``core/services/__init__.py``），避免导入期副作用与潜在循环依赖。
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import core.websocket.auth as _auth
    import core.websocket.event_bus as _event_bus
    import core.websocket.manager as _manager
    import core.websocket.service as _service

    ConnectionManager = _manager.ConnectionManager
    get_connection_manager = _manager.get_connection_manager
    EventBus = _event_bus.EventBus
    get_event_bus = _event_bus.get_event_bus
    emit = _event_bus.emit
    WebSocketDispatchService = _service.WebSocketDispatchService
    get_admin_user_ws = _auth.get_admin_user_ws

__all__ = [
    "ConnectionManager",
    "get_connection_manager",
    "EventBus",
    "get_event_bus",
    "emit",
    "WebSocketDispatchService",
    "get_admin_user_ws",
]

_EXPORT_TARGETS = {
    "ConnectionManager": (".manager", "ConnectionManager"),
    "get_connection_manager": (".manager", "get_connection_manager"),
    "EventBus": (".event_bus", "EventBus"),
    "get_event_bus": (".event_bus", "get_event_bus"),
    "emit": (".event_bus", "emit"),
    "WebSocketDispatchService": (".service", "WebSocketDispatchService"),
    "get_admin_user_ws": (".auth", "get_admin_user_ws"),
}


def __getattr__(name: str):
    target = _EXPORT_TARGETS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    return getattr(import_module(module_name, __name__), attr_name)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))

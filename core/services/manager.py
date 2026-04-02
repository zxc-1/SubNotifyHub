from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List

from core.logging import get_biz_logger_adapter

from .base import Service

logger = get_biz_logger_adapter(__name__)


@dataclass
class _SvcItem:
    svc: Service
    critical: bool = True


class ServiceManager:
    """Start/stop a set of services.

    Design:
    - Services can be marked as *critical* (fail-fast) or *optional* (degraded).
    - start_all(): starts in registration order.
    - stop_all(): stops in reverse order.

    Failure policy:
    - critical service fails -> raise to abort startup
    - optional service fails -> log a warning and continue
      (unless continue_on_error=False, in which case we still raise)
    """

    def __init__(self, services: Iterable[Service] | None = None) -> None:
        self._services: List[_SvcItem] = [_SvcItem(svc=s, critical=True) for s in (services or [])]

    @property
    def services(self) -> List[Service]:
        return [x.svc for x in self._services]

    def add(self, svc: Service, *, critical: bool = True) -> None:
        self._services.append(_SvcItem(svc=svc, critical=bool(critical)))

    async def start_all(self, *, continue_on_error: bool = False) -> None:
        for item in self._services:
            svc = item.svc
            name = getattr(svc, "name", type(svc).__name__)
            try:
                logger.run(
                    "启动服务：准备启动服务。无需操作。",
                    服务=name,
                    critical=bool(item.critical),
                    step="services",
                    phase="start",
                )
                await svc.start()
                logger.ok(
                    "服务启动成功：服务已启动并可用。无需操作。",
                    服务=name,
                    critical=bool(item.critical),
                    step="services",
                    phase="start",
                )
            except Exception:
                if item.critical:
                    logger.fail(
                        "❌ 启动关键服务失败：关键服务无法启动。影响：系统启动将中止，功能不可用。建议：检查依赖/配置/网络后修复并重启。",
                        服务=name,
                        exc_info=True,
                        step="services",
                        phase="start",
                    )
                    raise

                logger.warn(
                    "⚠️ 启动可选服务失败：服务启动失败已降级继续。影响：相关功能可能不可用。建议：查看 traceback 并修复后重启。",
                    服务=name,
                    exc_info=True,
                    step="services",
                    phase="start",
                )
                if not continue_on_error:
                    raise

    async def stop_all(self) -> None:
        for item in reversed(self._services):
            svc = item.svc
            name = getattr(svc, "name", type(svc).__name__)
            try:
                logger.run(
                    "停止服务：准备停止服务。无需操作。",
                    服务=name,
                    critical=bool(item.critical),
                    step="services",
                    phase="stop",
                )
                await svc.stop()
                logger.ok(
                    "服务停止成功：服务已停止并释放资源。无需操作。",
                    服务=name,
                    critical=bool(item.critical),
                    step="services",
                    phase="stop",
                )
            except Exception:
                logger.fail(
                    "❌ 服务停止失败：停止服务时发生异常。影响：可能存在资源未释放或后台任务残留。建议：查看 traceback 并检查依赖连接/任务线程。",
                    服务=name,
                    exc_info=True,
                    step="services",
                    phase="stop",
                )

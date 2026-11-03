"""WebSocket real-time push wiring for crawler run status changes."""

from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


def _settings_bool(value: object, *, default: bool = True) -> bool:
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
        return bool(default)
    if value is None:
        return bool(default)
    return bool(value)


def wire_crawler_realtime_push() -> None:
    """为 crawler run store 注入 WebSocket 实时推送回调（任务状态变更 → 广播到 crawler.tasks 频道）。

    设计：
    - 回调只在 ``WEBSOCKET_ENABLED`` 开启时挂载；关闭则保持 None（零开销）。
    - 回调内部全程 try/except 兜底：实时推送是增强能力，绝不能拖垮任务主流程。
    - payload 转换为前端 Task 格式（与 REST API 同构），前端可直接 patch 本地任务列表。
    - emit 前用 ``event_bus.is_active`` 短路：分发服务未启动时跳过昂贵的序列化。
    """
    try:
        from settings.runtime import get_settings

        settings = get_settings()
        if not _settings_bool(getattr(settings, "WEBSOCKET_ENABLED", True), default=True):
            return
    except Exception:
        return

    from fastapi.encoders import jsonable_encoder

    from core.websocket import emit, get_event_bus
    from core.websocket.channels import CRAWLER_TASKS
    from crawler.runs.store import set_on_run_status_change

    bus = get_event_bus()

    def _on_run_change(data: dict[str, Any]) -> None:
        """Crawler run 状态变更回调：把一次 run 的状态推到 WebSocket（crawler.tasks / task.updated）。

        推的是 run 不是任务：payload.task.id 是 run_id，任务 id 在 plan_id；字段也只有下面这些，
        和 REST /admin/crawler/api/tasks 的任务对象不同构。前端只能拿它当「该刷新了」的信号，
        不能按 id 合并进任务列表（会多出空任务卡）。

        参数 data 包含：
        - run_id: str
        - plan_id: str
        - status: 'running' | 'success' | 'failed'
        - summary: dict (jobs_total, jobs_success, jobs_failed, etc.)
        - started_at: str (ISO 8601, 仅任务开始时)
        - finished_at: str (ISO 8601, 仅终态)
        """
        if not bus.is_active:
            return
        try:
            # 一次 run 的状态（id 是 run_id），见上面 docstring
            task_payload = {
                "id": data["run_id"],
                "plan_id": data["plan_id"],
                "status": data["status"],
                "summary": data.get("summary", {}),
            }
            if "started_at" in data:
                task_payload["started_at"] = data["started_at"]
            if "finished_at" in data:
                task_payload["finished_at"] = data["finished_at"]

            payload = jsonable_encoder({"task": task_payload})
            emit(CRAWLER_TASKS, "task.updated", payload)
        except Exception:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：Crawler 任务实时推送失败（已抑制，不影响任务执行）。"
                "建议：查看 traceback 确认序列化/事件总线状态；必要时设置 BIZ_DETAIL=1 输出细节。",
                key="crawler.realtime_push.failed",
                exc_info=True,
            )

    set_on_run_status_change(_on_run_change)

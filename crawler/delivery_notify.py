from __future__ import annotations

import json
from typing import Any

from core.suppress import suppress
from core.time_utils import utc_now
from crawler.notify import send_tg


def _coerce_bool(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return bool(default)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
        return bool(default)
    return bool(value)


def _cfg_deliver_notify_enabled(cfg: Any) -> bool:
    """Global delivery notify switch.

    Compatibility:
    - prefer `deliver_notify_enabled`
    - default True
    """

    if cfg is None:
        return True
    try:
        v = cfg.deliver_notify_enabled
        if v is not None:
            return _coerce_bool(v, default=True)
    except (AttributeError, TypeError):
        pass
    return True


def _cfg_terminal_notify_default(cfg: Any, terminal_status: str) -> bool:
    terminal_status = (terminal_status or "").strip().lower()
    if cfg is None:
        return True

    if terminal_status == "success":
        try:
            v = cfg.deliver_notify_success
            if v is not None:
                return _coerce_bool(v, default=True)
        except (AttributeError, TypeError):
            pass
        return True

    if terminal_status == "failed":
        try:
            v = cfg.deliver_notify_failed
            if v is not None:
                return _coerce_bool(v, default=True)
        except (AttributeError, TypeError):
            pass
        return True

    return False


def _task_notify_allowed(task: dict[str, Any], terminal_status: str, *, cfg: Any) -> bool:
    """Task-level notify flags.

    Columns on crawler.crawler_delivery_tasks:
    - notify_success: whether success notification is enabled
    - notify_failed: whether failure notification is enabled

    Historical default (when NULL): fallback to runtime config,
    so operators can switch success/failed behavior globally.
    """

    terminal_status = (terminal_status or "").strip().lower()
    if terminal_status == "success":
        v = task.get("notify_success")
        if v is None:
            return _cfg_terminal_notify_default(cfg, terminal_status)
        return _coerce_bool(v, default=_cfg_terminal_notify_default(cfg, terminal_status))
    if terminal_status == "failed":
        v = task.get("notify_failed")
        if v is None:
            return _cfg_terminal_notify_default(cfg, terminal_status)
        return _coerce_bool(v, default=_cfg_terminal_notify_default(cfg, terminal_status))
    # non-terminal states never notify
    return False


async def record_notify_result(
    pool: Any,
    *,
    task_id: str,
    ok: bool,
    channel: str = "tg",
    error: str | None = None,
    terminal_status: str | None = None,
) -> None:
    """Persist notification attempt result for troubleshooting."""

    try:
        payload = {
            "ok": bool(ok),
            "channel": str(channel or ""),
            "error": (str(error) if error else ""),
            "status": (str(terminal_status) if terminal_status else ""),
            "at": utc_now().replace(tzinfo=None).isoformat(timespec="seconds"),
        }
        await pool.execute(
            """
            UPDATE crawler.crawler_delivery_tasks
            SET notified_at = now(),
                meta = json_set(COALESCE(meta, '{}'), '$.notify', json(COALESCE($2, '{}'))),
                updated_at = now()
            WHERE id = $1
            """,
            str(task_id),
            json.dumps(payload, ensure_ascii=False),
        )
    except Exception as e:
        # best-effort; never block delivery loops, but keep a visible breadcrumb for troubleshooting.
        suppress(site="crawler/delivery_notify:record_notify_result", exc=e, fallback=None)
        return


async def try_notify_delivery(
    pool: Any,
    *,
    cfg: Any,
    task: dict[str, Any],
    terminal_status: str,
    message: str,
    biz: Any,
) -> None:
    """Send TG notification for a delivery task (success/failure) with robust logging.

    This function is intentionally *best-effort*:
    - respects global + task-level switches
    - never raises (so it won't kill delivery loops)
    - records outcome to DB for troubleshooting
    """

    task_id = str(task.get("id") or "")
    if not task_id:
        return

    # Global switch
    if not _cfg_deliver_notify_enabled(cfg):
        try:
            biz.info(
                "ℹ️ 投递结果通知已跳过：全局开关未开启（不影响投递流程）。",
                reason="global_disabled",
                task_id=task_id,
            )
        except Exception as e:
            suppress(site="crawler/delivery_notify:log_skip_global", exc=e, logger=biz, fallback=None)
        return

    # Task-level flags (default: fail-only)
    if not _task_notify_allowed(task, terminal_status=terminal_status, cfg=cfg):
        try:
            biz.info(
                "ℹ️ 投递结果通知已跳过：该任务未开启通知（按配置跳过）。",
                reason="task_disabled",
                task_id=task_id,
                status=str(terminal_status),
            )
        except Exception as e:
            suppress(site="crawler/delivery_notify:log_skip_task", exc=e, logger=biz, fallback=None)
        return

    try:
        biz.step(
            "发送投递结果通知：开始发送到 Telegram。",
            task_id=task_id,
            status=str(terminal_status),
        )
    except Exception as e:
        suppress(site="crawler/delivery_notify:log_step_send", exc=e, logger=biz, fallback=None)

    try:
        await send_tg(message)
        await record_notify_result(
            pool,
            task_id=task_id,
            ok=True,
            channel="tg",
            terminal_status=str(terminal_status),
        )
        try:
            biz.ok(
                "✅ 投递结果通知已发送：Telegram 通知成功。",
                task_id=task_id,
                status=str(terminal_status),
            )
        except Exception as e:
            suppress(site="crawler/delivery_notify:log_ok_sent", exc=e, logger=biz, fallback=None)
    except Exception as e:
        await record_notify_result(
            pool,
            task_id=task_id,
            ok=False,
            channel="tg",
            error=str(e)[:300],
            terminal_status=str(terminal_status),
        )
        try:
            biz.fail(
                "❌ 投递结果通知发送失败：Telegram 通知未发送。建议：请检查 TG 配置/网络，并查看 traceback 定位原因。",
                task_id=task_id,
                status=str(terminal_status),
                exc=e,
            )
        except Exception as e2:
            # last resort: don't raise
            suppress(site="crawler/delivery_notify:log_fail_failed", exc=e2, logger=biz, fallback=None)
            return

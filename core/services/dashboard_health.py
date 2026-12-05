from __future__ import annotations

import asyncio
import importlib
import time
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Dict, Tuple

from core.env_utils import env_float
from core.exceptions import build_degraded_context
from core.http import get_http_client
from core.log_helper import log_helper
from core.logging import get_biz_logger_adapter
from core.suppress import suppress
from core.task_registry import TaskRegistry
from ports.tg_bot_api import tg_call_json
from settings.runtime import get_settings

logger = get_biz_logger_adapter(__name__)


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _short_err(e: Exception, limit: int = 220) -> str:
    try:
        msg = str(e)
    except Exception:
        msg = ""
    msg = (msg or "").replace("\n", " ").strip()
    if len(msg) > limit:
        msg = msg[:limit] + "…"
    return f"{type(e).__name__}:{msg}" if msg else type(e).__name__


@log_helper
def _warn_dashboard_health(message: str, *, key: str, site: str, reason: str, exc_info: bool = True) -> None:
    logger.warn_once(
        message,
        key=key,
        site=site,
        reason=reason,
        degraded=asdict(
            build_degraded_context(
                source=site,
                reason=reason,
                recovered_by="dashboard_health.warn_once",
                impact_scope="dashboard_health",
            )
        ),
        exc_info=exc_info,
    )


async def _check_emby() -> Tuple[bool, str, int]:
    s = get_settings()
    base = str(getattr(s, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
    api_key = str(getattr(s, "EMBY_API_KEY", "") or "").strip()
    if not base or not api_key:
        return False, "not_configured", 0

    url = f"{base}/Items/Counts"
    params = {"api_key": api_key}
    client = await get_http_client()
    t0 = time.monotonic()
    try:
        resp = await client.get(url, params=params, timeout=10.0)
        dt = int((time.monotonic() - t0) * 1000)
        if resp.status_code == 200:
            return True, "", dt
        return False, f"http_{resp.status_code}", dt
    except Exception as e:
        dt = int((time.monotonic() - t0) * 1000)
        return False, _short_err(e), dt


async def _check_telegram() -> Tuple[bool, str, int]:
    s = get_settings()
    token = str(getattr(s, "TG_BOT_TOKEN", "") or "").strip()
    if not token:
        return False, "not_configured", 0

    t0 = time.monotonic()
    try:
        data = None
        for attempt in range(2):
            data = await tg_call_json("getMe", token=token, timeout=10.0)
            if data is not None or attempt >= 1:
                break
            await asyncio.sleep(0.6)
        dt = int((time.monotonic() - t0) * 1000)
        if not data:
            return False, "no_response", dt
        if bool(data.get("ok")):
            return True, "", dt
        desc = str((data.get("description") or "")).strip()
        return False, desc or "not_ok", dt
    except Exception as e:
        dt = int((time.monotonic() - t0) * 1000)
        return False, _short_err(e), dt


async def _check_cloud115() -> Tuple[bool, str, int]:
    s = get_settings()
    cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
    if not cookie:
        return False, "not_configured", 0

    t0 = time.monotonic()
    try:
        mod = importlib.import_module("integrations.cloud115.health")
        _check_cookie_once = mod._check_cookie_once
        ok, err = await _check_cookie_once(timeout=6.0)
        dt = int((time.monotonic() - t0) * 1000)
        if ok:
            return True, "", dt
        return False, err or "unauthorized", dt
    except Exception as e:
        dt = int((time.monotonic() - t0) * 1000)
        return False, _short_err(e), dt


async def _check_mediahelp() -> Tuple[bool, str, int]:
    base = ""
    try:
        from forward_bridge.config import get_mediahelp_base

        base = str(get_mediahelp_base() or "").strip()
    except Exception:
        base = ""

    try:
        from forward_bridge.http_client import have_token, mh_request_json
    except Exception as e:
        return False, f"import_failed:{type(e).__name__}", 0

    if not base:
        return False, "not_configured", 0
    if not have_token():
        return False, "token_missing", 0

    t0 = time.monotonic()
    try:
        # quiet：重试照旧（偶发一次 503 / 超时不会让服务卡变红），但每次重试和最终失败不再记告警，
        # 否则目标一直不可达时（例如 MEDIAHELP_BASE 填的 Docker 容器名在本进程解析不了）每分钟刷几条。
        # 失败和恢复改由 run_once 按状态变化各记一条。
        status, _data, err, _snip = await mh_request_json(
            "GET",
            "/api/v1/subscription/config/defaults",
            ctx="dashboard_health",
            timeout=12.0,
            with_auth=True,
            retry_on_401=False,
            quiet=True,
        )
        dt = int((time.monotonic() - t0) * 1000)
        if int(status) == 200:
            return True, "", dt
        if int(status) == 401:
            return False, "unauthorized", dt
        return False, err or f"http_{status}", dt
    except Exception as e:
        dt = int((time.monotonic() - t0) * 1000)
        return False, _short_err(e), dt


def _init_state(app: Any) -> None:
    try:
        if getattr(app.state, "dashboard_health", None) is None:
            app.state.dashboard_health = {"updated_at": "", "services": {}}
    except Exception:
        _warn_dashboard_health(
            "⚠️ 已忽略异常并继续执行：_init_state 内部发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
            key="dashboard_health:init_state_failed",
            site="dashboard_health._init_state",
            reason="state_init_failed",
        )
        pass


def _update_service(state: Dict[str, Any], name: str, *, ok: bool, err: str, latency_ms: int, configured: bool) -> None:
    services = state.setdefault("services", {})
    cur = services.get(name) or {}
    fail_count = int(cur.get("fail_count") or 0)

    if not configured:
        services[name] = {
            "configured": False,
            "ok": False,
            "status": "not_configured",
            "error": "",
            "latency_ms": 0,
            "checked_at": _iso_now(),
            "fail_count": 0,
        }
        return

    if ok:
        services[name] = {
            "configured": True,
            "ok": True,
            "status": "ok",
            "error": "",
            "latency_ms": int(latency_ms or 0),
            "checked_at": _iso_now(),
            "fail_count": 0,
        }
        return

    services[name] = {
        "configured": True,
        "ok": False,
        "status": "fail",
        "error": str(err or "fail"),
        "latency_ms": int(latency_ms or 0),
        "checked_at": _iso_now(),
        "fail_count": fail_count + 1,
    }


def _log_mediahelp_probe_change(prev: Dict[str, Any], cur: Dict[str, Any]) -> None:
    """MediaHelp 探活开始失败时记一条告警、恢复时记一条，持续失败期间不重复提示。

    探活的重试不再逐次告警（见 _check_mediahelp），MediaHelp 不可用时常规日志里只有这两条；其余几项在这里只更新仪表盘状态。
    """
    was_failing = prev.get("status") == "fail"
    status = cur.get("status")
    if status == "fail" and not was_failing:
        error = str(cur.get("error") or "fail")
        logger.warn(
            f"MediaHelp 探活失败：{error}。仪表盘服务卡已标为异常，之后照常定时重查，持续失败不再重复提示，恢复时再记一条。"
            "建议：确认 MediaHelp 在运行、MEDIAHELP_BASE 从本进程能访问（Docker 容器名只在容器网络里能解析）、令牌仍有效。",
            原因=error,
        )
    elif status == "ok" and was_failing:
        failures = int(prev.get("fail_count") or 0)
        logger.ok(f"MediaHelp 探活恢复：此前连续失败 {failures} 次。", 连续失败=failures)


async def run_once(app: Any, *, emit_ws: bool = True) -> Dict[str, Any]:
    _init_state(app)
    state = getattr(app.state, "dashboard_health", {"services": {}})

    s = get_settings()
    emby_cfg = bool(str(getattr(s, "EMBY_BASE_URL", "") or "").strip() and str(getattr(s, "EMBY_API_KEY", "") or "").strip())
    tg_cfg = bool(str(getattr(s, "TG_BOT_TOKEN", "") or "").strip())
    c115_cfg = bool(str(getattr(s, "CLOUD115_COOKIE", "") or "").strip())

    ok, err, dt = await _check_emby()
    _update_service(state, "emby", ok=ok, err=err, latency_ms=dt, configured=emby_cfg)

    ok, err, dt = await _check_telegram()
    _update_service(state, "telegram", ok=ok, err=err, latency_ms=dt, configured=tg_cfg)

    ok, err, dt = await _check_cloud115()
    _update_service(state, "cloud115", ok=ok, err=err, latency_ms=dt, configured=c115_cfg)

    from application.usecases.subscription_entrypoints import native_selected, native_status

    if native_selected(s):
        observed = native_status()
        _update_service(state, "mediahelp", ok=False, err="", latency_ms=0, configured=False)
        _update_service(state, "media_runtime", ok=observed["ready"], err=observed["reason"] or "", latency_ms=0, configured=True)
        state["services"]["media_runtime"]["backend_instance_id"] = observed["backend_instance_id"]
    else:
        state["services"].pop("media_runtime", None)
        prev_mediahelp = dict((state.get("services") or {}).get("mediahelp") or {})
        ok, err, dt = await _check_mediahelp()
        if err == "not_configured":
            _update_service(state, "mediahelp", ok=False, err="", latency_ms=0, configured=False)
        else:
            _update_service(state, "mediahelp", ok=ok, err=err, latency_ms=dt, configured=True)
        _log_mediahelp_probe_change(prev_mediahelp, state["services"]["mediahelp"])

    state["updated_at"] = _iso_now()
    try:
        app.state.dashboard_health = state
    except Exception:
        _warn_dashboard_health(
            "⚠️ 已忽略异常并继续执行：run_once.store_state 写入 dashboard_health 状态失败，已降级继续（不影响主流程）。"
            "建议：如频繁出现请检查 app.state 写入链路，并结合日志堆栈定位。",
            key="dashboard_health:state_store_failed",
            site="dashboard_health.run_once.store_state",
            reason="state_store_failed",
        )
        pass

    if emit_ws:
        # 推送后台健康状态变化到 WebSocket。HTTP refresh 调用会关闭该广播，避免
        # 「/dashboard/services?refresh=1 → run_once → WS → 前端再 refresh」自激循环。
        try:
            from core.websocket import emit, get_event_bus
            from core.websocket.channels import DASHBOARD_HEALTH

            bus = get_event_bus()
            if bus.is_active:
                try:
                    emit(
                        DASHBOARD_HEALTH,
                        "health.updated",
                        {
                            "services": state.get("services", {}),
                            "updated_at": state.get("updated_at", ""),
                        },
                    )
                except Exception as push_err:
                    suppress(site="dashboard_health:run_once:websocket_push", exc=push_err, logger=None, fallback=None)
        except Exception as e:
            # 外层异常：导入失败、事件总线未初始化等，静默忽略（WebSocket 推送是非阻塞增强功能）
            suppress(site="dashboard_health:websocket_outer", exc=e, logger=None, fallback=None)

    return state


class DashboardHealthService:
    name = "dashboard_health"

    def __init__(self, *, app: Any, registry: TaskRegistry, interval_sec: float = 60.0) -> None:
        self._app = app
        self._reg = registry
        self._interval = float(interval_sec or 60.0)
        self._stop_evt: asyncio.Event | None = None

    async def start(self) -> None:
        _init_state(self._app)

        # Optional runtime override via ENV (do not use os.getenv directly; keep config access consistent).
        try:
            self._interval = max(10.0, float(env_float("DASHBOARD_HEALTHCHECK_INTERVAL_SEC", float(self._interval))))
        except Exception:
            _warn_dashboard_health(
                "⚠️ 已忽略异常并继续执行：start.interval_override 内部发生异常，已降级继续（不影响主流程）。"
                "建议：如频繁出现请检查环境变量读取与异常堆栈，并结合日志字段定位。",
                key="dashboard_health:interval_override_failed",
                site="dashboard_health.start.interval_override",
                reason="interval_override_failed",
            )
            pass

        stop_evt = asyncio.Event()
        self._stop_evt = stop_evt

        async def _loop() -> None:
            try:
                await run_once(self._app)
            except Exception:
                _warn_dashboard_health(
                    "⚠️ 非关键异常已忽略：Dashboard 健康检查：首次执行失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    key="dashboard_health:first_run_failed",
                    site="dashboard_health.start.first_run",
                    reason="first_run_failed",
                )

            while not stop_evt.is_set():
                try:
                    await asyncio.wait_for(stop_evt.wait(), timeout=self._interval)
                    break
                except asyncio.TimeoutError:
                    pass
                try:
                    await run_once(self._app)
                except Exception:
                    _warn_dashboard_health(
                        "⚠️ 非关键异常已忽略：Dashboard 健康检查：执行失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        key="dashboard_health:periodic_run_failed",
                        site="dashboard_health.start.periodic_run",
                        reason="periodic_run_failed",
                    )

        await self._reg.create_task(_loop(), name="svc:dashboard_health")

    async def stop(self) -> None:
        try:
            if self._stop_evt is not None:
                self._stop_evt.set()
        except Exception:
            _warn_dashboard_health(
                "⚠️ 已忽略异常并继续执行：stop.set_event 发送停止信号失败，已降级继续（不影响主流程）。"
                "建议：如频繁出现请检查 stop 事件对象状态，并结合日志堆栈定位。",
                key="dashboard_health:stop_signal_failed",
                site="dashboard_health.stop.set_event",
                reason="stop_signal_failed",
            )
            pass
        return

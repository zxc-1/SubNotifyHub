from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Awaitable, Callable, List, Tuple

from core.cache.persist_cache import kv_cache_get_json_async, kv_cache_set_json_async, kv_cache_set_json_if_absent_async
from core.logging import get_biz_logger
from core.suppress import suppress
from core.task_registry import TaskRegistry
from crawler.scheduler.cron import next_run_after, validate_cron_expr
from settings.parsers import parse_env_int_list
from settings.runtime import get_settings

from .hdhive_checkin_executor import HDHiveCheckinExecutionResult, HDHiveCheckinExecutor
from .hdhive_checkin_lock import HDHiveCheckinLock, HDHiveCheckinLockDecision
from .hdhive_checkin_planner import HDHiveCheckinPlan, HDHiveCheckinPlanner

biz = get_biz_logger(__name__)


def _settings_bool(value: object, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    raw = str(value).strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off", ""}:
        return False
    return bool(value)


@dataclass(slots=True)
class HDHiveCheckinWorkflowResult:
    owner_chain: list[str]
    mode: str
    should_continue_loop: bool
    executed: bool
    results: list[dict[str, Any]]


async def _run_hdhive_checkin_in_thread(mode: str) -> list[dict[str, Any]]:
    from services.hdhive.checkin_runner import _success_result_message, checkin_all_accounts, run_checkin_exclusive

    def _log_wait() -> None:
        biz.info("⏳ HDHive 定时签到：手动签到还没结束，等这一轮结束后再签（已签的账号会返回「已签到」）。")

    with biz.entry(domain="HDHive", action="自动签到(定时)", mode=mode):
        # 和手动签到共用一把锁；在线程里等，不跳过今天这一轮
        results = await asyncio.to_thread(run_checkin_exclusive, checkin_all_accounts, wait=True, on_wait=_log_wait)
        result_msg = _success_result_message(results)
        if result_msg:
            biz.set_result("ok", result_msg)
        return results


async def run_hdhive_checkin_workflow(
    *,
    planner: Any,
    lock_owner: Any,
    executor: Any,
) -> HDHiveCheckinWorkflowResult:
    plan: HDHiveCheckinPlan = await planner.plan()
    mode = str(plan.mode or "random")
    owner_chain = [str(getattr(plan, "owner", "planner") or "planner")]

    if not plan.should_continue_loop:
        return HDHiveCheckinWorkflowResult(
            owner_chain=owner_chain,
            mode=mode,
            should_continue_loop=False,
            executed=False,
            results=[],
        )

    if not plan.should_execute:
        return HDHiveCheckinWorkflowResult(
            owner_chain=owner_chain,
            mode=mode,
            should_continue_loop=True,
            executed=False,
            results=[],
        )

    lock_decision: HDHiveCheckinLockDecision = await lock_owner.acquire(plan=plan)
    owner_chain.append(str(getattr(lock_decision, "owner", "lock") or "lock"))
    if not lock_decision.should_execute:
        return HDHiveCheckinWorkflowResult(
            owner_chain=owner_chain,
            mode=mode,
            should_continue_loop=True,
            executed=False,
            results=[],
        )

    execution: HDHiveCheckinExecutionResult = await executor.execute(plan=plan)
    owner_chain.append(str(getattr(execution, "owner", "executor") or "executor"))
    return HDHiveCheckinWorkflowResult(
        owner_chain=owner_chain,
        mode=mode,
        should_continue_loop=True,
        executed=True,
        results=list(execution.results),
    )


def _mask_username(u: str) -> str:
    """Mask username for notifications (privacy-friendly)."""

    u0 = str(u or "").strip()
    if not u0:
        return "未知"
    if len(u0) <= 3:
        return u0[0] + "***"
    return u0[:3] + "***"


def _display_name(r: dict[str, Any]) -> str:
    """Prefer remark/nickname; fall back to masked username."""

    remark = str(r.get("remark") or "").strip()
    if remark:
        return remark
    return _mask_username(str(r.get("username") or "").strip())


def _build_checkin_notify_text(
    results: list[dict[str, Any]],
    *,
    suppressed_fail_n: int = 0,
    alert_failures: list[dict[str, Any]] | None = None,
    recovered: list[str] | None = None,
) -> str:
    """Build a readable Telegram notification for check-in results.

    Robustness UX:
      - Small transient failures are usually auto-healed; avoid spamming the
        group. We surface failures only after threshold is reached.
      - Still keep transparency: show "暂时异常（自动恢复中）" count.
    """

    alert_failures = alert_failures or []
    recovered = recovered or []

    ok_n = sum(1 for r in results if r.get("ok") is True and r.get("kind") == "success")
    already_n = sum(1 for r in results if r.get("ok") is True and r.get("kind") == "already")
    fail_n = sum(1 for r in results if r.get("ok") is not True)

    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    transient = int(suppressed_fail_n)
    hard_fail = max(0, int(fail_n) - transient)

    # Summary line: avoid loud ❌ for transient auto-heal.
    done_n = ok_n + already_n

    summary = f"✅ 完成 {done_n}（新增 {ok_n} / 已签 {already_n}）"
    if transient > 0:
        summary += f"  ⚠️ 异常 {transient}(自动恢复中)"
    if hard_fail > 0:
        summary += f"  ❌ 失败 {hard_fail}"

    lines: List[str] = [f"🧾 HDHive 每日签到（{ts}）", summary, "────────"]

    for r in results:
        name = _display_name(r)
        kind = str(r.get("kind") or "")
        if r.get("ok") is True:
            if kind == "already":
                lines.append(f"✅ {name} 已是签到状态（无需重复）")
            else:
                msg = str(r.get("message") or "成功")
                pts = r.get("points")
                tail = f" +{pts}分" if isinstance(pts, int) and pts > 0 else ""
                lines.append(f"✅ {name} {msg}{tail}")
            continue

        # For failures, only list those that are already escalated.
        if alert_failures and any(str(x.get("username") or "") == str(r.get("username") or "") for x in alert_failures):
            msg = str(r.get("message") or "failed")
            desc = str(r.get("description") or "").strip()
            tail = f" - {desc}" if desc else ""
            lines.append(f"❌ {name} {msg}{tail}")

    if recovered:
        lines.append("────────")
        for nm in recovered:
            lines.append(f"🔁 {nm} 已恢复")

    return "\n".join(lines)


async def _apply_notify_policy(results: list[dict[str, Any]]) -> tuple[int, list[dict[str, Any]], list[str]]:
    """Return (suppressed_fail_n, alert_failures, recovered_names).

    Policy:
      - Only alert failures after N consecutive failures per account.
      - Reset counter on success; optionally send a one-time recovery line.
    """

    s = get_settings()
    threshold = int(getattr(s, "HDHIVE_CHECKIN_FAIL_NOTIFY_THRESHOLD", 3) or 3)
    threshold = max(1, min(threshold, 10))
    notify_recovery = _settings_bool(getattr(s, "HDHIVE_CHECKIN_NOTIFY_RECOVERY", True), default=True)

    today = datetime.now().date().isoformat()

    suppressed = 0
    alert: list[dict[str, Any]] = []
    recovered: list[str] = []

    for r in results:
        u = str(r.get("username") or "").strip()
        if not u:
            continue
        key_cnt = f"hdhive:checkin:failcnt:{u}"
        key_notified = f"hdhive:checkin:failnotified:{u}:{today}"

        cur = await kv_cache_get_json_async(key_cnt)
        cnt = int(cur) if isinstance(cur, int) else int(cur.get("cnt", 0)) if isinstance(cur, dict) else 0

        if r.get("ok") is True:
            if cnt >= threshold and notify_recovery:
                recovered.append(_display_name(r))
            cnt = 0
            await kv_cache_set_json_async(key_cnt, cnt, ttl_sec=90 * 86400)
            continue

        # failure
        cnt += 1
        await kv_cache_set_json_async(key_cnt, cnt, ttl_sec=90 * 86400)

        if cnt < threshold:
            suppressed += 1
            continue

        # Escalate only once per day per account to avoid spamming.
        already = await kv_cache_get_json_async(key_notified)
        if already:
            continue
        await kv_cache_set_json_async(key_notified, True, ttl_sec=36 * 3600)
        alert.append(r)

    return suppressed, alert, recovered


_SCHEDULE_CACHE_KEY = "hdhive:checkin:schedule"


def _parse_hhmm(v: str) -> Tuple[int, int]:
    raw = str(v or "").strip()
    m = __import__("re").match(r"^(\d{1,2}):(\d{2})$", raw)
    if not m:
        raise ValueError(f"invalid HH:MM: {raw!r}")
    hh = max(0, min(23, int(m.group(1))))
    mm = max(0, min(59, int(m.group(2))))
    return hh, mm


def _safe_parse_iso_dt(v: Any) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v))
    except Exception:
        return None


def _date_str(d: date) -> str:
    return d.isoformat()


def _pick_random_minute_between(start_dt: datetime, end_dt: datetime) -> datetime:
    """Pick a random datetime with minute resolution in [start_dt, end_dt)."""
    if end_dt <= start_dt:
        raise ValueError("window empty")

    # minute resolution (avoid very granular scheduling; also simplifies display)
    start_dt = start_dt.replace(second=0, microsecond=0)
    end_dt = end_dt.replace(second=0, microsecond=0)

    span_min = int((end_dt - start_dt).total_seconds() // 60)
    if span_min <= 0:
        raise ValueError("window too small")

    off = random.SystemRandom().randrange(0, span_min)
    return start_dt + timedelta(minutes=off)


async def _plan_next_random_run(  # noqa: C901  # modularity: ignore
    *,
    now: datetime,
    window_start: str,
    window_end: str,
    force_replan: bool = False,
) -> datetime:
    """Return next run time for random schedule, persisted in kv_cache.

    Cache schema (best-effort):
    {
      mode: "random",
      window_start: "08:00",
      window_end: "22:00",
      planned_for_date: "YYYY-MM-DD",
      next_run_at: "ISO datetime",
      last_run_date: "YYYY-MM-DD" | ""
    }
    """

    sch = await kv_cache_get_json_async(_SCHEDULE_CACHE_KEY)
    if not isinstance(sch, dict):
        sch = {}

    # If window changed, replan.
    if (
        force_replan
        or sch.get("mode") != "random"
        or str(sch.get("window_start") or "") != str(window_start or "")
        or str(sch.get("window_end") or "") != str(window_end or "")
    ):
        sch = {}

    last_run_date = str(sch.get("last_run_date") or "").strip()
    planned_for_date = str(sch.get("planned_for_date") or "").strip()
    cached_next = _safe_parse_iso_dt(sch.get("next_run_at"))

    today = now.date()

    # If we already have a valid future plan for today/tomorrow, reuse it.
    if planned_for_date and cached_next and cached_next > now:
        try:
            # sanity: planned_for_date should match cached_next date
            if cached_next.date().isoformat() == planned_for_date:
                return cached_next
        except (AttributeError, TypeError, ValueError) as exc:
            suppress(site="hdhive_checkin:cached_next_date_validation", exc=exc, logger=biz, fallback=None)

    try:
        sh, sm = _parse_hhmm(window_start)
        eh, em = _parse_hhmm(window_end)
    except Exception:
        biz.warn_once(
            "⚠️ HDHive 自动签到随机时间窗口解析失败：将无法安排下一次执行。请在配置里填写 HH:MM（例如 08:00）。",
            key="hdhive:checkin_random_window_parse_failed",
            开始=str(window_start),
            结束=str(window_end),
            exc_info=True,
        )
        raise

    # Basic validation
    if (sh, sm) >= (eh, em):
        biz.warn_once(
            "⚠️ HDHive 自动签到随机时间窗口无效：开始时间必须早于结束时间。请调整配置后重启服务。",
            key="hdhive:checkin_random_window_invalid",
            开始=f"{sh:02d}:{sm:02d}",
            结束=f"{eh:02d}:{em:02d}",
        )
        raise ValueError("random window invalid")

    # Decide which date to plan for.
    # If already ran today, plan for tomorrow; else plan for today (if window not passed).
    target = today
    if last_run_date == _date_str(today):
        target = today + timedelta(days=1)

    def _window_bounds(d: date) -> tuple[datetime, datetime]:
        start_dt = datetime(d.year, d.month, d.day, sh, sm)
        end_dt = datetime(d.year, d.month, d.day, eh, em)
        return start_dt, end_dt

    # Plan for target date. If planning for today but now already inside window,
    # ensure the scheduled time is still in the future; otherwise fall back to tomorrow.
    start_dt, end_dt = _window_bounds(target)
    if target == today:
        if now >= end_dt:
            target = today + timedelta(days=1)
            start_dt, end_dt = _window_bounds(target)
        else:
            # If already past the start, pick between now+60s and end.
            low = max(start_dt, now + timedelta(seconds=60))
            if low >= end_dt:
                target = today + timedelta(days=1)
                start_dt, end_dt = _window_bounds(target)
            else:
                start_dt = low

    nxt = _pick_random_minute_between(start_dt, end_dt)

    new_sch = {
        "mode": "random",
        "window_start": str(window_start),
        "window_end": str(window_end),
        "planned_for_date": _date_str(target),
        "next_run_at": nxt.isoformat(),
        "last_run_date": last_run_date,
        "updated_at": now.isoformat(),
    }

    await kv_cache_set_json_async(_SCHEDULE_CACHE_KEY, new_sch)
    return nxt


async def _mark_random_ran_today(*, now: datetime, window_start: str, window_end: str) -> None:
    """Update schedule cache after a run, and immediately plan the next run (tomorrow)."""
    today_s = _date_str(now.date())
    try:
        sch = await kv_cache_get_json_async(_SCHEDULE_CACHE_KEY)
        if not isinstance(sch, dict):
            sch = {}
        sch["mode"] = "random"
        sch["window_start"] = str(window_start)
        sch["window_end"] = str(window_end)
        sch["last_run_date"] = today_s
        sch["updated_at"] = now.isoformat()
        # Clear previous plan so _plan_next_random_run replans.
        sch.pop("next_run_at", None)
        sch.pop("planned_for_date", None)
        await kv_cache_set_json_async(_SCHEDULE_CACHE_KEY, sch)

        # Plan next run right away for better UI visibility.
        await _plan_next_random_run(now=now, window_start=window_start, window_end=window_end, force_replan=True)
    except Exception:
        biz.warn(
            "⚠️ HDHive 自动签到：更新随机调度缓存失败（不影响本次签到结果）。建议：检查 KV 存储/磁盘空间/权限。",
            exc_info=True,
        )


async def _sleep_until(stop_evt: asyncio.Event, when: datetime) -> bool:
    """Sleep until `when` or until stop_evt is set.

    Returns True if stop was requested.
    """

    now = datetime.now()
    delay = max(0.0, (when - now).total_seconds())
    if delay <= 0:
        return stop_evt.is_set()
    try:
        await asyncio.wait_for(stop_evt.wait(), timeout=delay)
        return True
    except asyncio.TimeoutError:
        return stop_evt.is_set()


async def run_hdhive_checkin_loop(
    *,
    stop_evt: asyncio.Event,
    notify: Callable[[str], Awaitable[Any]] | None = None,
) -> None:
    """Run scheduled HDHive check-ins.

    Modes:
    - random (default): once per day at a random time within a configured window
    - cron: fixed schedule via HDHIVE_CHECKIN_CRON
    """

    async def _noop_notify(_text: str) -> None:
        await asyncio.sleep(0)

    notify_cb = notify or _noop_notify

    async def _set_schedule_cache(payload: dict[str, Any]) -> None:
        await kv_cache_set_json_async(_SCHEDULE_CACHE_KEY, payload)

    async def _mark_random_run(run_ts: datetime) -> None:
        settings = get_settings()
        window_start = str(getattr(settings, "HDHIVE_CHECKIN_RANDOM_WINDOW_START", "08:00") or "08:00").strip() or "08:00"
        window_end = str(getattr(settings, "HDHIVE_CHECKIN_RANDOM_WINDOW_END", "22:00") or "22:00").strip() or "22:00"
        await _mark_random_ran_today(now=run_ts, window_start=window_start, window_end=window_end)

    async def _try_write_lock(lock_key: str, payload: dict[str, Any]) -> bool:
        return await kv_cache_set_json_if_absent_async(lock_key, payload, ttl_sec=36 * 3600)

    async def _run_checkin(mode: str) -> list[dict[str, Any]]:
        return await _run_hdhive_checkin_in_thread(mode)

    planner = HDHiveCheckinPlanner(
        stop_evt=stop_evt,
        get_settings=get_settings,
        validate_cron_expr=validate_cron_expr,
        next_run_after=next_run_after,
        plan_next_random_run=_plan_next_random_run,
        sleep_until=_sleep_until,
        set_schedule_cache=_set_schedule_cache,
        logger=biz,
    )
    lock_owner = HDHiveCheckinLock(
        try_write_lock=_try_write_lock,
        cache_get=kv_cache_get_json_async,
        on_random_skip=_mark_random_run,
        logger=biz,
    )
    executor = HDHiveCheckinExecutor(
        run_checkin=_run_checkin,
        mark_random_ran=_mark_random_run,
        apply_notify_policy=_apply_notify_policy,
        build_notify_text=_build_checkin_notify_text,
        notify=notify_cb,
        get_settings=get_settings,
        logger=biz,
    )

    while not stop_evt.is_set():
        workflow = await run_hdhive_checkin_workflow(
            planner=planner,
            lock_owner=lock_owner,
            executor=executor,
        )
        if not workflow.should_continue_loop:
            break


class HDHiveCheckinService:
    name = "hdhive_checkin"

    def __init__(self, *, registry: TaskRegistry, tg: Any | None = None) -> None:
        self._reg = registry
        self._tg = tg
        self._stop_evt: asyncio.Event | None = None
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        s = get_settings()
        if not _settings_bool(getattr(s, "HDHIVE_CHECKIN_ENABLED", False)):
            return

        stop_evt = asyncio.Event()
        self._stop_evt = stop_evt

        async def _notify(text: str) -> None:
            tg = self._tg
            if tg is None:
                return

            try:
                s2 = get_settings()
            except Exception:
                s2 = None

            ids: list[int] = []
            raw_chat = ""
            if s2 is not None:
                raw_chat = str(getattr(s2, "TG_CHAT_ID", "") or "").strip()
                if raw_chat:
                    try:
                        ids = parse_env_int_list(raw_chat, field="TG_CHAT_ID")
                    except Exception:
                        ids = []

            # Check-in notifications should go to groups/channels.
            # Do NOT silently fall back to TG_BOT_ALLOWED_USER_IDS (private chats).
            if not ids:
                biz.warn_once(
                    "⚠️ HDHive 自动签到通知已跳过：未配置有效的 TG_CHAT_ID（群/频道 chat_id 列表）。建议：在 .env 或后台配置 TG_CHAT_ID=-100xxxx（支持多个）。",
                    key="hdhive:checkin:notify:no_tg_chat_id",
                    raw=(raw_chat[:120] if raw_chat else None),
                )
                return

            payload_base = {"text": str(text or ""), "disable_web_page_preview": True}
            for uid in ids:
                try:
                    payload = dict(payload_base)
                    payload["chat_id"] = int(uid)
                    await tg.call_json("sendMessage", params=payload)
                except Exception:
                    biz.warn_once(
                        "⚠️ HDHive 自动签到：notify 失败 uid=%s，已忽略（不影响主流程）。建议：检查 chat_id 是否有效/机器人是否被禁言。", uid, exc_info=True
                    )

        self._task = await self._reg.create_task(
            run_hdhive_checkin_loop(stop_evt=stop_evt, notify=_notify),
            name=self.name,
        )

    async def stop(self) -> None:
        try:
            if self._stop_evt is not None:
                self._stop_evt.set()
        except Exception:
            biz.warn_once("⚠️ HDHive 自动签到：stop_evt 设置失败，已忽略（不影响服务继续运行）。建议：检查事件循环状态/是否已关闭。", exc_info=True)

        t = self._task
        if not t:
            return
        try:
            await asyncio.wait_for(t, timeout=20.0)
        except asyncio.TimeoutError:
            try:
                t.cancel()
            except Exception:
                biz.warn_once("⚠️ HDHive 自动签到：任务取消失败，已忽略（不影响服务继续运行）。建议：检查任务是否已结束/是否可取消。", exc_info=True)
        except (asyncio.CancelledError, RuntimeError):
            biz.warn_once("⚠️ HDHive 自动签到：任务等待失败，已忽略（不影响服务继续运行）。建议：检查 asyncio 任务状态/堆栈。", exc_info=True)

from __future__ import annotations

import asyncio
import random
from datetime import date, datetime, timedelta
from typing import Any, Awaitable, Callable, List, Tuple

from core.cache.persist_cache import kv_cache_get_json_async, kv_cache_set_json_async, kv_cache_set_json_if_absent_async
from core.logging import get_biz_logger
from core.suppress import suppress
from core.task_registry import TaskRegistry
from crawler.scheduler.cron import next_run_after, validate_cron_expr
from settings.parsers import parse_env_int_list
from settings.runtime import get_settings

biz = get_biz_logger(__name__)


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
    notify_recovery = bool(getattr(s, "HDHIVE_CHECKIN_NOTIFY_RECOVERY", True))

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


async def run_hdhive_checkin_loop(  # noqa: C901  # modularity: ignore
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

    while not stop_evt.is_set():
        s = get_settings()
        mode = str(getattr(s, "HDHIVE_CHECKIN_SCHEDULE_MODE", "random") or "random").strip().lower()

        now = datetime.now()

        if mode == "cron":
            cron_expr = str(getattr(s, "HDHIVE_CHECKIN_CRON", "") or "").strip() or "5 9 * * *"
            ok, err = validate_cron_expr(cron_expr)
            if not ok:
                biz.warn(
                    "⚠️ HDHive 自动签到 cron 无效：将禁用本轮服务。请修复 cron 或改用随机模式。",
                    cron=cron_expr,
                    error=err,
                )
                return
            try:
                nxt = next_run_after(cron_expr, after=now)
            except Exception as e:
                biz.warn(
                    "⚠️ HDHive 自动签到 cron 解析失败：将在 10 分钟后重试。建议：检查 cron 表达式格式（5 段）或改用随机模式。",
                    cron=cron_expr,
                    exc=e,
                )
                try:
                    await asyncio.wait_for(stop_evt.wait(), timeout=600)
                except asyncio.TimeoutError:
                    pass
                continue

            biz.info("ℹ️ HDHive 自动签到：已计算下一次执行时间（cron）。", next_run=nxt.isoformat(), cron=cron_expr)
            stopped = await _sleep_until(stop_evt, nxt)
            if stopped:
                break

            schedule_kv = {"mode": "cron", "cron": cron_expr, "next_run_at": nxt.isoformat(), "updated_at": now.isoformat()}
            try:
                await kv_cache_set_json_async(_SCHEDULE_CACHE_KEY, schedule_kv)
            except Exception:
                biz.warn_once(
                    "⚠️ HDHive 自动签到：写入调度缓存失败（不影响本轮执行）。影响：管理页可能看不到下一次执行时间。",
                    key="hdhive:checkin_schedule_cache_write_failed",
                    mode="cron",
                    cron=cron_expr,
                    next_run=nxt.isoformat(),
                    exc_info=True,
                )

        else:
            # default: random
            window_start = str(getattr(s, "HDHIVE_CHECKIN_RANDOM_WINDOW_START", "08:00") or "08:00").strip() or "08:00"
            window_end = str(getattr(s, "HDHIVE_CHECKIN_RANDOM_WINDOW_END", "22:00") or "22:00").strip() or "22:00"

            try:
                nxt = await _plan_next_random_run(now=now, window_start=window_start, window_end=window_end)
            except Exception:
                # Invalid schedule/window: backoff and retry (do not spam)
                biz.warn(
                    "⚠️ HDHive 自动签到：无法安排下一次随机执行时间，将在 10 分钟后重试。"
                    "建议：检查 HDHIVE_CHECKIN_RANDOM_WINDOW_START/END 是否为 HH:MM 且开始早于结束。",
                    开始=window_start,
                    结束=window_end,
                )
                try:
                    await asyncio.wait_for(stop_evt.wait(), timeout=600)
                except asyncio.TimeoutError:
                    pass
                continue

            biz.info(
                "ℹ️ HDHive 自动签到：已在时间窗口内随机安排下一次执行时间。",
                next_run=nxt.isoformat(),
                时间窗口=f"{window_start}-{window_end}",
            )

            stopped = await _sleep_until(stop_evt, nxt)
            if stopped:
                break

        # ---- 每日执行锁：确保同一天只运行一次（多实例/多进程/重启防重）----
        run_ts = datetime.now()
        lock_key = f"hdhive:checkin:runlock:{run_ts.date().isoformat()}"
        got_lock = False
        try:
            got_lock = await kv_cache_set_json_if_absent_async(
                lock_key,
                {"started_at": run_ts.isoformat(timespec="seconds"), "mode": mode},
                ttl_sec=36 * 3600,
            )
        except Exception:
            # 不要静默吞没：记录完整堆栈，随后继续执行以避免漏签
            biz.warn(
                "⚠️ HDHive 自动签到：写入“每日执行锁”时发生异常，"
                "无法确认是否会重复运行。为避免漏签，本次仍将继续执行。"
                "建议：检查 TG_BOT_DB_PATH/磁盘空间/SQLite 权限。",
                执行锁=lock_key,
                exc_info=True,
            )
            got_lock = True

        if not got_lock:
            # 再读一次锁值：区分“已由其他实例执行” vs “写入失败/不可读”
            existing = await kv_cache_get_json_async(lock_key)
            if existing:
                biz.info(
                    "ℹ️ HDHive 自动签到：检测到今日已由其他实例执行，本次跳过（避免重复签到）。",
                    执行锁=lock_key,
                    已执行=existing,
                )
                if mode != "cron":
                    # 让当前实例也标记“今日已跑过”，避免同一天重新规划
                    s_skip = get_settings()
                    ws_skip = str(getattr(s_skip, "HDHIVE_CHECKIN_RANDOM_WINDOW_START", "08:00") or "08:00").strip() or "08:00"
                    we_skip = str(getattr(s_skip, "HDHIVE_CHECKIN_RANDOM_WINDOW_END", "22:00") or "22:00").strip() or "22:00"
                    await _mark_random_ran_today(now=run_ts, window_start=ws_skip, window_end=we_skip)
                continue

            biz.warn(
                "⚠️ HDHive 自动签到：未能写入“每日执行锁”，"
                "也无法读取现有锁（可能是数据库异常）。为避免漏签，"
                "本次仍将继续执行，但可能会出现重复运行。"
                "建议：检查 TG_BOT_DB_PATH/磁盘空间/权限。",
                执行锁=lock_key,
            )

        # Run once
        from services.hdhive.checkin_runner import checkin_all_accounts

        with biz.entry(domain="HDHive", action="自动签到(定时)", mode=mode):
            results = await asyncio.to_thread(checkin_all_accounts)

        # 随机模式：无论是否发送通知，都要标记“今日已执行”并立即规划明天（避免同一天重复运行）
        if mode != "cron":
            s2 = get_settings()
            ws2 = str(getattr(s2, "HDHIVE_CHECKIN_RANDOM_WINDOW_START", "08:00") or "08:00").strip() or "08:00"
            we2 = str(getattr(s2, "HDHIVE_CHECKIN_RANDOM_WINDOW_END", "22:00") or "22:00").strip() or "22:00"
            await _mark_random_ran_today(now=datetime.now(), window_start=ws2, window_end=we2)

        if not results:
            continue

        # Notify policy: suppress transient failures and only escalate after threshold.
        suppressed_fail_n, alert_failures, recovered = await _apply_notify_policy(results)

        s3 = get_settings()
        notify_always = bool(getattr(s3, "HDHIVE_CHECKIN_NOTIFY_ALWAYS", True))
        if (not notify_always) and (not alert_failures) and (not recovered):
            # No need to spam group with a routine message.
            continue

        text = _build_checkin_notify_text(
            results,
            suppressed_fail_n=suppressed_fail_n,
            alert_failures=alert_failures,
            recovered=recovered,
        )
        try:
            await notify_cb(text)
        except Exception:
            biz.warn("⚠️ HDHive 自动签到：推送通知失败，已忽略（不影响签到结果）。建议：检查 TG_BOT_TOKEN/chat_id/网络连通性。", exc_info=True)


class HDHiveCheckinService:
    name = "hdhive_checkin"

    def __init__(self, *, registry: TaskRegistry, tg: Any | None = None) -> None:
        self._reg = registry
        self._tg = tg
        self._stop_evt: asyncio.Event | None = None
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        s = get_settings()
        if not bool(getattr(s, "HDHIVE_CHECKIN_ENABLED", False)):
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

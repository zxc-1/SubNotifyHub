"""Admin routes: HDHive utilities (manual check-in).

This router adds lightweight admin actions that are not part of the unified
config save flow.

- POST /admin/api/hdhive/checkin/run
    * {"scope":"all"}   -> 后台跑全部账号，立即返回 202 和任务状态
    * {"username":"..."} -> 同步跑单个账号，返回结果
    * 另一轮签到（手动或定时）正在进行时返回 409
- GET /admin/api/hdhive/checkin/job
    * 最近一次「全部签到」任务的进度；没有时 job 为 null
    * 进度存在 KV 里：服务重启前没跑完的那一轮报 status=interrupted

Design notes:
- Only multi-account (HDHIVE_ACCOUNTS) is supported.
- 手动签到和定时签到共用 services/hdhive/checkin_runner.py 的锁。
  「全部签到」碰上定时签到刚拿到锁时排在它后面（status=waiting），不记成失败。
- No silent swallow: all abnormal cases return an error payload and also log.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from datetime import datetime
from functools import partial
from typing import Any, Dict

from services.hdhive import checkin_runner
from settings.parsers import parse_env_int_list

from . import routes_base as _routes_base

router = _routes_base.APIRouter()
Request = _routes_base.Request
JSONResponse = _routes_base.JSONResponse
Depends = _routes_base.Depends
get_admin_user = _routes_base.get_admin_user
logger = _routes_base.logger
get_trace_id = _routes_base.get_trace_id
get_settings = _routes_base.get_settings

_BUSY_DETAIL = "签到正在进行，请等这一轮结束后再试"
_SCHEDULED_BUSY_DETAIL = "定时签到正在进行，请等这一轮结束后再试"
# 最近一轮「全部签到」的进度，重启后靠它报「被中断」；一周后自然过期
_JOB_KEY = "hdhive:checkin:manual_job"
_JOB_TTL_SEC = 7 * 86400
_UNFINISHED = ("running", "waiting")


class _CheckinJob:
    """「全部签到」后台任务的进度。签到线程写、接口读，所以加锁。

    每次状态变化都在签到线程里写进 KV：服务重启后据此报出上一轮停在哪。
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.id = uuid.uuid4().hex
        self.status = "running"
        self.started_at = datetime.now().isoformat(timespec="seconds")
        self.finished_at = ""
        self.total = 0
        self.results: list[dict[str, Any]] = []
        self.detail = ""

    def save(self) -> None:
        _save_job_record(self.snapshot())

    def mark_waiting(self) -> None:
        self._set_status("waiting")

    def mark_running(self) -> None:
        self._set_status("running")

    def _set_status(self, status: str) -> None:
        with self._lock:
            if self.finished_at or self.status == status:
                return
            self.status = status
        self.save()

    def progress(self, results: list[dict[str, Any]], total: int) -> None:
        with self._lock:
            if self.finished_at:
                # 服务停止时已经按中断收尾了；线程还在跑的那几个账号以各自的「上次签到」为准
                return
            self.results = list(results)
            self.total = int(total)
        self.save()

    def finish(self, results: list[dict[str, Any]] | None, *, detail: str, persist: bool = True) -> None:
        with self._lock:
            if self.finished_at:
                return
            if results is not None:
                self.results = list(results)
                self.total = max(self.total, len(results))
            self.status = "failed" if detail else "done"
            self.detail = detail
            self.finished_at = datetime.now().isoformat(timespec="seconds")
        if persist:
            self.save()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "id": self.id,
                "status": self.status,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "total": self.total,
                "done": len(self.results),
                "results": [dict(r) for r in self.results],
                "detail": self.detail,
            }


def _save_job_record(snapshot: dict[str, Any]) -> None:
    # 在签到线程里调：同步 KV，不占事件循环。写不进去只是重启后看不到进度，签到照常
    try:
        from core.storage.blob_store import get_kv_store

        get_kv_store().set_json(_JOB_KEY, snapshot, ttl_sec=_JOB_TTL_SEC)
    except Exception as exc:
        logger.warn_once(
            "⚠️ 保存签到任务进度失败：不影响签到，但服务重启后看不到这一轮停在哪。建议：检查 KV 存储（TG_BOT_DB_PATH）是否可写。",
            key="hdhive:manual_job:save_failed",
            错误=type(exc).__name__,
        )


def _load_job_record() -> dict[str, Any] | None:
    try:
        from core.storage.blob_store import get_kv_store

        record = get_kv_store().get_json(_JOB_KEY)
    except Exception as exc:
        logger.warn_once(
            "⚠️ 读取签到任务进度失败：页面不显示上一轮的进度，各账号的「上次签到」不受影响。建议：检查 KV 存储（TG_BOT_DB_PATH）是否可读。",
            key="hdhive:manual_job:load_failed",
            错误=type(exc).__name__,
        )
        return None
    return record if isinstance(record, dict) and record.get("id") else None


def _current_checkin_job(request: Request) -> _CheckinJob | None:
    job = getattr(request.app.state, "hdhive_checkin_job", None)
    return job if isinstance(job, _CheckinJob) else None


def _get_tg_notify_chat_ids() -> list[int]:
    """Resolve Telegram notification targets.

    Prefer TG_CHAT_ID (can be a single id or a list).
    对“签到通知”我们不再回退到 TG_BOT_ALLOWED_USER_IDS（那是私聊/授权用途），
    以避免把通知发到机器人私聊里。
    """

    s = get_settings()

    raw_chat = str(getattr(s, "TG_CHAT_ID", "") or "").strip()
    if raw_chat:
        try:
            ids = parse_env_int_list(raw_chat, field="TG_CHAT_ID")
        except Exception:
            ids = []
        if ids:
            return ids
        logger.warn_once(
            "⚠️ Telegram 通知目标无效：TG_CHAT_ID 无法解析为整数列表，将跳过通知。建议：修正 TG_CHAT_ID（支持单个整数或逗号分隔列表，群/频道通常为 -100xxxx）。",
            key="tg:notify:bad_chat_id",
            raw=raw_chat[:120],
            trace_id=get_trace_id(),
        )

    return []


def _mask_username(u: str) -> str:
    u0 = str(u or "").strip()
    if not u0:
        return "未知"
    if len(u0) <= 3:
        return u0[0] + "***"
    return u0[:3] + "***"


def _build_manual_checkin_summary(results: list[dict[str, Any]]) -> str:
    ok_n = sum(1 for r in results if r.get("ok") is True and r.get("kind") == "success")
    already_n = sum(1 for r in results if r.get("ok") is True and r.get("kind") == "already")
    fail_n = sum(1 for r in results if r.get("ok") is not True)

    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        f"🧾 HDHive 手动签到（{ts}）",
        f"✅ 成功 {ok_n}  💤 已签 {already_n}  ❌ 失败 {fail_n}",
        "────────",
    ]
    for r in results:
        u = str(r.get("remark") or "").strip() or _mask_username(str(r.get("username") or "").strip())
        kind = str(r.get("kind") or "")
        if r.get("ok") is True:
            if kind == "already":
                lines.append(f"💤 {u} 已签到")
            else:
                msg = str(r.get("message") or "成功")
                pts = r.get("points")
                tail = f" +{pts}分" if isinstance(pts, int) and pts > 0 else ""
                lines.append(f"✅ {u} {msg}{tail}")
            continue
        msg = str(r.get("message") or "failed")
        desc = str(r.get("description") or "")
        tail = (" - " + desc) if desc else ""
        lines.append(f"❌ {u} {msg}{tail}")
    return "\n".join(lines)


async def _notify_manual_checkin(text: str) -> None:
    """Send Telegram notification for manual check-in (scheme A).

    Best-effort: failures are logged but do not break the admin API.
    没配机器人 Token 时本来就不发 TG 通知，也不提示 TG_CHAT_ID。
    """

    if not str(getattr(get_settings(), "TG_BOT_TOKEN", "") or "").strip():
        return
    ids = _get_tg_notify_chat_ids()
    if not ids:
        logger.warn_once(
            "⚠️ 手动签到通知已跳过：未配置有效的 TG_CHAT_ID（群/频道 chat_id 列表）。建议：在 .env 或后台配置 TG_CHAT_ID=-100xxxx 以启用通知；否则可忽略。",
            key="hdhive:manual_checkin:notify_no_chat_ids",
            trace_id=get_trace_id(),
        )
        return

    from tg_bot.infra.telegram_api import tg_send_message_ret

    for uid in ids:
        try:
            await tg_send_message_ret(int(uid), str(text or ""))
        except Exception:
            logger.warn("⚠️ 手动签到通知发送失败：已忽略（不影响签到结果）。", uid=str(uid), trace_id=get_trace_id(), exc_info=True)


async def _manual_checkin_payload(request: Request) -> tuple[str, str, JSONResponse | None]:
    raw_body = await request.body()
    if raw_body == b"":
        payload: Any = {}
    else:
        try:
            payload = await request.json()
        except Exception:
            return "", "", JSONResponse(status_code=400, content={"ok": False, "detail": "请求体必须是 JSON 对象"})
        if not isinstance(payload, dict):
            return "", "", JSONResponse(status_code=400, content={"ok": False, "detail": "请求体必须是 JSON 对象"})
    username = str(payload.get("username") or "").strip()
    scope = str(payload.get("scope") or "").strip()
    return username, scope, None


def _single_checkin_not_found(username: str, user: str) -> Dict[str, Any]:
    logger.warn(
        "⚠️ 立即签到失败：未找到指定账号（可能已被删除或未保存）。建议：刷新页面后重试，或先在“配置”中保存该账号。",
        用户=user or None,
        用户名=username,
        trace_id=get_trace_id(),
    )
    return {"ok": False, "detail": "未找到该账号，请刷新页面后重试"}


async def _cache_single_checkin_result(username: str, result: dict[str, Any], *, user: str) -> None:
    try:
        from core.storage.blob_store import get_kv_store_async
        from tg_bot.features.hdhive.checkin import _LAST_CHECKIN_TTL_SEC

        ts = datetime.now().isoformat(timespec="seconds")
        payload_last = {
            "kind": str(result.get("kind") or ""),
            "ok": bool(result.get("ok") is True),
            "message": str(result.get("message") or ""),
            "description": str(result.get("description") or ""),
            "points": result.get("points", None),
            "ts": ts,
        }
        store = get_kv_store_async()
        await store.set_json(f"hdhive:checkin:last:{username}", payload_last, ttl_sec=int(_LAST_CHECKIN_TTL_SEC))
        result["ts"] = ts
    except Exception:
        logger.warn(
            "⚠️ 写入签到结果缓存失败：已忽略该异常，不影响本次签到返回。建议：检查 KV 存储/权限；如需展示上次签到状态请修复后重试。",
            用户=user or None,
            目标账号=username,
            trace_id=get_trace_id(),
            exc_info=True,
        )


def _attach_single_account_fields(result: dict[str, Any], *, username: str, account: Any) -> None:
    result["username"] = username
    try:
        result["remark"] = str(getattr(account, "remark", "") or "")
    except Exception:
        result["remark"] = ""


def _log_single_checkin_result(result: dict[str, Any], *, username: str, user: str) -> None:
    try:
        kind = str(result.get("kind") or "")
        if result.get("ok") is True and kind == "success":
            logger.info(
                "✅ 立即签到完成（单账号）。",
                用户=user or None,
                目标账号=username,
                结果="成功",
                提示=str(result.get("message") or "") or None,
                积分=result.get("points") or None,
                trace_id=get_trace_id(),
            )
        elif result.get("ok") is True and kind == "already":
            logger.info(
                "✅ 立即签到完成（单账号）。",
                用户=user or None,
                目标账号=username,
                结果="已签到",
                提示=str(result.get("description") or result.get("message") or "") or None,
                trace_id=get_trace_id(),
            )
        else:
            logger.warn(
                "❌ 立即签到完成（单账号）：失败。建议：检查账号/密码是否正确，并查看 message/description 字段定位原因。",
                用户=user or None,
                目标账号=username,
                提示=str(result.get("description") or result.get("message") or "") or None,
                trace_id=get_trace_id(),
            )
    except Exception:
        logger.warn("⚠️ 记录立即签到总结日志失败：已忽略该异常，不影响接口返回。建议：检查日志字段序列化/输出通道。", trace_id=get_trace_id(), exc_info=True)


async def _notify_manual_checkin_results(results: list[dict[str, Any]]) -> None:
    try:
        await _notify_manual_checkin(_build_manual_checkin_summary(results))
    except Exception:
        logger.warn("⚠️ 手动签到通知失败：已忽略（不影响接口返回）。", trace_id=get_trace_id(), exc_info=True)


async def _run_single_hdhive_checkin(username: str, *, user: str) -> Dict[str, Any] | JSONResponse:
    from tg_bot.features.hdhive.checkin import _parse_accounts_from_settings, checkin_account

    accounts = await asyncio.to_thread(_parse_accounts_from_settings)
    account = next((a for a in accounts if a.username == username), None)
    if not account:
        return _single_checkin_not_found(username, user)

    logger.info("🔁 触发 HDHive 立即签到（单账号）。", 用户=user or None, 目标账号=username, trace_id=get_trace_id())
    run = partial(checkin_account, username=account.username, password=account.password)
    try:
        result = await asyncio.to_thread(checkin_runner.run_checkin_exclusive, run, wait=False, holder=checkin_runner.HOLDER_MANUAL)
    except checkin_runner.CheckinBusyError:
        logger.info("ℹ️ 立即签到已拒绝：另一轮签到刚开始。", 用户=user or None, 目标账号=username, trace_id=get_trace_id())
        return JSONResponse(status_code=409, content={"ok": False, "detail": _busy_detail()})
    except Exception as e:
        logger.fail(
            "❌ 立即签到异常：执行过程中发生未处理异常。建议：查看堆栈并检查网络/账号密码后重试。",
            用户=user or None,
            目标账号=username,
            trace_id=get_trace_id(),
            exc=e,
        )
        return {"ok": False, "detail": f"签到异常：{type(e).__name__}"}

    await _cache_single_checkin_result(username, result, user=user)
    _attach_single_account_fields(result, username=username, account=account)
    _log_single_checkin_result(result, username=username, user=user)
    await _notify_manual_checkin_results([result])
    return {"ok": True, "results": [result]}


def _run_all_in_thread(job: _CheckinJob, *, user: str, scope: str) -> list[dict[str, Any]] | None:
    """在签到线程里跑完一轮并收尾（含写 KV）：服务停止时事件循环可能已经不在了，线程还会跑完。"""
    job.save()
    try:
        from tg_bot.features.hdhive.checkin import checkin_all_accounts

        def _run() -> list[dict[str, Any]]:
            job.mark_running()
            return checkin_all_accounts(on_result=job.progress)

        # 定时签到恰好先拿到锁：排在它后面签，不记成失败（已签的账号会返回「已签到」）
        results = checkin_runner.run_checkin_exclusive(_run, wait=True, on_wait=job.mark_waiting, holder=checkin_runner.HOLDER_MANUAL)
    except Exception as e:
        logger.fail(
            "❌ 立即签到异常：全部账号执行过程中发生未处理异常。建议：查看堆栈并检查网络/账号密码后重试。",
            用户=user or None,
            mode=(scope or "all"),
            任务=job.id,
            trace_id=get_trace_id(),
            exc=e,
        )
        job.finish(None, detail=f"签到异常：{type(e).__name__}")
        return None
    # 先落任务状态再发 TG 通知：前端轮询不用等通知发完
    job.finish(results, detail="")
    return results


async def _run_all_checkin_job(job: _CheckinJob, *, user: str, scope: str) -> None:
    logger.info("🔁 触发 HDHive 立即签到（全部账号）。", 用户=user or None, mode=(scope or "all"), 任务=job.id, trace_id=get_trace_id())
    try:
        results = await asyncio.to_thread(_run_all_in_thread, job, user=user, scope=scope)
    finally:
        # 线程没收尾就走到这里，只能是服务正在停止（协程被取消）。不写 KV：重启后按「被中断」报
        job.finish(None, detail="签到被中断（服务正在停止）", persist=False)
    if results is None:
        return
    _log_all_checkin_summary(results, user=user)
    await _notify_manual_checkin_results(results)


def _log_all_checkin_summary(results: list[dict[str, Any]], *, user: str) -> None:
    try:
        logger.info(
            "✅ 立即签到完成（全部账号）。",
            用户=user or None,
            成功=sum(1 for r in results if r.get("ok") is True and r.get("kind") == "success"),
            已签到=sum(1 for r in results if r.get("ok") is True and r.get("kind") == "already"),
            失败=sum(1 for r in results if r.get("ok") is not True),
            trace_id=get_trace_id(),
        )
    except Exception:
        logger.warn("⚠️ 记录立即签到汇总日志失败：已忽略该异常，不影响签到结果。建议：检查日志字段序列化/输出通道。", trace_id=get_trace_id(), exc_info=True)


def _checkin_busy(request: Request) -> bool:
    job = _current_checkin_job(request)
    return (job is not None and job.status in _UNFINISHED) or checkin_runner.checkin_lock_held()


def _busy_detail() -> str:
    if checkin_runner.checkin_lock_holder() == checkin_runner.HOLDER_SCHEDULED:
        return _SCHEDULED_BUSY_DETAIL
    return _BUSY_DETAIL


def _as_interrupted(record: dict[str, Any]) -> dict[str, Any]:
    """上一个进程留下的、没跑完的那一轮：服务重启时被打断了。"""
    if record.get("status") not in _UNFINISHED:
        return record
    done, total = _count(record.get("done")), _count(record.get("total"))
    progress = f"已处理 {done}/{total} 个账号" if total else "还没开始签"
    return {
        **record,
        "status": "interrupted",
        "detail": f"签到被中断（服务重启），{progress}；没签到的账号再点一次「全部立即签到」",
    }


def _count(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _start_all_checkin_job(request: Request, *, user: str, scope: str) -> JSONResponse:
    job = _CheckinJob()
    request.app.state.hdhive_checkin_job = job
    # 持有 task 的强引用，免得后台任务没跑完就被回收
    request.app.state.hdhive_checkin_task = asyncio.create_task(_run_all_checkin_job(job, user=user, scope=scope), name="hdhive-manual-checkin")
    return JSONResponse(status_code=202, content={"ok": True, "job": job.snapshot()})


@router.post("/admin/api/hdhive/checkin/run", response_class=JSONResponse)
async def admin_hdhive_checkin_run(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """Run HDHive check-in now."""

    username, scope, error_response = await _manual_checkin_payload(request)
    if error_response is not None:
        return error_response
    if _checkin_busy(request):
        logger.info("ℹ️ 立即签到已拒绝：另一轮签到还没结束。", 用户=user or None, 目标账号=username or None, trace_id=get_trace_id())
        return JSONResponse(status_code=409, content={"ok": False, "detail": _busy_detail()})
    if username:
        return await _run_single_hdhive_checkin(username, user=user)
    return _start_all_checkin_job(request, user=user, scope=scope)


@router.get("/admin/api/hdhive/checkin/job", response_class=JSONResponse)
async def admin_hdhive_checkin_job(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """最近一次「全部签到」后台任务的进度。这个进程里没跑过时读 KV 里上一轮的，重启前没跑完的报「被中断」。"""

    job = _current_checkin_job(request)
    if job is not None:
        return {"ok": True, "job": job.snapshot()}
    record = await asyncio.to_thread(_load_job_record)
    return {"ok": True, "job": _as_interrupted(record) if record is not None else None}


__all__ = ["router"]

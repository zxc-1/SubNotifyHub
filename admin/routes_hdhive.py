"""Admin routes: HDHive utilities (manual check-in).

This router adds lightweight admin actions that are not part of the unified
config save flow.

- POST /admin/api/hdhive/checkin/run
    * {"scope":"all"}   -> run check-in for all accounts
    * {"username":"..."} -> run check-in for a single account

Design notes:
- Only multi-account (HDHIVE_ACCOUNTS) is supported.
- No silent swallow: all abnormal cases return an error payload and also log.
"""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime
from typing import Any, Dict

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

# 手动签到要逐个账号登录，可能跑好几分钟；同一时间只跑一轮，避免重复点击或前端超时重试时
# 同一个账号被并发登录、重复发通知。只用非阻塞 acquire，所以不绑定事件循环。
_manual_checkin_lock = threading.Lock()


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
    """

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


async def _run_single_hdhive_checkin(username: str, *, user: str) -> Dict[str, Any]:
    from tg_bot.features.hdhive.checkin import _parse_accounts_from_settings, checkin_account

    accounts = await asyncio.to_thread(_parse_accounts_from_settings)
    account = next((a for a in accounts if a.username == username), None)
    if not account:
        return _single_checkin_not_found(username, user)

    logger.info("🔁 触发 HDHive 立即签到（单账号）。", 用户=user or None, 目标账号=username, trace_id=get_trace_id())
    try:
        result = await asyncio.to_thread(checkin_account, username=account.username, password=account.password)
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


async def _run_all_hdhive_checkin(*, user: str, scope: str) -> Dict[str, Any]:
    from tg_bot.features.hdhive.checkin import checkin_all_accounts

    logger.info("🔁 触发 HDHive 立即签到（全部账号）。", 用户=user or None, mode=(scope or "all"), trace_id=get_trace_id())
    try:
        results = await asyncio.to_thread(checkin_all_accounts)
    except Exception as e:
        logger.fail(
            "❌ 立即签到异常：全部账号执行过程中发生未处理异常。建议：查看堆栈并检查网络/账号密码后重试。",
            用户=user or None,
            mode=(scope or "all"),
            trace_id=get_trace_id(),
            exc=e,
        )
        return {"ok": False, "detail": f"签到异常：{type(e).__name__}"}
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
        logger.warn("⚠️ 记录立即签到汇总日志失败：已忽略该异常，不影响接口返回。建议：检查日志字段序列化/输出通道。", trace_id=get_trace_id(), exc_info=True)
    await _notify_manual_checkin_results(results)
    return {"ok": True, "results": results}


@router.post("/admin/api/hdhive/checkin/run", response_class=JSONResponse)
async def admin_hdhive_checkin_run(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    """Run HDHive check-in now."""

    username, scope, error_response = await _manual_checkin_payload(request)
    if error_response is not None:
        return error_response
    if not _manual_checkin_lock.acquire(blocking=False):
        logger.info("ℹ️ 立即签到已拒绝：上一轮手动签到还没结束。", 用户=user or None, 目标账号=username or None, trace_id=get_trace_id())
        return JSONResponse(status_code=409, content={"ok": False, "detail": "签到正在进行，请等这一轮结束后再试"})
    try:
        if username:
            return await _run_single_hdhive_checkin(username, user=user)
        return await _run_all_hdhive_checkin(user=user, scope=scope)
    finally:
        _manual_checkin_lock.release()


__all__ = ["router"]

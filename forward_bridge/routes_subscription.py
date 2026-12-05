from __future__ import annotations

import hmac
from typing import Any, Dict, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from application.usecases.subscription_entrypoints import compatibility_view, get_native_subscription_backend, iter_subscriptions, native_selected
from core.exceptions.policy import build_runtime_policy_details, runtime_policy_log_kwargs
from core.log_helper import log_helper
from domain.media_workflows.errors import MediaWorkflowError
from ports.settings_provider import get_settings

from .config import verify_forward_token
from .models import ForwardDataResponse, ForwardResponse, ForwardSubscribePayload
from .route_dependencies import ensure_enabled
from .subscription_api import ensure_native_from_payload, native_forward_actor
from .subscription_identity import payload_media_type

subscription_router = APIRouter()


def _routes_module():
    from . import routes as routes_module

    return routes_module


@log_helper
def _log_forward_payload(routes_module: Any, payload: ForwardSubscribePayload, *, title: str, warn_text: str) -> None:
    routes_module.log(title)
    try:
        fields = {k: v for k, v in dict(payload).items() if k not in {"search_keywords", "search_sources"}}
        routes_module.log("  payload = " + routes_module.json.dumps(fields, ensure_ascii=False))
    except (ValueError, TypeError) as e:
        routes_module.biz.warn(warn_text, type(e).__name__, reason=type(e).__name__)
        routes_module.log("  payload = <print failed>")


def _invalid_tmdbid_response(routes_module: Any, payload_tmdbid: object, *, action: str) -> JSONResponse | None:
    try:
        tmdb_id = int(payload_tmdbid)
    except (ValueError, TypeError):
        routes_module.biz.warn(
            "⚠️ TMDB ID 解析失败：tmdbid=%s 无法解析为整数。建议检查 Forward 传参。",
            repr(payload_tmdbid),
            输入=repr(payload_tmdbid),
        )
        if action == "unsubscribe":
            msg = f"invalid tmdbid in unsubscribe: {payload_tmdbid}"
            routes_module.log(f"❌ {msg}")
            return JSONResponse(routes_module._resp(False, msg, data={"detail": msg}, code="INVALID_TMDBID"), status_code=422)
        detail = f"invalid tmdbid: {payload_tmdbid}"
        return JSONResponse(
            routes_module._resp(False, "tmdbid 无法解析为整数", data={"detail": detail}, code="INVALID_TMDBID"),
            status_code=422,
        )
    if tmdb_id <= 0:
        routes_module.biz.warn(
            "⚠️ TMDB ID 校验失败：tmdbid=%s 不是正整数。建议检查 Forward 传参。",
            repr(payload_tmdbid),
            输入=repr(payload_tmdbid),
        )
        if action == "unsubscribe":
            msg = f"invalid tmdbid in unsubscribe: {payload_tmdbid} (must be positive)"
            routes_module.log(f"❌ {msg}")
            return JSONResponse(
                routes_module._resp(False, "tmdbid 必须为正整数", data={"detail": msg}, code="INVALID_TMDBID"),
                status_code=422,
            )
        detail = f"invalid tmdbid: {payload_tmdbid} (must be positive)"
        return JSONResponse(
            routes_module._resp(False, "tmdbid 必须为正整数", data={"detail": detail}, code="INVALID_TMDBID"),
            status_code=422,
        )
    return None


def _parse_positive_tmdbid_or_response(
    routes_module: Any,
    payload_tmdbid: object,
    *,
    action: str,
) -> tuple[int | None, JSONResponse | None]:
    invalid_response = _invalid_tmdbid_response(routes_module, payload_tmdbid, action=action)
    if invalid_response is not None:
        return None, invalid_response
    return int(payload_tmdbid), None


def _invalid_season_response(routes_module, payload_season: object, *, action: str, detail: str) -> JSONResponse:
    routes_module.biz.warn(
        "⚠️ 季数校验失败：season=%s 不是非负整数。建议检查 Forward 传参。",
        repr(payload_season),
        输入=repr(payload_season),
        action=action,
        detail=detail,
    )
    msg = f"invalid season in {action}: {payload_season} ({detail})"
    return JSONResponse(
        routes_module._resp(False, "season 必须为非负整数（0 为特别篇）", data={"detail": msg}, code="INVALID_SEASON"),
        status_code=422,
    )


def _parse_optional_season_or_response(
    routes_module,
    payload_season: object,
    *,
    action: str,
) -> tuple[Optional[int], JSONResponse | None]:
    if payload_season is None:
        return None, None
    if isinstance(payload_season, str) and not payload_season.strip():
        return None, None
    if isinstance(payload_season, bool):
        return None, _invalid_season_response(routes_module, payload_season, action=action, detail="must be integer-like")
    try:
        season = int(payload_season)
    except (ValueError, TypeError) as e:
        return None, _invalid_season_response(routes_module, payload_season, action=action, detail=type(e).__name__)
    if season < 0:
        return None, _invalid_season_response(routes_module, payload_season, action=action, detail="must be non-negative")
    return season, None


@log_helper
def _warn_state_operation(routes_module: Any, warn_text: str, exc: Exception, *, key: Any) -> None:
    kwargs = {"key": str(key), "reason": type(exc).__name__}
    if "%s" in warn_text:
        routes_module.biz.warn(warn_text, type(exc).__name__, **kwargs)
    else:
        routes_module.biz.warn(warn_text, **kwargs)


async def _duplicate_pending_response(
    routes_module: Any,
    *,
    key: Any,
    kind: str,
    tmdb_id: int,
    season: Optional[int],
    warn_text: str,
    info_text: str,
) -> Any | None:
    if not (routes_module._STATE.pending_active(key, kind=kind) and routes_module._STATE.task_kind(key) == kind):
        return None
    try:
        await routes_module._STATE.mark_pending(key, kind)
    except (ValueError, KeyError, RuntimeError) as e:
        _warn_state_operation(routes_module, warn_text, e, key=key)
    routes_module.biz.info(info_text, tmdb_id=tmdb_id, season=season)
    routes_module.biz.step("HTTP 返回：返回 Forward 端响应并提示任务是否已受理。无需操作。", i=4, total=4)
    return routes_module._resp(True, "accepted")


async def _cancel_opposite_task(routes_module: Any, *, key: Any, opposite_kind: str, warn_text: str) -> None:
    if routes_module._STATE.task_kind(key) != opposite_kind:
        return
    try:
        await routes_module._STATE.cancel_task(key)
    except (ValueError, KeyError, RuntimeError) as e:
        _warn_state_operation(routes_module, warn_text, e, key=key)


async def _mark_pending_kind(routes_module: Any, *, key: Any, kind: str, warn_text: str) -> None:
    try:
        await routes_module._STATE.mark_pending(key, kind)
    except (ValueError, KeyError, RuntimeError) as e:
        _warn_state_operation(routes_module, warn_text, e, key=key)


async def _clear_pending_best_effort(routes_module: Any, key: Any) -> None:
    try:
        await routes_module._STATE.clear_pending(key)
    except (ValueError, KeyError, TypeError):
        pass


def _close_task_coro(task_coro: Any) -> None:
    try:
        task_coro.close()
    except (AttributeError, RuntimeError):
        pass


async def _register_task_best_effort(
    routes_module: Any,
    *,
    key: Any,
    kind: str,
    task: Any,
    claim: Any | None = None,
) -> None:
    try:
        if claim is not None:
            await routes_module._STATE.register_task(key, kind, task, claim=claim)
        else:
            await routes_module._STATE.register_task(key, kind, task)
    except (ValueError, KeyError) as e:
        routes_module.biz.warn(
            "⚠️ 后台任务注册失败：无法登记任务到状态表（%s），不影响后台任务执行。建议检查状态管理实现。",
            type(e).__name__,
            key=str(key),
            reason=type(e).__name__,
        )


def _task_failure_response(
    routes_module: Any,
    *,
    exc: Exception,
    tmdb_id: int,
    season: Optional[int],
    policy_key: str,
    fail_log: str,
    response_message: str,
) -> JSONResponse:
    routes_module.biz.fail(
        fail_log,
        str(exc)[:80],
        tmdb_id=tmdb_id,
        season=season,
        error=str(exc)[:80],
        **runtime_policy_log_kwargs(policy_key),
    )
    runtime_policy = build_runtime_policy_details(policy_key)
    return JSONResponse(
        routes_module._resp(
            False,
            response_message,
            data={"detail": str(exc)[:80], **runtime_policy},
            code=policy_key,
        ),
        status_code=500,
    )


async def _schedule_forward_task(
    routes_module: Any,
    *,
    key: Any,
    kind: str,
    task_coro: Any,
    task_name: str,
    tmdb_id: int,
    season: Optional[int],
    ok_log: str,
    policy_key: str,
    fail_log: str,
    response_message: str,
    pending_claim: Any | None = None,
) -> Any | None:
    try:
        task = routes_module.create_task_logged(task_coro, name=task_name, log=routes_module.biz)
        await _register_task_best_effort(routes_module, key=key, kind=kind, task=task, claim=pending_claim)
        routes_module.biz.ok(ok_log, tmdb_id, season, tmdb_id=tmdb_id, season=season)
        return None
    except (RuntimeError, ValueError) as e:
        await _clear_pending_best_effort(routes_module, key)
        _close_task_coro(task_coro)
        return _task_failure_response(
            routes_module,
            exc=e,
            tmdb_id=tmdb_id,
            season=season,
            policy_key=policy_key,
            fail_log=fail_log,
            response_message=response_message,
        )


async def _claim_pending_or_duplicate_response(
    routes_module: Any,
    *,
    key: Any,
    kind: str,
    tmdb_id: int,
    season: Optional[int],
    warn_text: str,
    info_text: str,
) -> tuple[Any | None, Any | None]:
    try:
        claimed_pending = await routes_module._STATE.claim_pending(key, kind)
    except (AttributeError, ValueError, KeyError, RuntimeError) as e:
        _warn_state_operation(routes_module, warn_text, e, key=key)
        return None, None

    if not claimed_pending:
        routes_module.biz.info(info_text, tmdb_id=tmdb_id, season=season)
        routes_module.biz.step("HTTP 返回：返回 Forward 端响应并提示任务是否已受理。无需操作。", i=4, total=4)
        return None, routes_module._resp(True, "accepted")

    pending_claim = claimed_pending if hasattr(claimed_pending, "generation") else None
    return pending_claim, None


_USERNAME_KEYS = ("username", "user_name", "mediahelp_username", "login_username", "owner", "owner_name", "created_by")
_USERNAME_NESTED_KEYS = ("raw", "params", "subscription_info", "user", "owner", "account")


def _normalize_username(value: object) -> str:
    try:
        return str(value or "").strip().lower()
    except (ValueError, TypeError):
        return ""


def _iter_subscription_user_values(data: object):
    if not isinstance(data, dict):
        return
    for key in _USERNAME_KEYS:
        value = data.get(key)
        if value not in (None, ""):
            yield value
    for key in _USERNAME_NESTED_KEYS:
        nested = data.get(key)
        if isinstance(nested, dict):
            yield from _iter_subscription_user_values(nested)


def _subscription_matches_username(entry: Dict[str, Any], username: str) -> bool:
    target = _normalize_username(username)
    values = [_normalize_username(value) for value in _iter_subscription_user_values(entry)]
    values = [value for value in values if value]
    if not values:
        # Older cached snapshots did not record owner/user fields; keep them visible
        # instead of silently hiding all subscriptions for legacy cache entries.
        return True
    if not target:
        return False
    return any(value == target for value in values)


def _native_failure(routes_module, exc: MediaWorkflowError) -> JSONResponse:
    status = 404 if exc.code == "NOT_FOUND" else 422 if exc.code == "VALIDATION_ERROR" else 409
    if exc.code.startswith("MEDIA_") or exc.code == "CREDENTIAL_UNAVAILABLE":
        status = 503
    warnings = (exc.details or {}).get("warnings")
    diagnostics = {"warnings": warnings} if warnings else None
    return JSONResponse(routes_module._resp(False, exc.message, data=diagnostics, code=exc.code), status_code=status)


async def _native_find(tmdb_id: int, media_type: str | None = None) -> dict | None:
    actor = native_forward_actor()
    filters = {"media_type": media_type} if media_type in {"movie", "tv"} else {}
    found = [item async for item in iter_subscriptions(actor, backend=get_native_subscription_backend(), **filters) if item["tmdb_id"] == tmdb_id]
    if len(found) > 1:
        raise MediaWorkflowError("SUBSCRIPTION_AMBIGUOUS", "已有多个本地订阅，请从管理页面选择具体订阅")
    return found[0] if found else None


async def _native_remove(routes_module, tmdb_id: int, season: int | None, media_type: str | None = None):
    try:
        subscribed = await _native_find(tmdb_id, media_type)
        if subscribed is None:
            raise MediaWorkflowError("NOT_FOUND", "原生订阅不存在")
        backend = get_native_subscription_backend()
        actor = native_forward_actor()
        ident, revision = subscribed["subscription_id"], subscribed["revision"]
        selection = subscribed["selection"]
        if season is None:
            await backend.archive(actor, ident, revision, uuid4().hex)
        elif subscribed["media_type"] != "tv":
            raise MediaWorkflowError("VALIDATION_ERROR", "电影订阅不能按季取消")
        elif selection["mode"] == "all":
            if season != 0:
                raise MediaWorkflowError("VALIDATION_ERROR", "请先在管理端将全部季订阅改为明确选季")
            if selection["include_specials"]:
                ranges = {k: v for k, v in selection.get("episode_ranges", {}).items() if k != "0"}
                await backend.update_selection(actor, ident, revision, {**selection, "include_specials": False, "episode_ranges": ranges}, uuid4().hex)
        elif season in selection["seasons"]:
            remaining = [value for value in selection["seasons"] if value != season]
            if remaining:
                ranges = {key: value for key, value in selection.get("episode_ranges", {}).items() if int(key) != season}
                next_selection = {**selection, "seasons": remaining, "include_specials": 0 in remaining, "episode_ranges": ranges}
                await backend.update_selection(actor, ident, revision, next_selection, uuid4().hex)
            else:
                await backend.archive(actor, ident, revision, uuid4().hex)
    except MediaWorkflowError as exc:
        return _native_failure(routes_module, exc)
    return JSONResponse(routes_module._resp(True, "accepted", data={"status": "unsubscribed", "uuid": ident}))


async def handle_forward_user_subscribe_list(username: str, refresh: bool = False):
    routes_module = _routes_module()
    if native_selected():
        expected = str(getattr(get_settings(), "ADMIN_USERNAME", "") or "").strip()
        if not expected or not hmac.compare_digest(username.strip().encode(), expected.encode()):
            return JSONResponse(routes_module._resp(False, "unknown subscription owner", code="FORBIDDEN"), status_code=403)
        try:
            items = [compatibility_view(row) async for row in iter_subscriptions(native_forward_actor(), backend=get_native_subscription_backend())]
        except MediaWorkflowError as exc:
            return _native_failure(routes_module, exc)
        return routes_module._resp(True, "ok", data={"username": username, "items": items})

    with routes_module.biz.entry(
        domain="转发桥",
        action="订阅列表",
        group_title="转发桥 查询订阅",
        username=username,
        refresh=bool(refresh),
    ):
        routes_module.log(f"📥 Forward 查询用户订阅列表: username={username}")
        routes_module.biz.step(
            f"▶️ 刷新订阅缓存：按需刷新订阅快照（refresh={bool(refresh)}）。如无 refresh 将使用 TTL 缓存。",
            i=1,
            total=2,
            refresh=bool(refresh),
            username=username,
        )
        try:
            await routes_module.refresh_sub_cache(force=bool(refresh))
        except (RuntimeError, ValueError, OSError) as e:
            routes_module.biz.warn_once(
                "⚠️ 非关键异常已忽略：查询订阅列表时刷新订阅缓存失败（已退化为当前缓存）。建议检查 MediaHelp 连接与缓存刷新链路。",
                username=username,
                refresh=bool(refresh),
                原因=type(e).__name__,
                错误=str(e),
            )
        items = []
        for tmdb_id, entry in routes_module.get_subscriptions_snapshot().items():
            try:
                if not _subscription_matches_username(entry, username):
                    continue
                tmdb_id_int = int(entry.get("tmdb_id") or (tmdb_id[1] if isinstance(tmdb_id, tuple) else tmdb_id))
                item = {
                    "tmdb_id": tmdb_id_int,
                    "media_type": entry.get("media_type") or "",
                    "name": entry.get("name"),
                    "uuid": entry.get("uuid"),
                    "cron": entry.get("cron"),
                    "selected_seasons": entry.get("selected_seasons") or [],
                    "full_season": not bool(entry.get("selected_seasons") or []),
                }
                if entry.get("uuids"):
                    item["uuids"] = entry.get("uuids")
                items.append(item)
            except (ValueError, TypeError, KeyError) as e:
                routes_module.biz.detail(
                    f"ℹ️ 订阅列表项构造失败：该条记录已跳过（{type(e).__name__}）。建议检查订阅缓存数据结构。",
                    reason=type(e).__name__,
                )
                continue
        items.sort(key=lambda x: int(x.get("tmdb_id") or 0))
        routes_module.biz.ok(
            "✅ 返回订阅列表：已生成用户订阅快照（items=%s）。无需操作。",
            len(items),
            username=username,
            items=len(items),
        )
        routes_module.biz.step("▶️ HTTP 返回：返回订阅列表响应。无需操作。", i=2, total=2)
        return routes_module._resp(True, "ok", data={"username": username, "items": items})


@subscription_router.get(
    "/api/v1/subscribe/user/{username}",
    response_model=ForwardDataResponse,
    dependencies=[Depends(verify_forward_token), Depends(ensure_enabled)],
)
async def forward_user_subscribe_list(username: str, refresh: bool = False):
    return await _routes_module().handle_forward_user_subscribe_list(username, refresh=refresh)


async def handle_forward_subscribe(payload: ForwardSubscribePayload):
    routes_module = _routes_module()

    routes_module.biz.detail(
        "📩 收到 Forward 订阅请求：已接收订阅请求并准备解析参数。无需操作。",
        stage="forward_bridge",
        tmdbid=getattr(payload, "tmdbid", None),
        season=getattr(payload, "season", None),
    )
    routes_module.biz.step(
        "▶️ 解析订阅请求：校验 tmdbid/season 并进行轻量解析。失败将返回 422。",
        i=1,
        total=4,
        tmdbid=getattr(payload, "tmdbid", None),
        season=getattr(payload, "season", None),
    )
    _log_forward_payload(
        routes_module,
        payload,
        title="📩 Forward 订阅请求:",
        warn_text="⚠️ 订阅请求参数打印失败：无法序列化 payload（%s），已跳过打印但不影响处理。建议检查 payload 字段类型。",
    )

    tmdb_id, invalid_tmdbid_response = _parse_positive_tmdbid_or_response(routes_module, payload.tmdbid, action="subscribe")
    if invalid_tmdbid_response is not None:
        return invalid_tmdbid_response
    assert tmdb_id is not None

    season, invalid_season_response = _parse_optional_season_or_response(routes_module, payload.season, action="subscribe")
    if invalid_season_response is not None:
        return invalid_season_response

    if native_selected():
        try:
            receipt = await ensure_native_from_payload(payload)
        except MediaWorkflowError as exc:
            return _native_failure(routes_module, exc)
        except ValueError:
            return _native_failure(routes_module, MediaWorkflowError("VALIDATION_ERROR", "订阅参数不合法"))
        data = {"uuid": receipt["subscription_id"], "status": "accepted", "job": receipt["job_receipt"]}
        if receipt.get("warnings"):
            data["warnings"] = receipt["warnings"]
        return JSONResponse(routes_module._resp(True, "accepted", data=data))

    key = routes_module._pending_key(tmdb_id, season, payload_media_type(payload))
    routes_module.biz.step("pending 去重/互斥：避免同一 tmdb/season 并发重复订阅。失败将继续处理但可能重复。", i=2, total=4)

    duplicate_response = await _duplicate_pending_response(
        routes_module,
        key=key,
        kind="sub",
        tmdb_id=tmdb_id,
        season=season,
        warn_text="⚠️ pending TTL 延长失败：无法刷新 pending 状态（%s），不影响订阅处理。建议检查 KV 缓存/状态管理。",
        info_text="ℹ️ 重复订阅请求已合并：同一 tmdb_id/season 任务已在处理中，仅延长 pending TTL。无需操作。",
    )
    if duplicate_response is not None:
        return duplicate_response

    await _cancel_opposite_task(
        routes_module,
        key=key,
        opposite_kind="unsub",
        warn_text="⚠️ 取消反向任务失败：无法取消正在执行的反向任务（%s），将继续按当前操作处理。建议检查任务状态管理。",
    )

    pending_claim, duplicate_response = await _claim_pending_or_duplicate_response(
        routes_module,
        key=key,
        kind="sub",
        tmdb_id=tmdb_id,
        season=season,
        warn_text="⚠️ 标记 pending 失败：无法写入 pending 状态（%s），Forward 端可能短暂显示不同步。建议检查 KV 缓存/状态管理。",
        info_text="ℹ️ 重复订阅请求已合并：同一 tmdb_id/season 任务已在处理中，仅延长 pending TTL。无需操作。",
    )
    if duplicate_response is not None:
        return duplicate_response

    routes_module.biz.step("调度后台任务：创建后台订阅任务并维护 pending 心跳。失败将返回 500。", i=3, total=4, action="subscribe")
    task_error_response = await _schedule_forward_task(
        routes_module,
        key=key,
        kind="sub",
        task_coro=routes_module.ensure_sub_job(payload, tmdb_id, season),
        task_name=f"forward_bg_sub:{tmdb_id}:{season}",
        tmdb_id=tmdb_id,
        season=season,
        ok_log="✅ 已受理订阅请求：订阅任务已进入后台处理（tmdb_id=%s season=%s）。无需操作。",
        policy_key="forward.bridge.subscribe_task_failed",
        fail_log="❌ 创建订阅后台任务失败：无法调度订阅后台任务（%s）。建议检查事件循环/任务队列容量。",
        response_message="forward bridge 调度后台订阅任务失败",
        pending_claim=pending_claim,
    )
    if task_error_response is not None:
        return task_error_response

    return routes_module._resp(True, "accepted")


@subscription_router.post(
    "/api/v1/subscribe/",
    response_model=ForwardResponse,
    dependencies=[Depends(verify_forward_token), Depends(ensure_enabled)],
)
async def forward_subscribe(payload: ForwardSubscribePayload):
    return await _routes_module().handle_forward_subscribe(payload)


async def handle_forward_unsubscribe(payload: ForwardSubscribePayload):
    routes_module = _routes_module()

    routes_module.biz.detail(
        "📩 收到 Forward 取消订阅请求：已接收取消订阅请求并准备解析参数。无需操作。",
        stage="forward_bridge",
        tmdbid=getattr(payload, "tmdbid", None),
        season=getattr(payload, "season", None),
    )
    routes_module.biz.step(
        "▶️ 解析取消订阅请求：校验 tmdbid/season 并进行轻量解析。失败将返回 422。",
        i=1,
        total=4,
        tmdbid=getattr(payload, "tmdbid", None),
        season=getattr(payload, "season", None),
    )
    _log_forward_payload(
        routes_module,
        payload,
        title="📩 Forward 取消订阅请求(body):",
        warn_text="⚠️ 取消订阅请求参数打印失败：无法序列化 payload（%s），已跳过打印但不影响处理。建议检查 payload 字段类型。",
    )

    tmdb_id, invalid_tmdbid_response = _parse_positive_tmdbid_or_response(routes_module, payload.tmdbid, action="unsubscribe")
    if invalid_tmdbid_response is not None:
        return invalid_tmdbid_response
    assert tmdb_id is not None

    season, invalid_season_response = _parse_optional_season_or_response(routes_module, payload.season, action="unsubscribe")
    if invalid_season_response is not None:
        return invalid_season_response

    routes_module.biz.ok(
        "✅ 解析 tmdb_id：已解析订阅参数（tmdb_id=%s season=%s）。无需操作。",
        tmdb_id,
        season,
        tmdb_id=tmdb_id,
        season=season,
    )
    routes_module.biz.step("pending 去重/互斥：避免同一 tmdb/season 并发重复取消订阅。失败将继续处理但可能重复。", i=2, total=4, action="unsubscribe")

    if native_selected():
        return await _native_remove(routes_module, tmdb_id, season, payload_media_type(payload, infer=False))

    key = routes_module._pending_key(tmdb_id, season, payload_media_type(payload, infer=False))

    duplicate_response = await _duplicate_pending_response(
        routes_module,
        key=key,
        kind="unsub",
        tmdb_id=tmdb_id,
        season=season,
        warn_text="⚠️ pending TTL 延长失败：无法刷新 pending 状态（%s），不影响取消订阅处理。建议检查 KV 缓存/状态管理。",
        info_text="ℹ️ 重复取消订阅请求已合并：同一 tmdb_id/season 任务已在处理中，仅延长 pending TTL。无需操作。",
    )
    if duplicate_response is not None:
        return duplicate_response

    await _cancel_opposite_task(
        routes_module,
        key=key,
        opposite_kind="sub",
        warn_text="⚠️ 取消反向任务失败：无法取消正在执行的反向任务（%s），将继续按当前操作处理。建议检查任务状态管理。",
    )

    pending_claim, duplicate_response = await _claim_pending_or_duplicate_response(
        routes_module,
        key=key,
        kind="unsub",
        tmdb_id=tmdb_id,
        season=season,
        warn_text="⚠️ 标记 pending 失败：无法写入 pending 状态（%s），Forward 端可能短暂显示不同步。建议检查 KV 缓存/状态管理。",
        info_text="ℹ️ 重复取消订阅请求已合并：同一 tmdb_id/season 任务已在处理中，仅延长 pending TTL。无需操作。",
    )
    if duplicate_response is not None:
        return duplicate_response

    routes_module.biz.step("调度后台任务：创建后台取消订阅任务并维护 pending 心跳。失败将返回 500。", i=3, total=4, action="unsubscribe")
    task_error_response = await _schedule_forward_task(
        routes_module,
        key=key,
        kind="unsub",
        task_coro=routes_module.ensure_unsub_job(tmdb_id, season, payload_media_type(payload, infer=False)),
        task_name=f"forward_bg_unsub:{tmdb_id}:{season}",
        tmdb_id=tmdb_id,
        season=season,
        ok_log="✅ 已受理取消订阅：取消订阅任务已进入后台处理（tmdb_id=%s season=%s）。无需操作。",
        policy_key="forward.bridge.unsubscribe_task_failed",
        fail_log="❌ 创建取消订阅后台任务失败：无法调度取消订阅后台任务（%s）。建议检查事件循环/任务队列容量。",
        response_message="forward bridge 调度后台取消订阅任务失败",
        pending_claim=pending_claim,
    )
    if task_error_response is not None:
        return task_error_response

    return routes_module._resp(True, "accepted")


@subscription_router.delete(
    "/api/v1/subscribe/",
    response_model=ForwardResponse,
    dependencies=[Depends(verify_forward_token), Depends(ensure_enabled)],
)
async def forward_unsubscribe(payload: ForwardSubscribePayload):
    return await _routes_module().handle_forward_unsubscribe(payload)


async def handle_forward_unsubscribe_by_mediaid(
    mediaid: str,
    season: Optional[int] = None,
):
    routes_module = _routes_module()

    routes_module.biz.detail(
        "📩 收到 Forward mediaid 取消订阅请求",
        stage="forward_bridge",
        mediaid=mediaid,
        season=season,
    )
    routes_module.biz.step(
        "解析 mediaid 取消订阅：解析 mediaid 并决定取消订阅范围（电影/剧集/季）。失败将返回 422。",
        i=1,
        total=4,
        mediaid=mediaid,
        season=season,
    )
    routes_module.log(f"📩 Forward 取消订阅请求(mediaid): {mediaid} season={season}")

    tmdb_id = routes_module._parse_tmdb_from_mediaid(mediaid)
    if tmdb_id is None:
        routes_module.biz.step("pending 去重/互斥：避免同一 mediaid 并发重复取消订阅。失败将继续处理但可能重复。", i=2, total=4)
        msg = f"invalid mediaid in unsubscribe: {mediaid}"
        routes_module.log(f"❌ {msg}")
        return JSONResponse(routes_module._resp(False, msg, data={"detail": msg}, code="INVALID_MEDIAID"), status_code=422)

    routes_module.biz.ok(
        "✅ 解析 tmdb_id：已解析 mediaid 对应 tmdb_id（tmdb_id=%s season=%s）。无需操作。",
        tmdb_id,
        season,
        tmdb_id=tmdb_id,
        season=season,
    )
    routes_module.biz.step("pending 去重/互斥：避免同一 mediaid 并发重复取消订阅。失败将继续处理但可能重复。", i=2, total=4)

    season, invalid_season_response = _parse_optional_season_or_response(routes_module, season, action="unsubscribe_by_mediaid")
    if invalid_season_response is not None:
        return invalid_season_response

    if native_selected():
        return await _native_remove(routes_module, tmdb_id, season, None)

    key = routes_module._pending_key(tmdb_id, season)
    duplicate_response = await _duplicate_pending_response(
        routes_module,
        key=key,
        kind="unsub",
        tmdb_id=tmdb_id,
        season=season,
        warn_text="⚠️ pending TTL 延长失败：无法刷新 pending 状态（%s），不影响取消订阅处理。建议检查 KV 缓存/状态管理。",
        info_text="ℹ️ 重复取消订阅请求已合并：同一 tmdb_id/season 任务已在处理中，仅延长 pending TTL。无需操作。",
    )
    if duplicate_response is not None:
        return duplicate_response

    await _cancel_opposite_task(
        routes_module,
        key=key,
        opposite_kind="sub",
        warn_text="⚠️ 取消反向任务失败：无法取消正在执行的反向任务（%s），将继续按当前操作处理。建议检查任务状态管理。",
    )

    pending_claim, duplicate_response = await _claim_pending_or_duplicate_response(
        routes_module,
        key=key,
        kind="unsub",
        tmdb_id=tmdb_id,
        season=season,
        warn_text="⚠️ 标记 pending 失败：无法写入 pending 状态（%s），Forward 端可能短暂显示不同步。建议检查 KV 缓存/状态管理。",
        info_text="ℹ️ 重复取消订阅请求已合并：同一 tmdb_id/season 任务已在处理中，仅延长 pending TTL。无需操作。",
    )
    if duplicate_response is not None:
        return duplicate_response

    routes_module.biz.step("调度后台任务：创建后台取消订阅任务并维护 pending 心跳。失败将返回 500。", i=3, total=4, action="unsubscribe")
    task_error_response = await _schedule_forward_task(
        routes_module,
        key=key,
        kind="unsub",
        task_coro=routes_module.ensure_unsub_job(int(tmdb_id), season),
        task_name=f"forward_bg_unsub:{tmdb_id}:{season}",
        tmdb_id=tmdb_id,
        season=season,
        ok_log="✅ 已受理取消订阅：取消订阅任务已进入后台处理（tmdb_id=%s season=%s）。无需操作。",
        policy_key="forward.bridge.unsubscribe_task_failed",
        fail_log="❌ 创建取消订阅后台任务失败：无法调度取消订阅后台任务（%s）。建议检查事件循环/任务队列容量。",
        response_message="forward bridge 调度后台取消订阅任务失败",
        pending_claim=pending_claim,
    )
    if task_error_response is not None:
        return task_error_response

    return routes_module._resp(True, "accepted")


@subscription_router.delete(
    "/api/v1/subscribe/media/{mediaid}",
    response_model=ForwardDataResponse,
    dependencies=[Depends(verify_forward_token), Depends(ensure_enabled)],
)
async def forward_unsubscribe_by_mediaid(
    mediaid: str,
    season: Optional[int] = None,
):
    return await _routes_module().handle_forward_unsubscribe_by_mediaid(mediaid, season=season)


async def handle_forward_subscribe_status(
    mediaid: str,
    season: Optional[int] = None,
    refresh: bool = False,
):
    routes_module = _routes_module()

    routes_module.log(f"🔍 Forward 查询订阅状态: {mediaid} season={season} refresh={refresh}")

    tmdb_id = routes_module._parse_tmdb_from_mediaid(mediaid)
    if tmdb_id is None:
        routes_module.log(f"⚠️ mediaid 解析 tmdb 失败: {mediaid}")
        return routes_module._resp(True, "ok", data={"subscribed": False, "status": "not_subscribed", "mediaid": mediaid})

    season, invalid_season_response = _parse_optional_season_or_response(routes_module, season, action="subscribe_status")
    if invalid_season_response is not None:
        return invalid_season_response

    if native_selected():
        try:
            row = await _native_find(tmdb_id, "tv" if season is not None else None)
        except MediaWorkflowError as exc:
            return _native_failure(routes_module, exc)
        view = compatibility_view(row) if row is not None else {}
        subscribed = row is not None
        if row is not None and season is not None:
            subscribed = row["selection"]["include_specials"] if season == 0 else view["full_season"] or season in view["selected_seasons"]
        return routes_module._resp(
            True,
            "ok",
            data={
                **view,
                "seasons": view.get("selected_seasons", []),
                "subscribed": subscribed,
                "status": "subscribed" if subscribed else "not_subscribed",
                "mediaid": mediaid,
            },
        )

    if routes_module._pending_unsub_active(tmdb_id, season):
        return routes_module._resp(True, "ok", data={"subscribed": False, "status": "pending_unsubscribe", "mediaid": mediaid})
    if routes_module._pending_active(tmdb_id, season):
        return routes_module._resp(True, "ok", data={"subscribed": True, "status": "pending_subscribe", "mediaid": mediaid})

    try:
        if refresh:
            await routes_module.refresh_sub_cache(force=True)
        else:
            await routes_module.refresh_sub_cache()
    except (RuntimeError, ValueError, OSError) as e:
        routes_module.biz.warn_once(
            "⚠️ 非关键异常已忽略：查询订阅状态时刷新订阅缓存失败（已退化为当前缓存）。建议检查 MediaHelp 连接与缓存刷新链路。",
            mediaid=mediaid,
            tmdb_id=tmdb_id,
            season=season,
            refresh=bool(refresh),
            原因=type(e).__name__,
            错误=str(e),
        )

    subscribed = routes_module.is_season_subscribed_from_cache(tmdb_id, season)
    entry = routes_module.get_sub_entry(tmdb_id)

    routes_module.log(f"🔎 状态: mediaid={mediaid} tmdb_id={tmdb_id} season={season} subscribed={subscribed}")

    data: Dict[str, Any] = {
        "subscribed": subscribed,
        "status": "subscribed" if subscribed else "not_subscribed",
        "mediaid": mediaid,
    }

    if entry:
        seasons = entry.get("selected_seasons") or []
        data.update(
            name=entry.get("name"),
            uuid=entry.get("uuid"),
            cron=entry.get("cron"),
            seasons=seasons,
            full_season=not bool(seasons),
        )

    return routes_module._resp(True, "ok", data=data)


@subscription_router.get(
    "/api/v1/subscribe/media/{mediaid}",
    response_model=ForwardDataResponse,
    dependencies=[Depends(verify_forward_token), Depends(ensure_enabled)],
)
async def forward_subscribe_status(
    mediaid: str,
    season: Optional[int] = None,
    refresh: bool = False,
):
    return await _routes_module().handle_forward_subscribe_status(mediaid, season=season, refresh=refresh)

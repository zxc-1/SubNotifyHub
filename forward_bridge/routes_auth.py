from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from application.usecases.subscription_entrypoints import native_selected

from .auth import MediaHelpLoginOutcome, not_a_login_failure_hint
from .config import get_mediahelp_login_username, verify_forward_token
from .login_guard import (
    NOTIFY_INTERVAL_SEC,
    LoginAttempt,
    admit_login_attempt,
    client_key,
    get_login_guard,
    rate_limited_response,
    warn_if_locked,
)
from .notify_ctx import get_login_notify_ctx
from .route_dependencies import ensure_enabled

auth_router = APIRouter()


def _routes_module():
    from . import routes as routes_module

    return routes_module


async def _native_login(request: Request, form, routes_module) -> JSONResponse:
    from .native_auth import native_bridge_auth

    username, password = form.get("username"), form.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        return JSONResponse(routes_module._resp(False, "username or password empty", code="USERNAME_OR_PASSWORD_EMPTY"), status_code=422)
    try:
        await native_bridge_auth.login(username, password, source_ip=client_key(request), client_name="Forward")
    except HTTPException as exc:
        if exc.status_code == 429:
            # 和走 MediaHelp 时同一个限流回复：code LOGIN_RATE_LIMITED，带 Retry-After
            return rate_limited_response(int((exc.headers or {}).get("Retry-After", "1")))
        return JSONResponse(
            routes_module._resp(False, exc.detail, code="NATIVE_BRIDGE_LOGIN_REJECTED"),
            status_code=exc.status_code,
            headers=exc.headers,
        )
    return JSONResponse({"access_token": "forward-native-bridge", "token_type": "bearer", "ok": True, "msg": "ok", "data": {}})


async def _refresh_sub_cache_after_login(routes_module) -> None:
    routes_module.biz.step("▶️ 刷新订阅缓存：强制刷新订阅快照供客户端查询接口使用。失败将退化为旧缓存。", i=4, total=4, force=True)
    try:
        await routes_module.refresh_sub_cache(force=True)
    except (RuntimeError, ValueError, OSError) as e:
        routes_module.biz.warn_once(
            "⚠️ 非关键异常已忽略：登录成功后的订阅缓存刷新失败（已退化为旧缓存）。建议：请检查 MediaHelp 连接与缓存刷新链路。",
            原因=type(e).__name__,
            错误=str(e),
        )
    else:
        routes_module.biz.ok("✅ 订阅缓存已刷新：已刷新订阅快照，后续查询将使用最新数据。无需操作。")


def login_failed_response() -> JSONResponse:
    """MediaHelp 拒绝登录时的 401。用户名不一致（Forward、Rex）也回这一个，免得从响应探出绑定的用户名。"""
    return JSONResponse(_routes_module()._resp(False, "login to MediaHelp failed", code="MEDIAHELP_LOGIN_FAILED"), status_code=401)


def _reject_unbound_username(routes_module, *, attempt: LoginAttempt, client_name: str, username: str) -> JSONResponse:
    """MediaHelp 接受了这对账号密码，但用户名不是绑定的 MEDIAHELP_LOGIN_USERNAME：回和密码错同一个 401。

    不保存它返回的 token、不改绑定的凭据、不写 .env、不发通知，只记日志；放行时记的那次失败保留（照样计入限流）。
    """
    routes_module.biz.warn(
        f"⚠️ {client_name} 测试登录已拒绝：MediaHelp 接受了提交的账号密码，但用户名与已配置的 MEDIAHELP_LOGIN_USERNAME 不一致，"
        "没有保存它返回的 token，共享 token 和绑定的凭据保持不变，计入登录失败次数。如需换账号，请先在配置页修改 MediaHelp 用户名。",
        code="USERNAME_NOT_BOUND",
        username=username,
    )
    warn_if_locked(attempt.key, client_name=client_name)
    return login_failed_response()


async def _login_with_mediahelp(
    routes_module, *, attempt: LoginAttempt, client_name: str, username: str, password: str, origin: dict, bound_username: str | None
) -> JSONResponse | None:
    """不管用户名对不对，都用提交的账号密码请求 MediaHelp，结论只看 MediaHelp 怎么回，状态码和耗时都探不出绑定的用户名。

    MediaHelp 接受了、且用户名是绑定的那个（或没绑定）才保存 token 和凭据。成功返回 None，否则返回要回给客户端的响应。
    """
    outcome = await routes_module.request_mediahelp_login(username, password)
    bound = get_mediahelp_login_username() if bound_username is None else bound_username.strip()
    if outcome.ok and bound and username != bound:
        return _reject_unbound_username(routes_module, attempt=attempt, client_name=client_name, username=username)
    if outcome.ok:
        outcome = await routes_module.save_mediahelp_login(outcome, username, password)
    if outcome.ok:
        return None
    return await _reject_failed_login(routes_module, attempt=attempt, client_name=client_name, username=username, origin=origin, outcome=outcome)


async def _send_suppressed_failures_summary(count: int, origin: dict) -> None:
    """限频期结束时补发：期间被合并、还没随别的通知带出去的失败次数（login_guard 定时调用）。"""
    routes_module = _routes_module()
    minutes = int(NOTIFY_INTERVAL_SEC // 60)
    reason = f"过去 {minutes} 分钟又有 {count} 次失败（为避免刷屏没有逐条通知），之后没有新的失败。"
    routes_module.biz.warn(
        f"⚠️ MediaHelp 测试登录失败汇总：过去 {minutes} 分钟又有 {count} 次失败，已补发一条汇总通知。建议：确认是否有人在猜密码。",
        失败次数=count,
    )
    try:
        await routes_module.notify_mediahelp("mediahelp_login_failed", {"reason": reason, **origin})
    except (ValueError, TypeError, KeyError, RuntimeError) as e:
        routes_module.biz.warn(
            "⚠️ 登录失败汇总通知发送失败：无法通知 MediaHelp（%s）。建议检查通知配置/网络连通性。",
            type(e).__name__,
            原因=type(e).__name__,
        )


# 不算登录失败时回给客户端的：(HTTP 状态码, code, message)
_NOT_A_LOGIN_FAILURE_REPLIES: dict[str, tuple[int, str, str]] = {
    "unreachable": (
        502,
        "MEDIAHELP_UNREACHABLE",
        "MediaHelp 连不上：这次不算登录失败。请确认 MediaHelp 服务在运行、MEDIAHELP_BASE 地址正确后重试。",
    ),
    "rate_limited": (503, "MEDIAHELP_RATE_LIMITED", "MediaHelp 在限流：这次不算登录失败。请稍等几分钟再试。"),
    "unexpected_response": (
        502,
        "MEDIAHELP_UNEXPECTED_RESPONSE",
        "MediaHelp 的响应不是预期的登录结果：这次不算登录失败。多半是 MEDIAHELP_BASE 地址或 MediaHelp 版本不对，请确认地址指向 MediaHelp 本身。",
    ),
    "store_failed": (
        500,
        "MEDIAHELP_TOKEN_STORE_FAILED",
        "服务端保存 MediaHelp token 失败：这次不算登录失败。请管理员检查数据目录（/data）的写权限和磁盘空间。",
    ),
}


def _reply_not_a_login_failure(routes_module, *, attempt: LoginAttempt, client_name: str, outcome: MediaHelpLoginOutcome) -> JSONResponse:
    """不是 MediaHelp 明确拒绝（连不上、限流、响应不对、本地写 token 失败）：撤回放行时记的那次失败，不发「登录失败」通知。"""
    if attempt.stamp is not None:
        get_login_guard().release(attempt.key, attempt.stamp)
    status_code, code, message = _NOT_A_LOGIN_FAILURE_REPLIES[outcome.failure]
    what, advice = not_a_login_failure_hint(outcome.failure, retry_after_sec=outcome.retry_after_sec)
    headers: dict[str, str] = {}
    if outcome.failure == "rate_limited" and outcome.retry_after_sec:
        # MediaHelp 给了 Retry-After：文案写出要等多久，响应也带上同样的 Retry-After
        message = f"MediaHelp 在限流：这次不算登录失败。请{advice}。"
        headers["Retry-After"] = str(outcome.retry_after_sec)
    routes_module.biz.warn(
        f"⚠️ {client_name} 测试登录未完成：{what}（{outcome.reason}），不是密码错，不计入登录失败次数，也不发登录失败通知。建议：{advice}。",
        code=code,
        status_code=outcome.status_code,
    )
    routes_module.biz.set_result("warn", f"未完成（{what}，{status_code}，不计入失败次数）", 原因=outcome.reason)
    return JSONResponse(routes_module._resp(False, message, code=code), status_code=status_code, headers=headers or None)


async def _reject_failed_login(
    routes_module, *, attempt: LoginAttempt, client_name: str, username: str, origin: dict, outcome: MediaHelpLoginOutcome
) -> JSONResponse:
    """MediaHelp 登录未通过：失败次数在放行时已经记过，这里只负责告警和限频通知。不是明确拒绝的另走 _reply_not_a_login_failure。"""
    if not outcome.counts_as_login_failure:
        return _reply_not_a_login_failure(routes_module, attempt=attempt, client_name=client_name, outcome=outcome)
    key = attempt.key
    routes_module.biz.fail(
        f"❌ {client_name} 测试登录失败：MediaHelp 登录未通过（用户名=%s）。建议检查账号密码与 MediaHelp 服务状态。",
        username,
        username=username,
        status_code=401,
    )
    warn_if_locked(key, client_name=client_name)
    suppressed = get_login_guard().take_notify_slot(origin=origin, on_summary=_send_suppressed_failures_summary)
    if suppressed is not None:
        payload = {"username": username, "status_code": 401, "reason": "login to MediaHelp failed", **origin}
        if suppressed:
            payload["suppressed_failures"] = suppressed
        try:
            await routes_module.notify_mediahelp("mediahelp_login_failed", payload)
        except (ValueError, TypeError, KeyError, RuntimeError) as e:
            routes_module.biz.warn(
                "⚠️ 登录失败通知发送失败：无法通知 MediaHelp（%s）。建议检查通知配置/网络连通性。",
                type(e).__name__,
                reason=type(e).__name__,
            )
    return login_failed_response()


async def handle_login_access_token(request: Request, *, notify_success: bool = True, bound_username: str | None = None):
    """
    Forward 配置页 “测试链接”：POST username/password 过来。
    这里帮它去 MediaHelp 登录，并缓存 token。

    bound_username：只保存这个账号的登录结果；None 时取 MEDIAHELP_LOGIN_USERNAME，为空表示不限制（Rex 传自己的绑定）。
    """
    routes_module = _routes_module()
    origin = get_login_notify_ctx()
    client_name = origin["source_tag"]

    form = await request.form()
    if native_selected():
        return await _native_login(request, form, routes_module)
    username = (form.get("username") or "").strip()
    password = (form.get("password") or "").strip()
    with routes_module.biz.entry(domain="转发桥", action="测试登录", group_title="转发桥 测试登录", username=username):
        routes_module.biz.step(f"▶️ 解析登录表单：读取 {client_name} 提交的用户名/密码。失败将返回 422。", i=1, total=4, username=username)
        routes_module.log(f"📩 {client_name} 登录: username={username}")
        base = routes_module.get_mediahelp_base()
        if not base:
            routes_module.biz.fail(
                f"❌ {client_name} 测试登录失败：未配置 MEDIAHELP_BASE，无法连接 MediaHelp。请配置 MEDIAHELP_BASE 后重试。",
                code="MEDIAHELP_BASE_MISSING",
            )
            routes_module.log("⚠️ MEDIAHELP_BASE missing (forward-bridge enabled)")
            raise HTTPException(
                status_code=503,
                detail="MEDIAHELP_BASE is not set (forward-bridge enabled)",
            )

        if not username or not password:
            routes_module.biz.warn(
                f"⚠️ {client_name} 测试登录已拒绝：用户名或密码为空。请在客户端配置页填写完整账号信息后重试。",
                code="USERNAME_OR_PASSWORD_EMPTY",
            )
            return JSONResponse(
                routes_module._resp(False, "username or password empty", code="USERNAME_OR_PASSWORD_EMPTY"),
                status_code=422,
            )

        attempt = admit_login_attempt(request)
        if attempt.rejected is not None:
            return attempt.rejected

        routes_module.biz.step(
            "▶️ 调用 MediaHelp 登录：向 MediaHelp 发起登录请求，用户名是绑定的账号才缓存 token。密码错或用户名不对返回 401，连不上返回 502。",
            i=2,
            total=4,
            username=username,
        )
        rejected = await _login_with_mediahelp(
            routes_module, attempt=attempt, client_name=client_name, username=username, password=password, origin=origin, bound_username=bound_username
        )
        if rejected is not None:
            return rejected

        get_login_guard().reset(attempt.key)
        routes_module.biz.ok(
            f"✅ {client_name} 测试登录成功：已通过 MediaHelp 登录并更新 token（用户名=%s）。无需操作。",
            username,
            username=username,
        )
        if notify_success:
            try:
                await routes_module.notify_mediahelp("mediahelp_login_success", {"username": username, **origin})
            except (ValueError, TypeError, KeyError, RuntimeError) as e:
                routes_module.biz.warn(
                    "⚠️ 登录成功通知发送失败：无法通知 MediaHelp（%s）。建议检查通知配置/网络连通性。",
                    type(e).__name__,
                    reason=type(e).__name__,
                )

        routes_module.biz.step("▶️ 持久化 token：将 MediaHelp token 写入 .env 供其它模块复用。失败不影响本次登录。", i=3, total=4)
        try:
            persisted = await routes_module.asyncio.to_thread(routes_module.persist_mediahelp_token_to_env, source="forward_test_login")
            if persisted:
                routes_module.biz.ok("✅ token 已持久化：MediaHelp token 已同步写入 .env 并热更新配置。无需操作。")
            else:
                routes_module.biz.warn(
                    "⚠️ token 持久化失败：无法写入 .env。建议检查 /data/.env 权限、磁盘可写性或 token 内容是否为空。",
                    err="persist_mediahelp_token_to_env returned false",
                )
        except Exception as e:
            routes_module.biz.warn(
                "⚠️ token 持久化失败：无法写入 .env（%s）。建议检查 /data/.env 权限与磁盘可写性。",
                f"{type(e).__name__}: {e}",
                err=f"{type(e).__name__}: {e}",
            )
            routes_module.biz.warn_once(
                "Forward：persist mediahelp token to env 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                exc=e,
            )

        await _refresh_sub_cache_after_login(routes_module)

        return JSONResponse(
            {
                "access_token": "forward-mediahelp-bridge",
                "token_type": "bearer",
                "ok": True,
                "msg": "ok",
                "data": {},
            },
            status_code=200,
        )


@auth_router.post(
    "/api/v1/login/access-token",
    dependencies=[Depends(ensure_enabled), Depends(verify_forward_token)],
)
async def login_access_token(request: Request):
    return await _routes_module().handle_login_access_token(request)

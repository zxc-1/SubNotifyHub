"""Admin routes: authentication (login/password).

Thin presentation layer:
- parse request payload
- manage session cookies/flags
- delegate business rules to services.admin_auth.AdminAuthUsecase
"""

from __future__ import annotations

from collections.abc import Callable

from api.responses import error_response
from core.admin_auth import ADMIN_SESSION_VERSION_SESSION_KEY
from core.exceptions.base import ConfigurationError
from core.logging import get_trace_id
from core.login_rate_limit import MAX_FAILURES, WINDOW_SEC, LoginRateLimiter, retry_after_minutes
from core.webhook_security import get_remote_ip
from services.admin_auth import get_admin_auth_usecase

from . import routes_base as _routes_base

router = _routes_base.APIRouter()

HTTPException = _routes_base.HTTPException
Request = _routes_base.Request
Depends = _routes_base.Depends

logger = _routes_base.logger
log_run = _routes_base.log_run
log_ok = _routes_base.log_ok
get_admin_user = _routes_base.get_admin_user


async def _read_mapping_or_form(request: Request):
    try:
        data = await request.json()
    except ValueError:
        return dict(await request.form())
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="JSON_OBJECT_REQUIRED")
    return data


# 管理后台登录单独一个限流实例：Forward/Rex 测试登录失败不会锁住后台登录，反过来也一样。
_login_limiter = LoginRateLimiter()


def get_admin_login_limiter() -> LoginRateLimiter:
    return _login_limiter


def reset_admin_login_limiter(*, clock: Callable[[], float] | None = None) -> LoginRateLimiter:
    """换一个全新的限流器（测试用）；clock 为空时用 time.monotonic。"""
    global _login_limiter
    _login_limiter = LoginRateLimiter(clock) if clock is not None else LoginRateLimiter()
    return _login_limiter


def _rate_limited_response(retry_after: int):
    response = error_response(
        code="LOGIN_RATE_LIMITED",
        message=f"登录失败次数过多，请 {retry_after_minutes(retry_after)} 分钟后再试。",
        trace_id=get_trace_id() or None,
        status_code=429,
    )
    response.headers["Retry-After"] = str(retry_after)
    return response


def _credentials_file_broken_response(exc: ConfigurationError):
    # 凭据文件路径只写日志，不回给未登录的请求方
    logger.fail(
        "❌ 管理后台登录没完成：管理员凭据文件（ADMIN_PASSWORD_FILE）读不了或已损坏，这次不算登录失败、不计入限流。"
        "建议：检查文件是否存在、进程有没有读权限、JSON 是否完整、password_hash 是否被改过；"
        "确认没法修复时可以删掉这个文件后重启，会按 ADMIN_INITIAL_PASSWORD 重新生成管理员账号。",
        错误=str(exc),
        trace_id=get_trace_id(),
    )
    return error_response(
        code="ADMIN_CREDENTIALS_INVALID",
        message="管理员凭据文件（ADMIN_PASSWORD_FILE）读不了或已损坏，这次不算登录失败。请管理员按服务端日志修复这个文件后再登录。",
        trace_id=get_trace_id() or None,
        status_code=500,
    )


def _warn_if_locked(key: str) -> None:
    retry = get_admin_login_limiter().retry_after(key)
    if not retry:
        return
    logger.warn(
        f"⚠️ 管理后台登录已暂停：同一来源 IP {int(WINDOW_SEC // 60)} 分钟内失败 {MAX_FAILURES} 次，之后 {retry} 秒内的登录都会返回 429。"
        "建议：确认是否有人在猜密码；如果服务在反向代理后面，在配置页 Webhook 面板打开「部署在反向代理后面」并填写「可信代理 IP」"
        "（WEBHOOK_TRUSTED_PROXY_IPS），否则所有请求都按代理的 IP 计数，一个人输错会锁住所有人。",
        来源IP=key,
        retry_after=retry,
    )


@router.post("/admin/login")
async def admin_login(request: Request):
    log_run(logger, "▶️ 管理后台：尝试登录")
    data = await _read_mapping_or_form(request)

    username = (data.get("username") or "").strip()
    password = (data.get("password") or "").strip()
    # 空字段在限流之前就拒绝，不算一次失败。
    if not username or not password:
        raise HTTPException(status_code=400, detail="username and password required")

    key = get_remote_ip(request)
    limiter = get_admin_login_limiter()
    retry = limiter.retry_after(key)
    if retry:
        return _rate_limited_response(retry)
    # 先记一次失败再校验，成功后清零。检查和占位之间没有 await，同一来源并发猜密码最多 MAX_FAILURES 个能校验到。
    stamp = limiter.record_failure(key)

    uc = get_admin_auth_usecase()
    try:
        res = await uc.login(username=username, password=password)
    except ValueError as e:
        limiter.release(key, stamp)
        raise HTTPException(status_code=400, detail=str(e)) from e
    except ConfigurationError as e:
        # 凭据文件读不了 / 损坏是服务端的问题，不算用户输错
        limiter.release(key, stamp)
        return _credentials_file_broken_response(e)
    except RuntimeError:
        # 凭据没初始化或写不进去是服务端的问题，不算用户输错。
        limiter.release(key, stamp)
        raise HTTPException(status_code=500, detail="admin credentials not initialized") from None

    if not res.ok:
        _warn_if_locked(key)
        raise HTTPException(status_code=401, detail="invalid credentials")

    limiter.reset(key)
    request.session["admin_logged_in"] = username
    request.session["must_change_password"] = bool(res.must_change_password)
    request.session[ADMIN_SESSION_VERSION_SESSION_KEY] = res.session_version
    log_ok(logger, "✅ 管理后台：登录成功")
    return {"ok": True, "must_change_password": bool(res.must_change_password)}


@router.post("/admin/reset-password")
async def admin_reset_password(request: Request, user: str = Depends(get_admin_user)):
    log_run(logger, "▶️ 管理后台：重置密码")
    uc = get_admin_auth_usecase()
    reset = await uc.reset_password()

    # Keep current session in sync with the persisted record.
    try:
        request.session["must_change_password"] = True
        request.session[ADMIN_SESSION_VERSION_SESSION_KEY] = reset.session_version
    except Exception as e:
        logger.warn_once(
            "管理后台：密码已重置，但当前会话同步失败；请重新登录以获取新会话版本。",
            reason=type(e).__name__,
            exc=e,
        )
        try:
            request.session.clear()
        except Exception as clear_error:
            logger.warn_once(
                "管理后台：清理重置密码后的失效会话失败（已忽略）。",
                reason=type(clear_error).__name__,
                exc=clear_error,
            )
        log_ok(logger, "✅ 管理后台：密码已重置（当前会话同步失败，需重新登录）")
        return {
            "ok": True,
            "new_password": reset.new_password,
            "session_synced": False,
            "reauth_required": True,
        }

    log_ok(logger, "✅ 管理后台：密码已重置")
    return {"ok": True, "new_password": reset.new_password}


@router.post("/admin/change-password")
async def admin_change_password(request: Request, user: str = Depends(get_admin_user)):
    """Change admin password.

    - Normal changes require current_password verification.
    - First-login forced change allows omitting current_password (session flag).
    """
    log_run(logger, "▶️ 管理后台：修改密码")
    data = await _read_mapping_or_form(request)

    new_password = (data.get("new_password") or "").strip()
    current_password = (data.get("current_password") or "").strip()

    must_change = _routes_base.session_bool(request.session.get("must_change_password", False))

    uc = get_admin_auth_usecase()
    try:
        session_version = await uc.change_password(
            new_password=new_password,
            current_password=current_password,
            allow_skip_current=must_change,
        )
    except ValueError as e:
        detail = str(e)
        if detail == "NEW_PASSWORD_TOO_SHORT":
            raise HTTPException(status_code=400, detail=detail) from e
        if detail == "CURRENT_PASSWORD_REQUIRED":
            raise HTTPException(status_code=400, detail=detail) from e
        raise HTTPException(status_code=400, detail="BAD_REQUEST") from e
    except PermissionError as e:
        raise HTTPException(status_code=401, detail=str(e)) from e
    except RuntimeError:
        raise HTTPException(status_code=500, detail="admin credentials not initialized") from None

    try:
        request.session["must_change_password"] = False
        request.session[ADMIN_SESSION_VERSION_SESSION_KEY] = session_version
    except Exception as e:
        logger.warn_once(
            "管理后台：密码已修改，但当前会话同步失败；请重新登录以获取新会话版本。",
            reason=type(e).__name__,
            exc_info=True,
        )
        log_ok(logger, "✅ 管理后台：密码修改成功（当前会话同步失败，需重新登录）")
        return {"ok": True, "session_synced": False, "reauth_required": True}
    log_ok(logger, "✅ 管理后台：密码修改成功")
    return {"ok": True}


__all__ = ["router"]

"""Admin routes: authentication (login/password).

Thin presentation layer:
- parse request payload
- manage session cookies/flags
- delegate business rules to services.admin_auth.AdminAuthUsecase
"""

from __future__ import annotations

from core.admin_auth import ADMIN_SESSION_VERSION_SESSION_KEY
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


@router.post("/admin/login")
async def admin_login(request: Request):
    log_run(logger, "▶️ 管理后台：尝试登录")
    data = await _read_mapping_or_form(request)

    username = (data.get("username") or "").strip()
    password = (data.get("password") or "").strip()

    uc = get_admin_auth_usecase()
    try:
        res = await uc.login(username=username, password=password)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError:
        raise HTTPException(status_code=500, detail="admin credentials not initialized") from None

    if not res.ok:
        raise HTTPException(status_code=401, detail="invalid credentials")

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

"""Admin routes: authentication (login/password).

Thin presentation layer:
- parse request payload
- manage session cookies/flags
- delegate business rules to services.admin_auth.AdminAuthUsecase
"""

from __future__ import annotations

from typing import Any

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


async def _read_mapping_or_form(request: Request) -> dict[str, Any]:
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
    log_ok(logger, "✅ 管理后台：登录成功")
    return {"ok": True, "must_change_password": bool(res.must_change_password)}


@router.post("/admin/reset-password")
async def admin_reset_password(request: Request, user: str = Depends(get_admin_user)):
    log_run(logger, "▶️ 管理后台：重置密码")
    uc = get_admin_auth_usecase()
    new_password = await uc.reset_password()

    # Keep current session in sync with the persisted record.
    try:
        request.session["must_change_password"] = True
    except Exception as e:
        logger.warn_once("管理后台：更新会话“必须改密”标记失败（已忽略）。", exc=e)

    log_ok(logger, "✅ 管理后台：密码已重置")
    return {"ok": True, "new_password": new_password}


@router.post("/admin/change-password")
async def admin_change_password(request: Request, user: str = Depends(get_admin_user)):
    """Change admin password.

    - Normal changes require current_password verification.
    - First-login forced change allows omitting current_password (session flag).
    """
    log_run(logger, "▶️ 管理后台：修改密码")
    try:
        data = await request.json()
    except ValueError:
        data = dict(await request.form())

    new_password = (data.get("new_password") or "").strip()
    current_password = (data.get("current_password") or "").strip()

    must_change = bool(request.session.get("must_change_password", False))

    uc = get_admin_auth_usecase()
    try:
        await uc.change_password(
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

    request.session["must_change_password"] = False
    log_ok(logger, "✅ 管理后台：密码修改成功")
    return {"ok": True}


__all__ = ["router"]

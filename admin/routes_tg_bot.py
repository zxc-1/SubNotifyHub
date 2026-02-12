from __future__ import annotations

from typing import Any, Dict

"""Admin routes: TG Bot settings form (thin routes)."""

from . import routes_base as _routes_base

Depends = _routes_base.Depends
JSONResponse = _routes_base.JSONResponse
Request = _routes_base.Request
get_admin_user = _routes_base.get_admin_user

router = _routes_base.APIRouter()

from services.tgbot import usecases as tgbot_uc


@router.post("/admin/tg-bot-settings")
async def save_tg_bot_settings(request: Request, user: str = Depends(get_admin_user)):
    return await tgbot_uc.save_settings(request)


@router.get("/admin/tgbot/config.json", response_class=JSONResponse)
async def admin_tgbot_config(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await tgbot_uc.config_json(request)


@router.get("/admin/tgbot/info.json", response_class=JSONResponse)
async def admin_tgbot_info(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await tgbot_uc.info_json(request)

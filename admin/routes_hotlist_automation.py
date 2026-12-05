"""Admin routes: hotlist automation policy (round cap, Emby presence), TMDB blacklist and round history."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from douban_hotlist import automation, store_automation_ops

from .routes_base import get_admin_user


def _require_switch_on() -> None:
    """热榜自动化（HOTLIST_AUTOMATION_ENABLED）没打开时，这组接口不存在。"""
    if not automation.enabled():
        raise HTTPException(status_code=404, detail="热榜自动化没有打开（HOTLIST_AUTOMATION_ENABLED）")


router = APIRouter(prefix="/admin/api/hotlist/automation", dependencies=[Depends(get_admin_user)])
# 先认管理员再看开关：没登录的照样是 401，不会从 404 看出开关开没开
router.dependencies.append(Depends(_require_switch_on))


class HotlistAutomationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_create_per_round: int = Field(0, ge=0, le=1000, description="Automatic creations per polling round; 0 means unlimited")
    skip_existing_emby: bool = Field(False, description="Skip titles the integration-configured Emby already has")


class HotlistBlacklistEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_type: Literal["movie", "tv"]
    tmdb_id: int = Field(gt=0)
    title: str = Field("", max_length=512)


@router.get("")
async def get_automation() -> dict[str, Any]:
    settings = await asyncio.to_thread(automation.load_settings)
    blacklist = await asyncio.to_thread(store_automation_ops.list_blacklist)
    return {"settings": settings, "blacklist_total": len(blacklist)}


@router.put("")
async def save_automation(body: HotlistAutomationSettings) -> dict[str, Any]:
    try:
        settings = await asyncio.to_thread(automation.save_settings, body.model_dump())
    except automation.AutomationSettingsError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=503, detail="热榜自动订阅设置保存失败，请检查数据目录是否可写") from exc
    return {"settings": settings}


@router.get("/blacklist")
async def list_blacklist() -> dict[str, Any]:
    return {"items": await asyncio.to_thread(store_automation_ops.list_blacklist)}


@router.post("/blacklist", status_code=201)
async def add_blacklist(body: HotlistBlacklistEntry) -> dict[str, Any]:
    return await asyncio.to_thread(store_automation_ops.add_blacklist, media_type=body.media_type, tmdb_id=body.tmdb_id, title=body.title)


@router.delete("/blacklist/{media_type}/{tmdb_id}")
async def remove_blacklist(media_type: Literal["movie", "tv"], tmdb_id: Annotated[int, Field(gt=0)]) -> dict[str, Any]:
    removed = await asyncio.to_thread(store_automation_ops.remove_blacklist, media_type=media_type, tmdb_id=tmdb_id)
    if not removed:
        raise HTTPException(status_code=404, detail="黑名单里没有这个条目")
    return {"media_type": media_type, "tmdb_id": tmdb_id, "removed": True}


@router.get("/runs")
async def list_runs(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    list_key: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
) -> dict[str, Any]:
    return await asyncio.to_thread(store_automation_ops.list_runs, limit=limit, offset=offset, list_key=list_key)

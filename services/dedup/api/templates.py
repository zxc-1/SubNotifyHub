# -*- coding: utf-8 -*-
"""Rule template API endpoints.

Endpoints:
- GET /templates - Get all rule templates
- GET /templates/{name} - Get template detail
- POST /templates - Create a custom template
- DELETE /templates/{name} - Delete a custom template
- PUT /templates/active - Set active template
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from services.dedup.stores.template_store import TemplateStoreError

from ._schemas import (
    CreateTemplateResponse,
    DeleteTemplateResponse,
    GetTemplateDetailResponse,
    GetTemplatesResponse,
    SetActiveTemplateResponse,
)
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["templates"])


@router.get("/templates", response_class=JSONResponse, response_model=GetTemplatesResponse)
async def get_templates(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get all rule templates."""
    log_fetch(logger, "获取所有规则模板")

    from services.dedup import get_template_store

    store = get_template_store()
    templates = store.get_all_templates()
    active_name = store.get_active_template_name()

    templates_data = []
    for t in templates:
        templates_data.append(
            {
                "name": t.name,
                "display_name": t.display_name,
                "description": t.description,
                "is_builtin": t.is_builtin,
                "is_active": t.name == active_name,
            }
        )

    return _success_response(
        {
            "templates": templates_data,
            "active_template": active_name,
            "total_count": len(templates_data),
        }
    )


@router.get("/templates/{name}", response_class=JSONResponse, response_model=GetTemplateDetailResponse)
async def get_template_detail(
    request: Request,
    name: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get template detail."""
    log_fetch(logger, f"获取规则模板详情 - name={name}")

    from services.dedup import get_template_store

    store = get_template_store()
    template = store.get_template(name)

    if template is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.templates.not_found", f"模板 {name} 不存在"))

    return _success_response(
        {
            "name": template.name,
            "display_name": template.display_name,
            "description": template.description,
            "is_builtin": template.is_builtin,
            "normal_weights": template.normal_weights.to_dict(),
            "adult_weights": template.adult_weights.to_dict(),
        }
    )


@router.post("/templates", response_class=JSONResponse, response_model=CreateTemplateResponse)
async def create_template(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Create a custom template."""
    log_fetch(logger, "创建自定义模板")

    body = await _json_object_or_error(request)

    from services.dedup import AdultScoringWeights, NormalScoringWeights, RuleTemplate, get_template_store

    store = get_template_store()

    normal_data = body.get("normal_weights", {})
    adult_data = body.get("adult_weights", {})

    template = RuleTemplate(
        name=body.get("name", ""),
        display_name=body.get("display_name", ""),
        description=body.get("description", ""),
        is_builtin=False,
        normal_weights=NormalScoringWeights(
            resolution=normal_data.get("resolution", 30),
            codec=normal_data.get("codec", 20),
            source=normal_data.get("source", 20),
            hdr=normal_data.get("hdr", 10),
            audio=normal_data.get("audio", 10),
            release_group=normal_data.get("release_group", 10),
        ),
        adult_weights=AdultScoringWeights(
            subtitle=adult_data.get("subtitle", 25),
            mosaic=adult_data.get("mosaic", 20),
            resolution=adult_data.get("resolution", 20),
            source=adult_data.get("source", 15),
            studio=adult_data.get("studio", 10),
            special_tags=adult_data.get("special_tags", 10),
        ),
    )

    try:
        created = store.create_template(template)
    except TemplateStoreError as exc:
        return JSONResponse(status_code=409, content=_error_response("dedup.templates.conflict", str(exc)))

    return _success_response(
        {
            "name": created.name,
            "display_name": created.display_name,
            "message": "模板已创建",
        }
    )


@router.delete("/templates/{name}", response_class=JSONResponse, response_model=DeleteTemplateResponse)
async def delete_template(
    request: Request,
    name: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Delete a custom template."""
    log_fetch(logger, f"删除自定义模板 - name={name}")

    from services.dedup import get_template_store

    store = get_template_store()

    if store.is_builtin(name):
        return JSONResponse(status_code=400, content=_error_response("dedup.templates.cannot_delete_builtin", "内置模板不可删除"))

    try:
        success = store.delete_template(name)
    except TemplateStoreError as exc:
        return JSONResponse(status_code=400, content=_error_response("dedup.templates.cannot_delete_builtin", str(exc)))

    if not success:
        return JSONResponse(status_code=404, content=_error_response("dedup.templates.not_found", f"模板 {name} 不存在"))

    return _success_response(
        {
            "name": name,
            "deleted": True,
            "message": "模板已删除",
        }
    )


@router.put("/templates/active", response_class=JSONResponse, response_model=SetActiveTemplateResponse)
async def set_active_template(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Set active template."""
    log_fetch(logger, "设置当前模板")

    body = await _json_object_or_error(request)
    name = body.get("name")

    if not name:
        return JSONResponse(status_code=400, content=_error_response("dedup.templates.missing_name", "缺少模板名称"))

    from services.dedup import get_template_store

    store = get_template_store()
    try:
        template = store.set_active_template(name)
    except TemplateStoreError as exc:
        return JSONResponse(status_code=404, content=_error_response("dedup.templates.not_found", str(exc)))

    return _success_response(
        {
            "name": template.name,
            "display_name": template.display_name,
            "message": f"已切换到模板: {template.display_name}",
        }
    )

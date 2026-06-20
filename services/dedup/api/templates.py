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

from ._schemas import (
    CreateTemplateResponse,
    DeleteTemplateResponse,
    GetTemplateDetailResponse,
    GetTemplatesResponse,
    SetActiveTemplateResponse,
)
from .base import _error_response, _json_object_or_error, _success_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["templates"])


def _weight_value(data: dict[str, Any], key: str, default: int) -> int:
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(key)
    return value


def _templates_load_failed_response() -> JSONResponse:
    return JSONResponse(status_code=500, content=_error_response("dedup.templates.load_failed", "模板读取失败，请检查模板存储状态"))


@router.get("/templates", response_class=JSONResponse, response_model=GetTemplatesResponse)
async def get_templates(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any] | JSONResponse:
    """Get all rule templates."""
    log_fetch(logger, "获取所有规则模板")

    from services.dedup import get_template_store
    from services.dedup.stores import TemplateStoreError

    store = get_template_store()
    try:
        templates = store.get_all_templates()
        active_name = store.get_active_template().name
    except TemplateStoreError:
        return _templates_load_failed_response()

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
    from services.dedup.stores import TemplateStoreError

    store = get_template_store()
    try:
        template = store.get_template(name)
    except TemplateStoreError:
        return _templates_load_failed_response()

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

    raw_name = body.get("name", "")
    if not isinstance(raw_name, str) or not raw_name.strip():
        return JSONResponse(status_code=400, content=_error_response("dedup.templates.invalid_name", "模板名称不能为空"))
    name = raw_name.strip()
    display_name = body.get("display_name", "")
    description = body.get("description", "")
    if not isinstance(display_name, str) or not isinstance(description, str):
        return JSONResponse(status_code=400, content=_error_response("dedup.templates.invalid_text", "模板文本字段必须是字符串"))

    from services.dedup import AdultScoringWeights, NormalScoringWeights, RuleTemplate, get_template_store
    from services.dedup.stores import TemplateStoreError

    normal_data = body.get("normal_weights", {})
    adult_data = body.get("adult_weights", {})
    if not isinstance(normal_data, dict) or not isinstance(adult_data, dict):
        return JSONResponse(status_code=400, content=_error_response("dedup.templates.invalid_weights", "模板权重必须是对象"))
    try:
        normal_weights = NormalScoringWeights(
            resolution=_weight_value(normal_data, "resolution", 30),
            codec=_weight_value(normal_data, "codec", 20),
            source=_weight_value(normal_data, "source", 20),
            hdr=_weight_value(normal_data, "hdr", 10),
            audio=_weight_value(normal_data, "audio", 10),
            release_group=_weight_value(normal_data, "release_group", 10),
        )
        adult_weights = AdultScoringWeights(
            subtitle=_weight_value(adult_data, "subtitle", 25),
            mosaic=_weight_value(adult_data, "mosaic", 20),
            resolution=_weight_value(adult_data, "resolution", 20),
            source=_weight_value(adult_data, "source", 15),
            studio=_weight_value(adult_data, "studio", 10),
            special_tags=_weight_value(adult_data, "special_tags", 10),
        )
    except ValueError:
        return JSONResponse(status_code=400, content=_error_response("dedup.templates.invalid_weights", "模板权重必须是整数"))

    template = RuleTemplate(
        name=name,
        display_name=display_name,
        description=description,
        is_builtin=False,
        normal_weights=normal_weights,
        adult_weights=adult_weights,
    )

    store = get_template_store()
    try:
        created = store.create_template(template)
    except TemplateStoreError as exc:
        error_text = str(exc)
        error_lower = error_text.lower()
        if "builtin" in error_lower and name == "default":
            return JSONResponse(status_code=400, content=_error_response("dedup.templates.cannot_override_builtin", error_text or "不能覆盖内置模板"))
        if "already exists" in error_lower or "builtin" in error_lower:
            return JSONResponse(
                status_code=409,
                content=_error_response("dedup.templates.conflict", error_text or f"模板 {name} 已存在或与内置模板冲突"),
            )
        return JSONResponse(status_code=500, content=_error_response("dedup.templates.persist_failed", "模板保存失败，请检查模板存储状态"))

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
    from services.dedup.stores import TemplateStoreError

    store = get_template_store()

    if store.is_builtin(name):
        return JSONResponse(status_code=400, content=_error_response("dedup.templates.cannot_delete_builtin", "内置模板不可删除"))

    try:
        success = store.delete_template(name)
    except TemplateStoreError as exc:
        if "builtin" in str(exc).lower():
            return JSONResponse(
                status_code=400,
                content=_error_response("dedup.templates.cannot_delete_builtin", str(exc) or f"内置模板 {name} 不可删除"),
            )
        return JSONResponse(status_code=500, content=_error_response("dedup.templates.persist_failed", "模板保存失败，请检查模板存储状态"))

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
    raw_name = body.get("name")

    if not isinstance(raw_name, str) or not raw_name.strip():
        return JSONResponse(status_code=400, content=_error_response("dedup.templates.missing_name", "缺少模板名称"))
    name = raw_name.strip()

    from services.dedup import get_template_store
    from services.dedup.stores import TemplateStoreError

    store = get_template_store()
    try:
        template = store.set_active_template(name)
    except TemplateStoreError as exc:
        if "not found" in str(exc).lower():
            return JSONResponse(status_code=404, content=_error_response("dedup.templates.not_found", f"模板 {name} 不存在"))
        return JSONResponse(status_code=500, content=_error_response("dedup.templates.persist_failed", "模板保存失败，请检查模板存储状态"))

    return _success_response(
        {
            "name": template.name,
            "display_name": template.display_name,
            "message": f"已切换到模板: {template.display_name}",
        }
    )

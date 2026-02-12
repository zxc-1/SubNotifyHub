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

from .base import logger, log_fetch, get_admin_user, _success_response, _error_response

router = APIRouter(tags=["templates"])


@router.get("/templates", response_class=JSONResponse)
async def get_templates(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get all rule templates."""
    log_fetch(logger, "获取所有规则模板")
    
    try:
        from services.dedup import get_template_store
        
        store = get_template_store()
        templates = store.get_all_templates()
        active_name = store.get_active_template_name()
        
        templates_data = []
        for t in templates:
            templates_data.append({
                "name": t.name,
                "display_name": t.display_name,
                "description": t.description,
                "is_builtin": t.is_builtin,
                "is_active": t.name == active_name,
            })
        
        return _success_response({
            "templates": templates_data,
            "active_template": active_name,
            "total_count": len(templates_data),
        })
        
    except Exception as e:
        logger.fail(f"获取规则模板失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("GET_TEMPLATES_FAILED", str(e))
        )


@router.get("/templates/{name}", response_class=JSONResponse)
async def get_template_detail(
    request: Request,
    name: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Get template detail."""
    log_fetch(logger, f"获取规则模板详情 - name={name}")
    
    try:
        from services.dedup import get_template_store
        
        store = get_template_store()
        template = store.get_template(name)
        
        if template is None:
            return JSONResponse(
                status_code=404,
                content=_error_response("TEMPLATE_NOT_FOUND", f"模板 {name} 不存在")
            )
        
        return _success_response({
            "name": template.name,
            "display_name": template.display_name,
            "description": template.description,
            "is_builtin": template.is_builtin,
            "normal_weights": template.normal_weights.to_dict(),
            "adult_weights": template.adult_weights.to_dict(),
        })
        
    except Exception as e:
        logger.fail(f"获取规则模板详情失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("GET_TEMPLATE_DETAIL_FAILED", str(e))
        )


@router.post("/templates", response_class=JSONResponse)
async def create_template(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Create a custom template."""
    log_fetch(logger, "创建自定义模板")
    
    try:
        body = await request.json()
        
        from services.dedup import get_template_store, RuleTemplate
        from services.dedup import NormalScoringWeights, AdultScoringWeights
        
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
        
        created = store.create_template(template)
        
        return _success_response({
            "name": created.name,
            "display_name": created.display_name,
            "message": "模板已创建",
        })
        
    except Exception as e:
        logger.fail(f"创建自定义模板失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("CREATE_TEMPLATE_FAILED", str(e))
        )


@router.delete("/templates/{name}", response_class=JSONResponse)
async def delete_template(
    request: Request,
    name: str,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Delete a custom template."""
    log_fetch(logger, f"删除自定义模板 - name={name}")
    
    try:
        from services.dedup import get_template_store
        
        store = get_template_store()
        
        if store.is_builtin(name):
            return JSONResponse(
                status_code=400,
                content=_error_response("CANNOT_DELETE_BUILTIN", "内置模板不可删除")
            )
        
        success = store.delete_template(name)
        
        if not success:
            return JSONResponse(
                status_code=404,
                content=_error_response("TEMPLATE_NOT_FOUND", f"模板 {name} 不存在")
            )
        
        return _success_response({
            "name": name,
            "deleted": True,
            "message": "模板已删除",
        })
        
    except Exception as e:
        logger.fail(f"删除自定义模板失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("DELETE_TEMPLATE_FAILED", str(e))
        )


@router.put("/templates/active", response_class=JSONResponse)
async def set_active_template(
    request: Request,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Set active template."""
    log_fetch(logger, "设置当前模板")
    
    try:
        body = await request.json()
        name = body.get("name")
        
        if not name:
            return JSONResponse(
                status_code=400,
                content=_error_response("MISSING_NAME", "缺少模板名称")
            )
        
        from services.dedup import get_template_store
        
        store = get_template_store()
        template = store.set_active_template(name)
        
        return _success_response({
            "name": template.name,
            "display_name": template.display_name,
            "message": f"已切换到模板: {template.display_name}",
        })
        
    except Exception as e:
        logger.fail(f"设置当前模板失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("SET_ACTIVE_TEMPLATE_FAILED", str(e))
        )

# -*- coding: utf-8 -*-
"""Batch operations API endpoints.

NOTE: The legacy batch ops service is not fully implemented in this repo.
Expose endpoints, but return a clear 501 response instead of importing
non-existent symbols at runtime.

This avoids "fake success" and prevents ImportError during startup.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from .base import _error_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["batch"])


@router.post("/clean/batch", response_class=JSONResponse)
async def batch_clean_files(
    request: Request,
    user: str = Depends(get_admin_user),
) -> JSONResponse:
    log_fetch(logger, "批量清理文件")
    return JSONResponse(
        status_code=501,
        content=_error_response(
            "dedup.batch.not_implemented",
            "批量清理暂未实现（已禁用以避免误导/启动异常）。",
        ),
    )


@router.post("/select/preview", response_class=JSONResponse)
async def batch_select_preview(
    request: Request,
    user: str = Depends(get_admin_user),
) -> JSONResponse:
    log_fetch(logger, "批量选择预览")
    return JSONResponse(
        status_code=501,
        content=_error_response(
            "dedup.batch.not_implemented",
            "批量选择预览暂未实现（已禁用以避免误导/启动异常）。",
        ),
    )

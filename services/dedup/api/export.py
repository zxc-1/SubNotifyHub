# -*- coding: utf-8 -*-
"""Export API endpoints.

Endpoints:
- GET /export/csv - Export duplicate files list as CSV
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, Response

from core.http.content_disposition import attachment_headers

from .base import _error_response, get_admin_user, log_fetch, logger

router = APIRouter(tags=["export"])


def _export_load_failed_response() -> JSONResponse:
    return JSONResponse(status_code=500, content=_error_response("dedup.export.load_failed", "导出扫描结果读取失败，请检查扫描结果存储状态"))


def _export_failed_response() -> JSONResponse:
    return JSONResponse(status_code=500, content=_error_response("dedup.export.export_failed", "导出 CSV 失败，请检查扫描结果内容"))


@router.get("/export/csv")
async def export_duplicates_csv(
    request: Request,
    task_id: Optional[str] = Query(None, description="Task ID to export from"),
    include_recommended: bool = Query(False, description="Include recommended files"),
    use_chinese_headers: bool = Query(True, description="Use Chinese column headers"),
    user: str = Depends(get_admin_user),
):
    """Export duplicate files list as CSV (UTF-8 with BOM).

    Returns a downloadable CSV file with UTF-8 BOM encoding for Excel compatibility.

    Requirements: 26.1, 26.2, 26.4
    """
    log_fetch(logger, f"导出重复文件列表 CSV - task_id={task_id}")

    if task_id is not None and not task_id.strip():
        return JSONResponse(status_code=400, content=_error_response("dedup.clean.invalid_task_id", "task_id 不能为空"))
    normalized_task_id = task_id.strip() if task_id is not None else None

    from services.dedup import get_media_scanner
    from services.dedup.utils import export_to_csv

    scanner = get_media_scanner()
    try:
        groups = await scanner.get_duplicate_groups(normalized_task_id)
    except Exception:
        return _export_load_failed_response()

    if groups is None:
        return JSONResponse(status_code=404, content=_error_response("dedup.export.no_scan_result", "没有扫描结果"))

    # 导出为 CSV
    try:
        csv_content = export_to_csv(
            groups,
            include_recommended=include_recommended,
            with_bom=True,
            use_chinese_headers=use_chinese_headers,
        )
    except Exception:
        return _export_failed_response()

    # 生成文件名
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"duplicates_{timestamp}.csv"

    headers = attachment_headers(filename)
    headers.update({"Cache-Control": "no-store", "Pragma": "no-cache"})

    return Response(
        content=csv_content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers=headers,
    )

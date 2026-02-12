# -*- coding: utf-8 -*-
"""Export API endpoints.

Endpoints:
- GET /export/csv - Export duplicate files list as CSV
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request, Query
from fastapi.responses import JSONResponse, Response

from core.http.content_disposition import attachment_headers

from .base import logger, log_fetch, get_admin_user, _success_response, _error_response

router = APIRouter(tags=["export"])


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
    
    try:
        from services.dedup import get_media_scanner
        from services.dedup.utils import export_to_csv
        
        scanner = get_media_scanner()
        groups = await scanner.get_duplicate_groups(task_id)
        
        if groups is None:
            return JSONResponse(
                status_code=404,
                content=_error_response("NO_SCAN_RESULT", "没有扫描结果")
            )
        
        # 导出为 CSV
        csv_content = export_to_csv(
            groups,
            include_recommended=include_recommended,
            with_bom=True,
            use_chinese_headers=use_chinese_headers,
        )

        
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
        
    except Exception as e:
        logger.fail(f"导出 CSV 失败: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=_error_response("EXPORT_CSV_FAILED", str(e))
        )

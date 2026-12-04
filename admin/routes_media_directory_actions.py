"""Authenticated preview and confirmation for bound cloud entries."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import ReceiptView
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from services.media_workflows.directory_action_models import ConfirmDirectoryPreview, DirectoryPreviewRequest, DirectoryPreviewView

router = APIRouter(prefix="/api/media/directory-actions", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]


@router.post("/preview", response_model=ApiResponse[ReceiptView], status_code=202)
async def preview(request: Request, body: DirectoryPreviewRequest, key: RequestKey, user: str = Depends(get_admin_user)):
    status, result = await get_ready_runtime(request).directory_actions.preview(request_context(request, user), key, body)
    return media_response(ReceiptView.model_validate(result), status)


@router.get("/{preview_job_id}", response_model=ApiResponse[DirectoryPreviewView])
async def get_preview(request: Request, preview_job_id: str, user: str = Depends(get_admin_user)):
    result = await get_ready_runtime(request).directory_actions.get_preview(request_context(request, user), preview_job_id)
    return media_response(DirectoryPreviewView.model_validate(result))


@router.post("/{preview_job_id}/confirm", response_model=ApiResponse[ReceiptView], status_code=202)
async def confirm(request: Request, preview_job_id: str, body: ConfirmDirectoryPreview, key: RequestKey, user: str = Depends(get_admin_user)):
    status, result = await get_ready_runtime(request).directory_actions.confirm(request_context(request, user), key, preview_job_id, body)
    return media_response(ReceiptView.model_validate(result), status)

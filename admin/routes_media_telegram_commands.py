"""Local administrator routes for scheduled outbound Telegram commands."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import ReceiptView, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from services.media_workflows.config import BotUsername
from services.media_workflows.telegram_command_models import CommandText, TaskName, TelegramCommandDefinition, TelegramCommandResolution

router = APIRouter(prefix="/api/media/telegram-command-tasks", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Limit = Annotated[int, Query(ge=1, le=200)]


class TelegramCommandPatch(Revision):
    name: TaskName | None = None
    bot_username: BotUsername | None = None
    command: CommandText | None = None
    cron: str | None = None
    timezone: str | None = None
    enabled: bool | None = None
    timeout: int | None = None
    retry_count: int | None = None
    retry_delay: int | None = None
    notify_enabled: bool | None = None


class TelegramCommandView(TelegramCommandDefinition):
    task_id: str
    revision: int
    archived: bool
    next_run_at: str | None


class CommandHistoryItem(BaseModel):
    job_id: str
    state: str
    command: str
    response_received: str | None
    error_code: str | None
    started_at: str | None
    finished_at: str | None
    duration_ms: int | None
    sent_message_id: int | None
    resolution: str | None


class CommandPage[T](BaseModel):
    items: list[T]
    total: int
    next_cursor: str | None


@router.get("", response_model=ApiResponse[CommandPage[TelegramCommandView]])
async def list_tasks(request: Request, limit: Limit = 50, cursor: str | None = None):
    return media_response(CommandPage[TelegramCommandView].model_validate(await get_ready_runtime(request).telegram_commands.list(limit, cursor)))


@router.post("", response_model=ApiResponse[TelegramCommandView], status_code=201)
async def create_task(request: Request, body: TelegramCommandDefinition, key: RequestKey, user: str = Depends(get_admin_user)):
    status, task = await get_ready_runtime(request).telegram_commands.create(request_context(request, user), key, body)
    return media_response(TelegramCommandView.model_validate(task), status)


@router.get("/{task_id}", response_model=ApiResponse[TelegramCommandView])
async def get_task(request: Request, task_id: str):
    return media_response(TelegramCommandView.model_validate(await get_ready_runtime(request).telegram_commands.get(task_id)))


@router.patch("/{task_id}", response_model=ApiResponse[TelegramCommandView])
async def patch_task(request: Request, task_id: str, body: TelegramCommandPatch, key: RequestKey, user: str = Depends(get_admin_user)):
    patch = body.model_dump(exclude={"expected_revision"}, exclude_unset=True)
    status, task = await get_ready_runtime(request).telegram_commands.update(request_context(request, user), key, task_id, body.expected_revision, patch)
    return media_response(TelegramCommandView.model_validate(task), status)


@router.post("/{task_id}/archive", response_model=ApiResponse[TelegramCommandView])
async def archive_task(request: Request, task_id: str, body: Revision, key: RequestKey, user: str = Depends(get_admin_user)):
    status, task = await get_ready_runtime(request).telegram_commands.update(
        request_context(request, user), key, task_id, body.expected_revision, {"enabled": False}, archive=True
    )
    return media_response(TelegramCommandView.model_validate(task), status)


@router.post("/{task_id}/runs", response_model=ApiResponse[ReceiptView], status_code=202)
async def run_task(request: Request, task_id: str, body: Revision, key: RequestKey, user: str = Depends(get_admin_user)):
    status, receipt = await get_ready_runtime(request).telegram_commands.run(request_context(request, user), key, task_id, body.expected_revision)
    return media_response(ReceiptView.model_validate(receipt), status)


@router.get("/{task_id}/history", response_model=ApiResponse[CommandPage[CommandHistoryItem]])
async def task_history(request: Request, task_id: str, limit: Limit = 50, cursor: str | None = None):
    page = await get_ready_runtime(request).telegram_commands.history(task_id, limit, cursor)
    return media_response(CommandPage[CommandHistoryItem].model_validate(page))


@router.post("/{task_id}/runs/{job_id}/resolve", response_model=ApiResponse[ReceiptView], status_code=202)
async def resolve_run(request: Request, task_id: str, job_id: str, body: TelegramCommandResolution, key: RequestKey, user: str = Depends(get_admin_user)):
    status, receipt = await get_ready_runtime(request).telegram_commands.resolve(request_context(request, user), key, task_id, job_id, body)
    return media_response(ReceiptView.model_validate(receipt), status)

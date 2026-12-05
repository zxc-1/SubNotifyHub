"""给人看的错误说明：每个错误码都有中文说明，任务原因和媒体接口的错误信封不会只给错误码或英文。"""

import ast
import re
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from admin.media_workflows_http import MediaAPIRoute
from domain.media_workflows.error_messages import ERROR_MESSAGES, default_message, user_message
from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobOutcome, JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from tests.unit.media_workflows.test_jobs import command

_ROOTS = (
    "services/media_workflows",
    "application/usecases/media_workflows",
    "integrations/media_workflows",
    "integrations/hdhive",
    "domain/media_workflows",
    "ports/media_workflows",
)
_ADMIN = ("admin/media_workflows_http.py", "admin/routes_media_*.py")
_CATALOG = Path("domain/media_workflows/error_messages.py")
_CODE = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\Z")
_CJK = re.compile(r"[一-鿿]")
# 源码里写成大写下划线、但不是错误码的取值
_NOT_ERRORS = {
    # 设置项名字
    *("CLOUD115_COOKIE", "EMBY_API_KEY", "EMBY_BASE_URL", "MEDIA_SUBSCRIPTION_BACKEND", "MEDIA_WORKFLOWS_ENABLED", "NOTIFIER_DRY_RUN"),
    *("TG_BOT_TOKEN", "TG_CHAT_ID"),
    # 外部接口的取值、通知类型
    *("EMPTY_RECYCLE", "SHARE_SAVE", "SYSTEM_INFO", "SYSTEM_WARNING"),
    # 识别依据：说明为什么认成这部作品、这一集，不是错误
    *("AWAITING_CATALOG", "COMPLETE_SHARE_IDENTITY", "EPISODE_MAPPING_APPLIED", "HUMAN_CORRECTION_PRESERVED", "MAGNET_SEASON_PACK", "MANUAL_EVIDENCE"),
    *("MANUAL_FILE_SHA1_VERIFIED", "RAW_ANALYSIS", "SEASON_CAPACITY_COMPATIBLE", "SEASON_CAPACITY_MATCH", "SUBTITLE_MAIN_BASENAME_MATCH"),
    *("TMDB_ALIAS", "TMDB_EXPLICIT_ID", "TMDB_ORIGINAL_TITLE", "TMDB_TITLE", "TMDB_YEAR_MATCH", "VERIFIED_SUBSCRIPTION_FILE"),
}

pytestmark = pytest.mark.asyncio


def _source_codes() -> set[str]:
    paths = [path for root in _ROOTS for path in Path(root).rglob("*.py") if path != _CATALOG]
    paths += [path for pattern in _ADMIN for path in Path().glob(pattern)]
    codes = set()
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and _CODE.fullmatch(node.value):
                codes.add(node.value)
    return codes


async def test_every_code_the_native_backend_uses_has_a_chinese_message_unless_it_is_not_an_error():
    codes = _source_codes()
    assert sorted(codes - ERROR_MESSAGES.keys() - _NOT_ERRORS) == [], "新错误码要在 domain/media_workflows/error_messages.py 补中文说明"
    assert sorted(ERROR_MESSAGES.keys() - codes) == [], "说明表里有源码已经不用的错误码"
    assert sorted(_NOT_ERRORS - codes) == [] and sorted(_NOT_ERRORS & ERROR_MESSAGES.keys()) == []


async def test_catalog_messages_are_short_chinese_sentences_that_say_more_than_the_code():
    for code, message in ERROR_MESSAGES.items():
        assert _CJK.search(message) and code not in message and len(message) <= 40, (code, message)
        assert message == message.strip() and not message.endswith(("。", "！", ".")), (code, message)


async def test_a_chinese_message_wins_then_the_catalog_then_a_chinese_fallback_with_the_code():
    assert user_message("PLAN_STALE", "整理所用分析已变化，请重新预览") == "整理所用分析已变化，请重新预览"
    assert user_message("SEARCH_RESULT_NOT_READY", "Search candidates are not frozen") == ERROR_MESSAGES["SEARCH_RESULT_NOT_READY"]
    assert user_message("SEARCH_RESULT_NOT_READY", None) == ERROR_MESSAGES["SEARCH_RESULT_NOT_READY"]
    assert user_message("SEARCH_RESULT_NOT_READY", "SEARCH_RESULT_NOT_READY") == ERROR_MESSAGES["SEARCH_RESULT_NOT_READY"]
    assert user_message("SOMETHING_NEW", "Something new failed") == "操作没有完成（错误码 SOMETHING_NEW）"
    assert default_message("SOMETHING_NEW") == "操作没有完成（错误码 SOMETHING_NEW）"
    assert default_message(None) is None


async def test_failed_job_reasons_keep_the_handlers_chinese_message_and_never_read_as_english_or_a_bare_code(tmp_path):
    path = tmp_path / "jobs.db"
    await apply_migrations(path)
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: 100)
    failures = {
        "chinese": MediaWorkflowError("PLAN_STALE", "整理所用分析已变化，请重新预览"),
        "english": MediaWorkflowError("SEARCH_PROTOCOL_UNVERIFIED", "HDHive OpenAPI is unverified for this host"),
        "unknown": MediaWorkflowError("SOMETHING_NEW", "Something new failed"),
        "outcome": JobOutcome("failed", code="TARGET_SPACE_LOW"),
    }
    created = {(await jobs.create(command(key))).job_id: key for key in failures}

    async def fail(execution):
        failure = failures[created[execution.claim.job_id]]
        if isinstance(failure, JobOutcome):
            return failure
        raise failure

    registry = JobRegistry()
    registry.register("library.scan", fail)
    runner = JobRunner(jobs, registry, worker_id="worker", lease_ms=2500, heartbeat_ms=100, clock=lambda: 100)
    try:
        for _ in failures:
            assert await runner.run_once()
        errors = {key: (await jobs.get(job_id))["error"] for job_id, key in created.items()}
        assert errors == {
            "chinese": {"code": "PLAN_STALE", "message": "整理所用分析已变化，请重新预览"},
            "english": {"code": "SEARCH_PROTOCOL_UNVERIFIED", "message": ERROR_MESSAGES["SEARCH_PROTOCOL_UNVERIFIED"]},
            "unknown": {"code": "SOMETHING_NEW", "message": "操作没有完成（错误码 SOMETHING_NEW）"},
            "outcome": {"code": "TARGET_SPACE_LOW", "message": ERROR_MESSAGES["TARGET_SPACE_LOW"]},
        }
    finally:
        await db.close()


async def test_failed_steps_carry_a_chinese_message_next_to_their_code(tmp_path):
    path = tmp_path / "steps.db"
    await apply_migrations(path)
    jobs = await JobStore.open(path, clock=lambda: 100)
    try:
        job_id = (await jobs.create(command("steps"))).job_id
        claim = await jobs.claim("worker", 100, 1000)
        await jobs.checkpoint(claim, "receive", {"state": "failed", "error_code": "SHARE_ACCESS_REJECTED"})
        step = (await jobs.get(job_id))["steps"][0]
        assert step["error"] == {"code": "SHARE_ACCESS_REJECTED", "message": ERROR_MESSAGES["SHARE_ACCESS_REJECTED"]}
    finally:
        await jobs.close()


async def test_media_api_error_envelopes_read_in_chinese():
    router = APIRouter(route_class=MediaAPIRoute)

    @router.get("/english")
    async def english():
        raise MediaWorkflowError("SEARCH_RESULT_NOT_READY", "Search candidates are not frozen")

    @router.get("/chinese")
    async def chinese():
        raise MediaWorkflowError("PLAN_STALE", "整理所用分析已变化，请重新预览")

    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        english_error = client.get("/english").json()["error"]
        chinese_error = client.get("/chinese").json()["error"]
    assert (english_error["code"], english_error["message"]) == ("SEARCH_RESULT_NOT_READY", ERROR_MESSAGES["SEARCH_RESULT_NOT_READY"])
    assert (chinese_error["code"], chinese_error["message"]) == ("PLAN_STALE", "整理所用分析已变化，请重新预览")

from __future__ import annotations

from typing import Any

from fastapi import Request

from core.logging import get_biz_logger
from core.time_utils import utc_now
from services.crawler.admin_runtime_snapshot import (
    overrides_store,
)
from services.crawler.admin_service_factory import CrawlerAdminServiceFactory
from services.crawler.config_service import CrawlerConfigService
from services.crawler.handler_context import CrawlerConfigHandlerContext, CrawlerHandlerContext
from services.crawler.usecase_deps import (
    CrawlerConfigHandlerDeps,
    CrawlerHomeHandlerDeps,
    CrawlerQueryHandlerDeps,
    CrawlerRunQueryHandlerDeps,
)
from services.crawler.usecase_response import resp_err as _resp_err
from services.crawler.usecase_response import resp_ok as _resp_ok
from services.crawler.usecase_runtime import get_pool as _get_pool

biz = get_biz_logger(__name__)

_HOME_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_HOME_CACHE_TTL_S = 60


def _now_ts() -> float:
    return utc_now().timestamp()


def _encode_import_contract(value: Any) -> Any:
    from fastapi.encoders import jsonable_encoder

    return _map_import_issue_contract(jsonable_encoder(value))


def _map_import_issue_contract(value: Any) -> Any:
    if isinstance(value, list):
        return [_map_import_issue_contract(item) for item in value]
    if not isinstance(value, dict):
        return value
    mapped = {key: _map_import_issue_contract(item) for key, item in value.items()}
    if "code" in mapped and "message" in mapped and ("row_number" in mapped or "details" in mapped):
        details = mapped.get("details") if isinstance(mapped.get("details"), dict) else {}
        issue: dict[str, Any] = {
            "code": mapped.get("code"),
            "message": mapped.get("message"),
        }
        row = mapped.get("row_number", details.get("row_number"))
        if row is not None:
            issue["row"] = row
        for field in ("field", "source", "tid"):
            value_for_field = details.get(field)
            if value_for_field is not None:
                issue[field] = value_for_field
        return issue
    return mapped


async def _pool_table_exists(pool: Any, *, schema: str, table: str) -> bool:
    schema_name = str(schema or "").strip() or "crawler"
    table_name = str(table or "").strip()
    if not pool or not table_name:
        return False
    try:
        row = await pool.fetchone_optional(
            f"""
            SELECT 1 AS ok
            FROM {schema_name}.sqlite_master
            WHERE type='table' AND name=$1
            LIMIT 1
            """,
            table_name,
        )
        return bool(row)
    except Exception as e:
        biz.warn(
            "crawler 数据表存在性检查失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            schema=schema_name,
            table=table_name,
            exc=e,
        )
        return False


class CrawlerAdminUsecase:
    def __init__(self, request: Request):
        self.request = request

    @staticmethod
    def _parse_item_id(item_id: Any) -> int:
        """统一将 item_id 转为 int，避免数据库参数类型错误。"""
        try:
            return int(str(item_id).strip())
        except Exception as e:
            raise ValueError(f"invalid item_id: {item_id!r}") from e

    async def _delivery_tasks_table_exists(self, pool) -> bool:
        """Check whether crawler.crawler_delivery_tasks exists.

        We rely on this table for deliver queue + admin task list. When missing,
        deliver should fail fast with a clear message instead of "fake success".
        """
        return await _pool_table_exists(pool, schema="crawler", table="crawler_delivery_tasks")

    def _handler_context(self) -> CrawlerHandlerContext:
        return CrawlerHandlerContext(
            request=self.request,
            get_pool=_get_pool,
            resp_ok=_resp_ok,
            resp_err=_resp_err,
        )

    def _home_handler_deps(self) -> CrawlerHomeHandlerDeps:
        return CrawlerHomeHandlerDeps(
            context=self._handler_context(),
            now_ts=_now_ts,
            home_cache=_HOME_CACHE,
            home_cache_ttl_s=_HOME_CACHE_TTL_S,
            utc_now=utc_now,
        )

    def _config_handler_deps(self) -> CrawlerConfigHandlerDeps:
        runtime_boundary = overrides_store()
        context = CrawlerConfigHandlerContext(
            read_overrides=runtime_boundary.read,
            write_overrides=runtime_boundary.write,
            deep_merge=runtime_boundary.deep_merge,
            sanitize_ui_config_tree=runtime_boundary.sanitize_ui_config_tree,
            load_ui_config=runtime_boundary.build_ui_config,
        )
        service = CrawlerConfigService(
            context=context,
            default_config_from_env=runtime_boundary.default_config_from_env,
            resp_ok=_resp_ok,
            resp_err=_resp_err,
        )
        return CrawlerConfigHandlerDeps(context=context, service=service)

    def _service_factory(self) -> CrawlerAdminServiceFactory:
        return CrawlerAdminServiceFactory(
            request=self.request,
            get_pool=_get_pool,
            resp_ok=_resp_ok,
            resp_err=_resp_err,
            delivery_tasks_table_exists=self._delivery_tasks_table_exists,
            parse_item_id=self._parse_item_id,
            utc_now=utc_now,
            logger=biz,
        )

    def _plan_service(self):
        from services.crawler.plan_service import CrawlerPlanService

        runtime_boundary = overrides_store()
        return CrawlerPlanService(
            context=self._handler_context(),
            read_overrides=runtime_boundary.read,
            write_overrides=runtime_boundary.write,
            deep_merge=runtime_boundary.deep_merge,
        )

    def _delivery_service(self):
        from services.crawler.delivery_handlers import CrawlerDeliveryService

        return CrawlerDeliveryService(
            context=self._handler_context(),
            delivery_tasks_table_exists=self._delivery_tasks_table_exists,
            parse_item_id=self._parse_item_id,
        )

    def _query_handler_deps(self) -> CrawlerQueryHandlerDeps:
        service = self._service_factory().query_service()
        return CrawlerQueryHandlerDeps(request=self.request, service=service)

    def _run_query_handler_deps(self) -> CrawlerRunQueryHandlerDeps:
        return CrawlerRunQueryHandlerDeps(request=self.request, get_pool=_get_pool, resp_ok=_resp_ok)

    # -------- plans (Step2 PR1) --------
    async def list_plans(self) -> dict[str, Any]:
        from services.crawler import plan_handlers

        return await plan_handlers.list_plans(plan_service=self._plan_service())

    async def create_plan(self, body: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import plan_handlers

        return await plan_handlers.create_plan(plan_service=self._plan_service(), body=body)

    async def update_plan(self, plan_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import plan_handlers

        return await plan_handlers.update_plan(plan_service=self._plan_service(), plan_id=plan_id, patch=patch)

    async def delete_plan(self, plan_id: str) -> dict[str, Any]:
        from services.crawler import plan_handlers

        return await plan_handlers.delete_plan(plan_service=self._plan_service(), plan_id=plan_id)

    async def deliver_item(self, *, item_id: int | str, body: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import delivery_handlers

        return await delivery_handlers.deliver_item(delivery_service=self._delivery_service(), item_id=item_id, body=body)

    async def home_json(self, range: str = "all", source: str = "") -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.home_json(range=range, source=source, **self._home_handler_deps().as_kwargs())

    async def task_dashboard(self, *, range: str = "day") -> dict[str, Any]:
        """NSFW 任务面板聚合。"""
        from services.crawler.dashboard_service import CrawlerDashboardService

        svc = CrawlerDashboardService(context=self._handler_context())
        return await svc.task_dashboard(range=range)

    async def task_live(self) -> dict[str, Any]:
        """NSFW 任务页「正在抓取」轻量轮询。"""
        from services.crawler.dashboard_service import CrawlerDashboardService

        return await CrawlerDashboardService(context=self._handler_context()).task_live()

    async def import_preview(self, upload_file: Any) -> dict[str, Any]:
        from services.crawler import import_service
        from services.crawler.import_models import ImportValidationError

        try:
            job = await import_service.submit_preview_upload(self.request, upload_file)
        except ImportValidationError as exc:
            return _resp_err(exc.code, exc.message, details=exc.details or None)
        return _resp_ok(data=_encode_import_contract(job))

    async def import_apply(self, *, import_id: str, confirm: bool) -> dict[str, Any]:
        from services.crawler import import_service
        from services.crawler.import_models import ImportValidationError

        runtime = getattr(getattr(self.request, "app", None).state, "crawler_import", None) if getattr(self.request, "app", None) else None
        try:
            job = await import_service.submit_apply_job(runtime, import_id, confirm=confirm)
        except ImportValidationError as exc:
            return _resp_err(exc.code, exc.message, details=exc.details or None)
        return _resp_ok(data=_encode_import_contract(job))

    async def import_job_status(self, *, job_id: str) -> dict[str, Any]:
        from services.crawler import import_service
        from services.crawler.import_models import ImportValidationError

        runtime = getattr(getattr(self.request, "app", None).state, "crawler_import", None) if getattr(self.request, "app", None) else None
        try:
            job = await import_service.get_import_job(runtime, job_id)
        except ImportValidationError as exc:
            return _resp_err(exc.code, exc.message, details=exc.details or None)
        return _resp_ok(data=_encode_import_contract(job))

    async def import_active_job(self) -> dict[str, Any]:
        """当前进行中的导入 job（queued/running），无则返回 {"active": False}。

        供前端切页返回/刷新后 rehydrate：无需持有 job_id 也能重新接上进度。"""
        from services.crawler import import_service

        runtime = getattr(getattr(self.request, "app", None).state, "crawler_import", None) if getattr(self.request, "app", None) else None
        job = await import_service.get_active_import_job(runtime)
        if job is None:
            return _resp_ok(data={"active": False, "job": None})
        return _resp_ok(data={"active": True, "job": _encode_import_contract(job)})

    async def run_plan_once(self, *, plan_id: str) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.run_plan_once(run_service=self._service_factory().run_service(), plan_id=plan_id)

    async def list_runs(self, *, plan_id: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        from services.crawler import run_query_handlers

        return await run_query_handlers.list_runs(
            plan_id=plan_id,
            limit=limit,
            offset=offset,
            **self._run_query_handler_deps().as_kwargs(),
        )

    async def test_cd2(self, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.test_cd2(run_service=self._service_factory().run_service(), cfg=cfg)

    async def meta(self) -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.meta(**self._query_handler_deps().as_kwargs())

    async def items(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        cursor: str = "",
        q: str = "",
        source: str = "",
        section: str = "",
        status: str = "",
        emby: str = "",
        range: str = "all",
        sort: str = "newest",
    ) -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.items(
            limit=limit,
            offset=offset,
            cursor=cursor,
            q=q,
            source=source,
            section=section,
            status=status,
            emby=emby,
            range=range,
            sort=sort,
            **self._query_handler_deps().as_kwargs(),
        )

    async def poster_sections(self) -> dict[str, Any]:
        """海报墙板块筛选项（全库 DISTINCT）；不再借 items 的一页查询顺带算。"""
        from services.crawler.item_query_handlers import fetch_poster_sections

        ctx = self._handler_context()
        return ctx.resp_ok(await fetch_poster_sections(await ctx.get_pool(ctx.request)))

    async def poster_raw_meta(self, *, item_ids: list[str]) -> dict[str, Any]:
        """海报墙补标题 / 链接 / 简介用：一页里要补的行一次取 article_meta.raw，不再逐行查文章详情。"""
        from services.crawler.item_query_handlers import fetch_poster_raw_meta

        ctx = self._handler_context()
        return ctx.resp_ok(await fetch_poster_raw_meta(await ctx.get_pool(ctx.request), item_ids))

    async def item_detail(self, item_id: int | str) -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.item_detail(item_id=item_id, **self._query_handler_deps().as_kwargs())

    async def cover(self, item_id: int | str) -> Any:
        from services.crawler import item_handlers

        return await item_handlers.cover(item_id=item_id, **self._query_handler_deps().as_kwargs())

    async def preview(self, *, item_id: int | str, url: str) -> Any:
        from services.crawler import item_handlers

        return await item_handlers.preview(item_id=item_id, url=url, **self._query_handler_deps().as_kwargs())

    # -------- config --------
    async def config_get(self) -> dict[str, Any]:
        from services.crawler import config_handlers

        return await config_handlers.config_get(**self._config_handler_deps().as_kwargs())

    async def config_update(self, patch: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import config_handlers

        return await config_handlers.config_update(patch=patch, **self._config_handler_deps().as_kwargs())

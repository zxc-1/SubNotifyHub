from __future__ import annotations

import json
from inspect import isawaitable
from typing import Any

from fastapi import HTTPException, Request

from core.env_utils import env_str
from core.exceptions.base import ExternalServiceError
from core.logging import get_biz_logger
from core.suppress import suppress
from core.time_utils import utc_now
from services.crawler import admin_runtime_snapshot as crawler_admin_runtime_snapshot
from services.crawler import runtime_bootstrap as crawler_runtime_bootstrap
from services.crawler.admin_runtime_snapshot import (
    as_float,
    as_int,
    build_ui_config,
    overrides_store,
    query_db_health,
)
from services.crawler.admin_runtime_snapshot import (
    load_web_access_report as _load_web_access_report,
)
from services.crawler.admin_service_factory import CrawlerAdminServiceFactory
from services.crawler.config_service import CrawlerConfigService
from services.crawler.handler_context import CrawlerConfigHandlerContext, CrawlerHandlerContext
from services.crawler.item_query_handlers import (
    ItemsQueryError,
)
from services.crawler.item_query_handlers import (
    build_items_response as _build_items_response,
)
from services.crawler.item_query_handlers import (
    map_item_row as _map_item_row,
)
from services.crawler.item_query_handlers import (
    parse_items_query as _parse_items_query,
)
from services.crawler.item_query_handlers import (
    query_items_page as _query_items_page,
)
from services.crawler.status_query_handlers import (
    build_status_response as _build_status_response,
)
from services.crawler.status_query_handlers import (
    query_queue_status as _query_queue_status,
)
from services.crawler.status_query_handlers import (
    query_subscription_status as _query_subscription_status,
)

biz = get_biz_logger(__name__)

UI_RUNTIME_BOUNDARY = overrides_store()
_as_float = as_float
_as_int = as_int

_DEFAULT_READ_OVERRIDES = UI_RUNTIME_BOUNDARY.read
_DEFAULT_WRITE_OVERRIDES = UI_RUNTIME_BOUNDARY.write
_DEFAULT_DEEP_MERGE = UI_RUNTIME_BOUNDARY.deep_merge
_DEFAULT_CONFIG_FROM_ENV = UI_RUNTIME_BOUNDARY.default_config_from_env
_DEFAULT_SANITIZE_UI_CONFIG_TREE = UI_RUNTIME_BOUNDARY.sanitize_ui_config_tree


def _compat_read_overrides() -> dict[str, Any]:
    return UI_RUNTIME_BOUNDARY.read()


def _compat_write_overrides(payload: dict[str, Any]) -> None:
    UI_RUNTIME_BOUNDARY.write(payload)


def _compat_deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    return UI_RUNTIME_BOUNDARY.deep_merge(base, patch)


def _compat_sanitize_ui_config_tree(cfg: dict[str, Any]) -> dict[str, Any]:
    return UI_RUNTIME_BOUNDARY.sanitize_ui_config_tree(cfg)


globals().update(
    {
        "_read_overrides": _compat_read_overrides,
        "_write_overrides": _compat_write_overrides,
        "_deep_merge": _compat_deep_merge,
        "_default_config_from_env": UI_RUNTIME_BOUNDARY.default_config_from_env,
        "_sanitize_ui_config_tree": _compat_sanitize_ui_config_tree,
    }
)


def _resp_ok(data: Any = None, *, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": True, "data": data, "meta": meta or {}, "error": None}


def _resp_err(code: str, message: str = "", *, meta: dict[str, Any] | None = None, details: Any = None) -> dict[str, Any]:
    return {
        "ok": False,
        "data": None,
        "meta": meta or {},
        "error": {"code": code, "message": message or code, "details": details},
    }


_HOME_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_HOME_CACHE_TTL_S = 60


def _now_ts() -> float:
    return utc_now().timestamp()


def _jsonable_cursor(v: Any) -> Any:
    """SQLitePool may return jsonb as dict or str depending on driver."""
    if v is None:
        return {}
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            return json.loads(v) or {}
        except (json.JSONDecodeError, TypeError, ValueError) as e:
            biz.warn(
                "⚠️ crawler 游标字段解析失败：无法将字符串解析为 JSON（已返回空对象）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                原始值=str(v)[:200],
                建议="检查数据库 jsonb 字段是否被写入了非 JSON 内容。",
                exc=e,
            )
            return {}
    return {}


def _legacy_ui_runtime_functions() -> dict[str, Any]:
    return {
        "read_overrides": globals().get("_read_overrides", _DEFAULT_READ_OVERRIDES),
        "write_overrides": globals().get("_write_overrides", _DEFAULT_WRITE_OVERRIDES),
        "deep_merge": globals().get("_deep_merge", _DEFAULT_DEEP_MERGE),
        "default_config_from_env": globals().get("_default_config_from_env", _DEFAULT_CONFIG_FROM_ENV),
        "sanitize_ui_config_tree": globals().get("_sanitize_ui_config_tree", _DEFAULT_SANITIZE_UI_CONFIG_TREE),
    }


def _legacy_ui_runtime_seam_active() -> bool:
    funcs = _legacy_ui_runtime_functions()
    return any(
        (
            funcs["read_overrides"] is not _DEFAULT_READ_OVERRIDES,
            funcs["write_overrides"] is not _DEFAULT_WRITE_OVERRIDES,
            funcs["deep_merge"] is not _DEFAULT_DEEP_MERGE,
            funcs["default_config_from_env"] is not _DEFAULT_CONFIG_FROM_ENV,
            funcs["sanitize_ui_config_tree"] is not _DEFAULT_SANITIZE_UI_CONFIG_TREE,
        )
    )


def _build_ui_config_from_legacy_seams() -> dict[str, Any]:
    funcs = _legacy_ui_runtime_functions()
    return funcs["sanitize_ui_config_tree"](
        funcs["deep_merge"](funcs["default_config_from_env"](), funcs["read_overrides"]())
    )


def _resolve_ui_runtime_boundary() -> crawler_admin_runtime_snapshot.CrawlerOverridesStore:
    if not _legacy_ui_runtime_seam_active():
        return overrides_store()

    funcs = _legacy_ui_runtime_functions()
    return crawler_admin_runtime_snapshot.CrawlerOverridesStore(
        read=funcs["read_overrides"],
        write=funcs["write_overrides"],
        deep_merge=funcs["deep_merge"],
        sanitize_ui_config_tree=funcs["sanitize_ui_config_tree"],
        default_config_from_env=funcs["default_config_from_env"],
        build_ui_config=_build_ui_config_from_legacy_seams,
    )


def _load_ui_config() -> dict[str, Any]:
    builder = _build_ui_config_from_legacy_seams if _legacy_ui_runtime_seam_active() else build_ui_config
    return builder()


def _load_crawler_config_snapshot_alias():
    return crawler_admin_runtime_snapshot.load_crawler_config_snapshot(load_ui_config=_load_ui_config)


# 保留 usecases 模块上的 monkeypatch seam，同时把真实 owner 下沉到 admin_runtime_snapshot。
load_crawler_config_snapshot = _load_crawler_config_snapshot_alias


async def _get_pool(request: Request):
    bootstrap = crawler_runtime_bootstrap.build_crawler_runtime_bootstrap()
    try:
        return await bootstrap.get_pool(request=request)
    except crawler_runtime_bootstrap.CrawlerRuntimeNotReadyError as e:
        raise HTTPException(status_code=503, detail={"error": "crawler DB pool not ready", "hint": e.hint}) from e


async def _maybe_await(value: Any) -> Any:
    return await value if isawaitable(value) else value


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


async def query_cd2_health(config_snapshot: dict[str, Any], *, db_health: dict[str, Any]) -> dict[str, Any]:
    if not bool(config_snapshot.get("enabled_cd2")) or not bool(db_health.get("ok")):
        return {"cd2_ok": False}
    try:
        from integrations.cd2_client import Cd2Client, Cd2Config

        ccfg = config_snapshot.get("ccfg")
        if ccfg is None:
            return {"cd2_ok": False}
        cli = Cd2Client(
            Cd2Config(
                mode=str(getattr(ccfg, "deliver_cd2_mode", "cloudapi") or "cloudapi").strip() or "cloudapi",
                base_url=str(getattr(ccfg, "deliver_cd2_base_url", "") or getattr(ccfg, "deliver_cd2_url", "") or "").strip(),
                username=str(getattr(ccfg, "deliver_cd2_username", "") or "").strip(),
                password=str(getattr(ccfg, "deliver_cd2_password", "") or "").strip(),
                grpc_addr=str(getattr(ccfg, "deliver_cd2_grpc_addr", "") or "").strip(),
                token=str(getattr(ccfg, "deliver_cd2_token", "") or getattr(ccfg, "deliver_cd2_api_key", "") or "").strip(),
                auto_mkdir=False,
            )
        )
        result = await cli.verify()
        return {"cd2_ok": bool(result.get("ok")) if isinstance(result, dict) else True}
    except (ExternalServiceError, OSError, ValueError) as exc:
        suppress(site="services/crawler/usecases:query_cd2_health", exc=exc, logger=biz, fallback=None)
        return {"cd2_ok": False}


async def query_circuit_status() -> dict[str, Any]:
    try:
        from crawler.utils.circuit_breaker import get_global_circuit_breaker_status

        status_map = await get_global_circuit_breaker_status()
        rows: list[dict[str, Any]] = []
        for row in status_map.values():
            entry = dict(row or {})
            entry["fails"] = _as_int(entry.get("fails"))
            entry["cool_down_left_s"] = _as_float(entry.get("cool_down_left_s"))
            entry["is_open"] = bool(entry.get("is_open"))
            rows.append(entry)
        rows.sort(key=lambda row: (0 if bool(row.get("is_open")) else 1, -_as_int(row.get("fails")), -_as_float(row.get("cool_down_left_s"))))
    except Exception as exc:
        suppress(site="services/crawler/usecases:query_circuit_status", exc=exc, logger=biz, fallback=None)
        rows = []
    return {
        "rows": rows,
        "hosts": [
            {
                "key": str(row.get("key") or ""),
                "host": str(row.get("host") or ""),
                "fails": _as_int(row.get("fails")),
                "is_open": bool(row.get("is_open")),
                "cool_down_left_s": round(_as_float(row.get("cool_down_left_s")), 2),
            }
            for row in rows[:5]
        ],
        "open_hosts": sum(1 for row in rows if bool(row.get("is_open"))),
        "max_failures": max([_as_int(row.get("fails")) for row in rows], default=0),
        "max_cool_down_left_s": round(max([_as_float(row.get("cool_down_left_s")) for row in rows], default=0.0), 2),
    }


async def query_subscription_status(pool: Any, *, cron_expr: str) -> dict[str, Any]:
    return await _query_subscription_status(
        pool,
        cron_expr=cron_expr,
        pool_table_exists=_pool_table_exists,
        as_int=_as_int,
        suppress_func=suppress,
        logger=biz,
    )


async def query_queue_status(pool: Any) -> dict[str, Any]:
    return await _query_queue_status(
        pool,
        pool_table_exists=_pool_table_exists,
        as_int=_as_int,
        suppress_func=suppress,
        logger=biz,
    )


def build_status_response(
    *,
    config_snapshot: dict[str, Any],
    db_health: dict[str, Any],
    cd2_health: dict[str, Any],
    circuit_status: dict[str, Any],
    web_access_report: dict[str, Any],
    subscription_status: dict[str, Any],
    queue_status: dict[str, Any],
) -> dict[str, Any]:
    return _build_status_response(
        config_snapshot=config_snapshot,
        db_health=db_health,
        cd2_health=cd2_health,
        circuit_status=circuit_status,
        web_access_report=web_access_report,
        subscription_status=subscription_status,
        queue_status=queue_status,
        resp_ok=_resp_ok,
    )


def parse_items_query(
    *,
    limit: int = 50,
    offset: int = 0,
    cursor: str = "",
    q: str = "",
    source: str = "",
    section: str = "",
    status: str = "",
    range: str = "all",
    sort: str = "newest",
) -> dict[str, Any]:
    return _parse_items_query(
        limit=limit,
        offset=offset,
        cursor=cursor,
        q=q,
        source=source,
        section=section,
        status=status,
        range=range,
        sort=sort,
    )


def map_item_row(row: dict[str, Any]) -> dict[str, Any]:
    return _map_item_row(row)


async def query_items_page(pool: Any, *, query: dict[str, Any], has_tasks: bool) -> dict[str, Any]:
    return await _query_items_page(pool, query=query, has_tasks=has_tasks)


def build_items_response(page: dict[str, Any], *, query: dict[str, Any]) -> dict[str, Any]:
    return _build_items_response(page, query=query, resp_ok=_resp_ok)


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

    async def _table_exists(self, pool, *, schema: str, table: str) -> bool:
        return await _pool_table_exists(pool, schema=schema, table=table)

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

    def _handler_common(self) -> dict[str, Any]:
        context = self._handler_context()
        return {
            "context": context,
            "request": context.request,
            "get_pool": context.get_pool,
            "resp_ok": context.resp_ok,
            "resp_err": context.resp_err,
        }

    def _delivery_handler_deps(self) -> dict[str, Any]:
        deps = self._handler_common()
        deps.update(
            {
                "delivery_tasks_table_exists": self._delivery_tasks_table_exists,
                "parse_item_id": self._parse_item_id,
            }
        )
        return deps

    def _home_handler_deps(self) -> dict[str, Any]:
        deps = self._handler_common()
        deps.update(
            {
                "now_ts": _now_ts,
                "home_cache": _HOME_CACHE,
                "home_cache_ttl_s": _HOME_CACHE_TTL_S,
                "utc_now": utc_now,
            }
        )
        return deps

    def _config_handler_deps(self) -> dict[str, Any]:
        runtime_boundary = _resolve_ui_runtime_boundary()
        context = CrawlerConfigHandlerContext(
            read_overrides=runtime_boundary.read,
            write_overrides=runtime_boundary.write,
            deep_merge=runtime_boundary.deep_merge,
            sanitize_ui_config_tree=runtime_boundary.sanitize_ui_config_tree,
            load_ui_config=_load_ui_config,
        )
        service = CrawlerConfigService(
            context=context,
            default_config_from_env=runtime_boundary.default_config_from_env,
            resp_ok=_resp_ok,
        )
        return {
            "context": context,
            "service": service,
            "config_service": service,
        }

    def _service_factory(self) -> CrawlerAdminServiceFactory:
        runtime_boundary = _resolve_ui_runtime_boundary()
        return CrawlerAdminServiceFactory(
            request=self.request,
            get_pool=_get_pool,
            resp_ok=_resp_ok,
            resp_err=_resp_err,
            maybe_await=_maybe_await,
            load_crawler_config_snapshot=load_crawler_config_snapshot,
            query_db_health=query_db_health,
            load_web_access_report=_load_web_access_report,
            query_cd2_health=query_cd2_health,
            query_circuit_status=query_circuit_status,
            query_subscription_status=query_subscription_status,
            query_queue_status=query_queue_status,
            build_status_response=build_status_response,
            fallback_cron_expr=lambda: env_str("CRAWLER_SUBS_CRON", "*/2 * * * *").strip() or "*/2 * * * *",
            delivery_tasks_table_exists=self._delivery_tasks_table_exists,
            parse_item_id=self._parse_item_id,
            parse_items_query=parse_items_query,
            items_query_error_cls=ItemsQueryError,
            query_items_page=query_items_page,
            map_item_row=map_item_row,
            build_items_response=build_items_response,
            utc_now=utc_now,
            read_overrides=runtime_boundary.read,
            logger=biz,
        )

    def _plan_service(self):
        from services.crawler.plan_service import CrawlerPlanService

        runtime_boundary = _resolve_ui_runtime_boundary()
        return CrawlerPlanService(
            context=self._handler_context(),
            read_overrides=runtime_boundary.read,
            write_overrides=runtime_boundary.write,
            deep_merge=runtime_boundary.deep_merge,
        )

    def _subscription_service(self):
        from services.crawler.subscription_handlers import CrawlerSubscriptionService

        return CrawlerSubscriptionService(context=self._handler_context())

    def _delivery_service(self):
        from services.crawler.delivery_handlers import CrawlerDeliveryService

        return CrawlerDeliveryService(
            context=self._handler_context(),
            delivery_tasks_table_exists=self._delivery_tasks_table_exists,
            parse_item_id=self._parse_item_id,
        )

    def _query_handler_deps(self) -> dict[str, Any]:
        service = self._service_factory().query_service()
        return {
            "request": self.request,
            "service": service,
            "query_service": service,
        }

    def _run_query_handler_deps(self) -> dict[str, Any]:
        return {
            "request": self.request,
            "get_pool": _get_pool,
            "resp_ok": _resp_ok,
        }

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

    async def apply_plan(self, plan_id: str) -> dict[str, Any]:
        from services.crawler import plan_handlers

        return await plan_handlers.apply_plan(plan_service=self._plan_service(), plan_id=plan_id)

    # -------- subscriptions --------
    async def subscribe(self, *, user: str, body: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.subscribe(subscription_service=self._subscription_service(), user=user, body=body)

    async def deliver_item(self, *, item_id: int | str, body: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import delivery_handlers

        return await delivery_handlers.deliver_item(delivery_service=self._delivery_service(), item_id=item_id, body=body)

    # -------- status/health/home --------

    async def status(self) -> dict[str, Any]:
        """简化版配置状态（UI 侧边栏用）。

        返回管理页状态卡片所需信息：采集服务可用性、数据库、Cron、投递、熔断统计。
        """
        biz.info("🧭 查询采集服务状态（UI）")
        return await self._service_factory().status_service().status()

    async def health(self) -> dict[str, Any]:
        """Health info for admin crawler page.

        Reuse dashboard service aggregation instead of a legacy helper.
        """
        from core.logging import get_trace_id
        from services.dashboard.usecases import DashboardUsecase

        trace_id = get_trace_id() or ""
        uc = DashboardUsecase(logger=biz)
        # keep UI-compatible payload
        return await uc.get_services(app=self.request.app, refresh=False, trace_id=trace_id)

    async def home_json(self, range: str = "all") -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.home_json(range=range, **self._home_handler_deps())

    # -------- controls/tests --------
    async def run_once(self) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.run_once(run_service=self._service_factory().run_service())

    async def run_plan_once(self, *, plan_id: str) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.run_plan_once(run_service=self._service_factory().run_service(), plan_id=plan_id)

    async def list_runs(self, *, plan_id: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        from services.crawler import run_query_handlers

        return await run_query_handlers.list_runs(plan_id=plan_id, limit=limit, offset=offset, **self._run_query_handler_deps())

    async def get_run(self, *, run_id: str) -> dict[str, Any]:
        from services.crawler import run_query_handlers

        return await run_query_handlers.get_run(run_id=run_id, **self._run_query_handler_deps())

    async def list_run_jobs(self, *, run_id: str, limit: int = 200, offset: int = 0) -> dict[str, Any]:
        from services.crawler import run_query_handlers

        return await run_query_handlers.list_run_jobs(run_id=run_id, limit=limit, offset=offset, **self._run_query_handler_deps())

    async def validate_cron(self, expr: str) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.validate_cron(run_service=self._service_factory().run_service(), expr=expr)

    async def test_115(self, cookie: str) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.test_115(run_service=self._service_factory().run_service(), cookie=cookie)

    async def test_cd2(self, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.test_cd2(run_service=self._service_factory().run_service(), cfg=cfg)

    async def cleanup(self, days: int = 30) -> dict[str, Any]:
        from services.crawler import run_handlers

        return await run_handlers.cleanup(run_service=self._service_factory().run_service(), days=days)

    # -------- data queries --------
    async def list_subscriptions(self) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.list_subscriptions(subscription_service=self._subscription_service())

    async def delete_subscription(self, sub_id: str) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.delete_subscription(subscription_service=self._subscription_service(), sub_id=sub_id)

    async def update_subscription(
        self,
        sub_id: str,
        *,
        name: str | None = None,
        deliver_to: str | None = None,
        save_path: str | None = None,
        deliver_targets: list[str] | None = None,
        save_paths: dict[str, str] | None = None,
        notify_enabled: bool | None = None,
        rule: dict[str, Any] | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.update_subscription(
            subscription_service=self._subscription_service(),
            sub_id=sub_id,
            name=name,
            deliver_to=deliver_to,
            save_path=save_path,
            deliver_targets=deliver_targets,
            save_paths=save_paths,
            notify_enabled=notify_enabled,
            rule=rule,
            enabled=enabled,
        )

    # -------- subscription scans (PR3) --------
    async def subscription_scan_status(self) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.subscription_scan_status(subscription_service=self._subscription_service())

    async def subscription_scan_now(self) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.subscription_scan_now(subscription_service=self._subscription_service())

    async def subscription_run_now(self, *, sub_id: str) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.subscription_run_now(subscription_service=self._subscription_service(), sub_id=sub_id)

    async def list_subscription_scans(self, *, subscription_id: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.list_subscription_scans(
            subscription_service=self._subscription_service(),
            subscription_id=subscription_id,
            limit=limit,
            offset=offset,
        )

    async def get_subscription_scan(self, *, scan_id: str) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.get_subscription_scan(subscription_service=self._subscription_service(), scan_id=scan_id)

    async def list_subscription_scan_tasks(self, *, scan_id: str, limit: int = 200, offset: int = 0) -> dict[str, Any]:
        from services.crawler import subscription_handlers

        return await subscription_handlers.list_subscription_scan_tasks(
            subscription_service=self._subscription_service(),
            scan_id=scan_id,
            limit=limit,
            offset=offset,
        )

    async def meta(self) -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.meta(**self._query_handler_deps())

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
            range=range,
            sort=sort,
            **self._query_handler_deps(),
        )

    async def item_detail(self, item_id: int | str) -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.item_detail(item_id=item_id, **self._query_handler_deps())

    async def cover(self, item_id: int | str) -> Any:
        from services.crawler import item_handlers

        return await item_handlers.cover(item_id=item_id, **self._query_handler_deps())

    async def tasks(self, limit: int = 50, offset: int = 0, status: str = "", deliver_to: str = "") -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.tasks(limit=limit, offset=offset, status=status, deliver_to=deliver_to, **self._query_handler_deps())

    async def retry_task(self, task_id: str) -> dict[str, Any]:
        from services.crawler import delivery_handlers

        return await delivery_handlers.retry_task(delivery_service=self._delivery_service(), task_id=task_id)

    async def retry_failed(self, limit: int = 200) -> dict[str, Any]:
        from services.crawler import delivery_handlers

        return await delivery_handlers.retry_failed(delivery_service=self._delivery_service(), limit=limit)

    async def logs(self, limit: int = 200) -> dict[str, Any]:
        from services.crawler import item_handlers

        return await item_handlers.logs(limit=limit, **self._query_handler_deps())

    # -------- config --------
    async def config_get(self) -> dict[str, Any]:
        from services.crawler import config_handlers

        return await config_handlers.config_get(**self._config_handler_deps())

    async def config_update(self, patch: dict[str, Any]) -> dict[str, Any]:
        from services.crawler import config_handlers

        return await config_handlers.config_update(patch=patch, **self._config_handler_deps())

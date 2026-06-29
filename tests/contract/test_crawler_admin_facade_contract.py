from pathlib import Path


def test_routes_entrypoint_no_longer_includes_legacy_crawler_internal_router() -> None:
    source = Path("admin/routes.py").read_text(encoding="utf-8")

    assert "routes_crawler_internal_api" not in source
    assert "crawler_internal_api_router" not in source


def test_routes_crawler_page_entry_no_longer_owns_legacy_json_routes() -> None:
    source = Path("admin/routes_crawler.py").read_text(encoding="utf-8")

    assert '@router.get("/plans")' not in source
    assert '@router.post("/subscribe")' not in source
    # SPA 迁移后使用 render_spa_html 而非 TemplateResponse
    assert "render_spa_html" in source


def test_legacy_crawler_internal_api_module_is_removed() -> None:
    assert not Path("admin/routes_crawler_internal_api.py").exists()


def test_legacy_crawler_subscription_handlers_module_is_removed() -> None:
    assert not Path("services/crawler/subscription_handlers.py").exists()


def test_legacy_crawler_subscription_runtime_is_removed() -> None:
    assert not Path("crawler/subscriptions").exists()

    crawler_service = Path("crawler/service.py").read_text(encoding="utf-8")
    crawler_runtime = Path("crawler/runtime.py").read_text(encoding="utf-8")
    crawler_planner = Path("crawler/scheduler/planner.py").read_text(encoding="utf-8")
    crawler_enqueue = Path("crawler/queue/enqueue.py").read_text(encoding="utf-8")
    crawler_item_query = Path("services/crawler/item_query_handlers.py").read_text(encoding="utf-8")
    crawler_query_service = Path("services/crawler/query_service.py").read_text(encoding="utf-8")
    crawler_sqlite_ddl = Path("crawler/db/ddl_sqlite.sql").read_text(encoding="utf-8")

    assert "CRAWLER_SUBSCRIPTION" not in crawler_service
    assert "subscription_loop" not in crawler_service
    assert "planner_tick" not in crawler_runtime
    assert "crawler_subscriptions" not in crawler_planner
    assert "async def planner_tick" not in crawler_planner
    assert "subscription_id" not in crawler_enqueue
    assert "scan_id" not in crawler_enqueue
    assert "sub_hit" not in crawler_item_query
    assert "sub_hit" not in crawler_query_service
    assert "subscription_id" not in crawler_query_service
    assert "crawler_subscriptions" not in crawler_sqlite_ddl
    assert "crawler_subscription_state" not in crawler_sqlite_ddl
    assert "crawler_subscription_scans" not in crawler_sqlite_ddl
    assert "subscription_id" not in crawler_sqlite_ddl
    assert "scan_id" not in crawler_sqlite_ddl


def test_legacy_crawler_settings_test_115_api_is_removed() -> None:
    route_source = Path("admin/routes_crawler_api.py").read_text(encoding="utf-8")
    usecase_source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")
    run_handlers_source = Path("services/crawler/run_handlers.py").read_text(encoding="utf-8")
    frontend_api_source = Path("frontend/src/features/crawler/api.ts").read_text(encoding="utf-8")

    assert "settings/test-115" not in route_source
    assert "settings_test_115" not in route_source
    assert "test_115" not in usecase_source
    assert "test_115" not in run_handlers_source
    assert "test-115" not in frontend_api_source


def test_crawler_usecases_no_longer_owns_runtime_and_response_helpers() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")

    assert "def _resp_ok(" not in source
    assert "def _resp_err(" not in source
    assert "async def _get_pool(" not in source
    assert "async def _maybe_await(" not in source

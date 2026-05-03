from pathlib import Path


def test_routes_entrypoint_no_longer_includes_legacy_crawler_internal_router() -> None:
    source = Path("admin/routes.py").read_text(encoding="utf-8")

    assert "routes_crawler_internal_api" not in source
    assert "crawler_internal_api_router" not in source


def test_routes_crawler_page_entry_no_longer_owns_legacy_json_routes() -> None:
    source = Path("admin/routes_crawler.py").read_text(encoding="utf-8")

    assert '@router.get("/plans")' not in source
    assert '@router.post("/subscribe")' not in source
    assert "templates.TemplateResponse(" in source
    assert '"pages/admin_crawler.html"' in source


def test_legacy_crawler_internal_api_module_is_removed() -> None:
    assert not Path("admin/routes_crawler_internal_api.py").exists()


def test_legacy_crawler_subscription_handlers_module_is_removed() -> None:
    assert not Path("services/crawler/subscription_handlers.py").exists()


def test_crawler_usecases_no_longer_owns_runtime_and_response_helpers() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")

    assert "def _resp_ok(" not in source
    assert "def _resp_err(" not in source
    assert "async def _get_pool(" not in source
    assert "async def _maybe_await(" not in source

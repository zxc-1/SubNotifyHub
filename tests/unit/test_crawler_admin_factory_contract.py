from pathlib import Path

from fastapi import Request

from services.crawler.usecases import CrawlerAdminUsecase


def test_build_crawler_admin_usecase_returns_usecase_bound_to_request() -> None:
    from services.crawler.admin_usecase_factory import build_crawler_admin_usecase

    request = Request({"type": "http", "headers": []})

    usecase = build_crawler_admin_usecase(request)

    assert isinstance(usecase, CrawlerAdminUsecase)
    assert usecase.request is request


def test_crawler_usecases_builds_typed_dep_objects_instead_of_raw_dicts() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")

    assert "def _handler_common(self) -> dict[str, Any]" not in source
    assert "def _delivery_handler_deps(self) -> dict[str, Any]" not in source
    assert "def _home_handler_deps(self) -> dict[str, Any]" not in source
    assert "def _config_handler_deps(self) -> dict[str, Any]" not in source
    assert "def _query_handler_deps(self) -> dict[str, Any]" not in source
    assert "def _run_query_handler_deps(self) -> dict[str, Any]" not in source
    assert "def _route_deps(self)" not in source
    assert "def parse_items_query(" not in source
    assert "def map_item_row(" not in source
    assert "def query_items_page(" not in source
    assert "def build_items_response(" not in source


def test_crawler_usecases_does_not_keep_runtime_wrapper_helpers_or_dead_delivery_deps() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")

    assert "def _read_overrides(" not in source
    assert "def _write_overrides(" not in source
    assert "def _deep_merge(" not in source
    assert "def _default_config_from_env(" not in source
    assert "def _sanitize_ui_config_tree(" not in source
    assert "def _delivery_handler_deps(" not in source
    assert "CrawlerDeliveryHandlerDeps" not in source
    assert "def _jsonable_cursor(" not in source
    assert "def _table_exists(" not in source


def test_crawler_frontend_format_helper_no_longer_exports_dead_pad_symbol() -> None:
    source = Path("static/admin_crawler/src/utils/format.js").read_text(encoding="utf-8")

    assert "export const pad" not in source

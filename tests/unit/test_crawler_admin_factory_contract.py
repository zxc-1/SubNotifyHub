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

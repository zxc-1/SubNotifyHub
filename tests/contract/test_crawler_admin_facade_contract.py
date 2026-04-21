from pathlib import Path


def test_routes_crawler_uses_factory_instead_of_direct_usecase_import() -> None:
    source = Path("admin/routes_crawler.py").read_text(encoding="utf-8")

    assert "from services.crawler.usecases import CrawlerAdminUsecase" not in source
    assert "from services.crawler.admin_usecase_factory import build_crawler_admin_usecase" in source


def test_crawler_usecases_no_longer_owns_runtime_and_response_helpers() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")

    assert "def _resp_ok(" not in source
    assert "def _resp_err(" not in source
    assert "async def _get_pool(" not in source
    assert "async def _maybe_await(" not in source

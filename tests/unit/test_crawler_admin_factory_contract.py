from fastapi import Request

from services.crawler.usecases import CrawlerAdminUsecase


def test_build_crawler_admin_usecase_returns_usecase_bound_to_request() -> None:
    from services.crawler.admin_usecase_factory import build_crawler_admin_usecase

    request = Request({"type": "http", "headers": []})

    usecase = build_crawler_admin_usecase(request)

    assert isinstance(usecase, CrawlerAdminUsecase)
    assert usecase.request is request

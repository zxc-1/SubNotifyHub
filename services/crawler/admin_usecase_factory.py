from __future__ import annotations

from fastapi import Request

from services.crawler.usecases import CrawlerAdminUsecase


def build_crawler_admin_usecase(request: Request) -> CrawlerAdminUsecase:
    return CrawlerAdminUsecase(request)

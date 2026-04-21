from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import services.crawler.usecases as uc_mod
from services.crawler.query_service import CrawlerQueryService
from services.crawler.run_handlers import CrawlerRunService
from services.crawler.status_service import CrawlerStatusService
from services.crawler.usecases import CrawlerAdminUsecase
from tests.unit.test_crawler_admin_handlers_pr10 import _make_request, _patch_public_runtime_boundary


def test_crawler_usecases_delegates_service_builders_to_factory() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")

    assert "def _status_service(" not in source
    assert "def _query_service(" not in source
    assert "def _run_service(" not in source


@pytest.mark.parametrize(
    ("factory_name", "factory", "expected_type"),
    [
        ("usecase._service_factory().status_service", lambda uc: uc._service_factory().status_service(), CrawlerStatusService),
        ("usecase._service_factory().query_service", lambda uc: uc._service_factory().query_service(), CrawlerQueryService),
        ("usecase._service_factory().run_service", lambda uc: uc._service_factory().run_service(), CrawlerRunService),
    ],
)
def test_admin_service_factory_wires_core_services(
    monkeypatch: pytest.MonkeyPatch,
    factory_name: str,
    factory: Any,
    expected_type: type[Any],
) -> None:
    request = _make_request()
    expected_overrides = {"ui": {"active_plan_id": "plan-2"}}

    def read_overrides_stub() -> dict[str, Any]:
        return expected_overrides

    _patch_public_runtime_boundary(
        monkeypatch,
        read_overrides=read_overrides_stub,
        build_ui_config=lambda: {"planner": {"enabled": True, "cron": "9 10 * * *"}},
    )

    uc = CrawlerAdminUsecase(request)
    service = factory(uc)

    assert isinstance(service, expected_type), factory_name
    assert service.context.request is request, factory_name

    if expected_type is CrawlerStatusService:
        assert service.load_crawler_config_snapshot()["cron_expr"] == "9 10 * * *", factory_name
        assert service.query_db_health is uc_mod.query_db_health, factory_name
        return

    if expected_type is CrawlerQueryService:
        assert service.items_query_error_cls is uc_mod.ItemsQueryError, factory_name
        assert service.build_items_response is uc_mod.build_items_response, factory_name
        return

    assert service.read_overrides is read_overrides_stub, factory_name

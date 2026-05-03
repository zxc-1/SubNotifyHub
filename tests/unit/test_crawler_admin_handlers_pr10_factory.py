from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from services.crawler.query_service import CrawlerQueryService
from services.crawler.run_handlers import CrawlerRunService
from services.crawler.usecases import CrawlerAdminUsecase
from tests.unit.test_crawler_admin_handlers_pr10 import _make_request, _patch_public_runtime_boundary


def test_crawler_usecases_delegates_service_builders_to_factory() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")

    assert "def _status_service(" not in source
    assert "def _query_service(" not in source
    assert "def _run_service(" not in source
    assert "maybe_await=" not in source
    assert "load_crawler_config_snapshot=" not in source
    assert "query_db_health=" not in source
    assert "load_web_access_report=" not in source
    assert "query_cd2_health=" not in source
    assert "query_circuit_status=" not in source
    assert "query_subscription_status=" not in source
    assert "query_queue_status=" not in source
    assert "build_status_response=" not in source
    assert "fallback_cron_expr=" not in source
    assert "def parse_items_query(" not in source
    assert "def map_item_row(" not in source
    assert "def query_items_page(" not in source
    assert "def build_items_response(" not in source


def test_admin_service_factory_no_longer_injects_item_query_helper_bag() -> None:
    source = Path("services/crawler/admin_service_factory.py").read_text(encoding="utf-8")

    assert "parse_items_query:" not in source
    assert "items_query_error_cls:" not in source
    assert "query_items_page:" not in source
    assert "map_item_row:" not in source
    assert "build_items_response:" not in source
    assert "parse_items_query=" not in source
    assert "items_query_error_cls=" not in source
    assert "query_items_page=" not in source
    assert "map_item_row=" not in source
    assert "build_items_response=" not in source


@pytest.mark.parametrize(
    ("factory_name", "factory", "expected_type"),
    [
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

    if expected_type is CrawlerQueryService:
        assert not hasattr(service, "items_query_error_cls"), factory_name
        assert not hasattr(service, "parse_items_query"), factory_name
        assert not hasattr(service, "query_items_page"), factory_name
        assert not hasattr(service, "map_item_row"), factory_name
        assert not hasattr(service, "build_items_response"), factory_name
        return

    assert not hasattr(service, "read_overrides"), factory_name

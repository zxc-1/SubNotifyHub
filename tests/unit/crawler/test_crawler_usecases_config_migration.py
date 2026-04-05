from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest

from crawler import config as crawler_config
from services.crawler import config_handlers as crawler_config_handlers
from services.crawler import usecases as crawler_usecases

PUBLIC_CONFIG_TOP_LEVEL_KEYS = {
    "crawler",
    "planner",
    "network",
    "browser",
    "deliver_115",
    "deliver",
    "deliver_cd2",
    "x1080x",
    "deliver_defaults",
    "storage",
    "advanced",
}


def test_config_handler_deps_exposes_typed_context_and_service() -> None:
    from services.crawler.config_service import CrawlerConfigService
    from services.crawler.handler_context import CrawlerConfigHandlerContext

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = crawler_usecases.CrawlerAdminUsecase(request)

    deps = uc._config_handler_deps()

    assert isinstance(deps["context"], CrawlerConfigHandlerContext)
    assert isinstance(deps["service"], CrawlerConfigService)
    assert "read_overrides" not in deps
    assert "write_overrides" not in deps
    assert "deep_merge" not in deps
    assert "sanitize_ui_config_tree" not in deps
    assert "load_ui_config" not in deps


def test_config_handlers_signature_uses_only_typed_config_seam() -> None:
    get_params = inspect.signature(crawler_config_handlers.config_get).parameters
    update_params = inspect.signature(crawler_config_handlers.config_update).parameters

    assert {"context", "service", "resp_ok"} <= set(get_params.keys())
    assert {"patch", "context", "service", "resp_ok"} <= set(update_params.keys())
    for legacy in ("read_overrides", "write_overrides", "deep_merge", "sanitize_ui_config_tree", "load_ui_config"):
        assert legacy not in get_params
        assert legacy not in update_params


def test_default_ui_config_exposes_web_access_block(monkeypatch) -> None:
    monkeypatch.setenv("CRAWLER_WEB_ACCESS_TIMEOUT_S", "17")
    monkeypatch.setenv("CRAWLER_BROWSER_TYPE", "firefox")

    cfg = crawler_usecases._default_config_from_env()

    assert "web_access" in cfg["crawler"]
    assert cfg["crawler"]["web_access"]["timeout_s"] == 17.0
    assert cfg["browser"]["type"] == "firefox"


def test_load_ui_config_keeps_only_web_access_override_block(monkeypatch) -> None:
    monkeypatch.setattr(
        crawler_usecases,
        "_read_overrides",
        lambda: {"crawler": {"web_access": {"timeout_s": 19.0, "preheat_enabled": True}}},
    )

    cfg = crawler_usecases._load_ui_config()

    assert cfg["crawler"]["web_access"]["timeout_s"] == 19.0
    assert cfg["crawler"]["web_access"]["preheat_enabled"] is True


@pytest.mark.asyncio
async def test_status_returns_web_access_block_from_page_service_report(monkeypatch) -> None:
    class _FakePageService:
        def report(self) -> dict[str, object]:
            return {
                "metrics": {"rows": [{"source": "x1080x"}], "totals": {"success_rate": 1.0}},
                "health": [{"mode": "stealth", "cool_down_remaining_s": 0.0}],
                "sessions": [{"session_key": "x1080x:agaghhh.cc"}],
                "domain_governance": [{"name": "x1080x-default"}],
            }

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                crawler_web_access_service=_FakePageService(),
            )
        )
    )
    uc = crawler_usecases.CrawlerAdminUsecase(request)

    monkeypatch.setattr(
        crawler_usecases,
        "_load_ui_config",
        lambda: {
            "crawler": {
                "enabled": True,
                "web_access": {
                    "enabled": True,
                    "timeout_s": 17.0,
                    "max_attempts": 3,
                    "session_ttl_s": 900.0,
                    "preheat_enabled": True,
                    "preheat_interval_s": 120.0,
                    "circuit_fail_threshold": 4,
                    "circuit_cool_down_s": 60.0,
                    "circuit_cool_down_jitter_s": 30.0,
                },
            },
            "browser": {
                "type": "firefox",
            },
            "deliver_115": {"enabled": False},
            "deliver_cd2": {"enabled": False},
            "deliver": {"notify_enabled": True},
            "planner": {"enabled": False, "cron": ""},
        },
    )
    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            db_path="",
            web_access_enabled=True,
            web_access_timeout_s=17.0,
            web_access_max_attempts=3,
            web_access_session_ttl_s=900.0,
            web_access_preheat_enabled=True,
            web_access_preheat_interval_s=120.0,
            circuit_fail_threshold=4,
            circuit_cool_down_s=60.0,
            circuit_cool_down_jitter_s=30.0,
            browser_type="firefox",
            deliver_cd2_enabled=False,
            deliver_115_enabled=False,
            deliver_notify_enabled=True,
            planner_enabled=False,
            planner_cron="",
        ),
    )

    resp = await uc.status()

    assert resp["ok"] is True
    data = resp["data"]
    assert "web_access" in data
    assert data["web_access"]["metrics"]["rows"][0]["source"] == "x1080x"
    assert data["web_access"]["health"][0]["mode"] == "stealth"
    assert data["web_access"]["sessions"][0]["session_key"] == "x1080x:agaghhh.cc"
    assert data["web_access"]["domain_governance"][0]["name"] == "x1080x-default"
    assert data["web_access"]["browser_type"] == "firefox"


@pytest.mark.asyncio
async def test_config_update_writes_web_access_patch_as_is(monkeypatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = crawler_usecases.CrawlerAdminUsecase(request)
    written: dict[str, object] = {}

    monkeypatch.setattr(crawler_usecases, "_read_overrides", lambda: {})
    monkeypatch.setattr(crawler_usecases, "_write_overrides", lambda payload: written.update(payload))
    monkeypatch.setattr(
        crawler_usecases,
        "_load_ui_config",
        lambda: {
            "crawler": {
                "web_access": {
                    "timeout_s": 19.0,
                    "preheat_enabled": True,
                }
            },
            "browser": {
                "type": "chromium",
            },
        },
    )

    resp = await uc.config_update(
        {
            "crawler": {"web_access": {"timeout_s": 19.0, "preheat_enabled": True}},
            "browser": {"type": "firefox"},
        }
    )

    assert resp["ok"] is True
    assert written["crawler"]["web_access"]["timeout_s"] == 19.0
    assert written["crawler"]["web_access"]["preheat_enabled"] is True
    assert written["browser"]["type"] == "firefox"


@pytest.mark.asyncio
async def test_config_get_response_shape_keeps_crawler_and_browser(monkeypatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = crawler_usecases.CrawlerAdminUsecase(request)

    monkeypatch.setattr(crawler_usecases, "_read_overrides", lambda: {})

    resp = await uc.config_get()

    assert resp["ok"] is True
    assert set(resp["data"].keys()) == PUBLIC_CONFIG_TOP_LEVEL_KEYS


@pytest.mark.asyncio
async def test_config_update_response_shape_keeps_public_blocks(monkeypatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = crawler_usecases.CrawlerAdminUsecase(request)
    written: dict[str, object] = {}

    monkeypatch.setattr(crawler_usecases, "_read_overrides", lambda: {})
    monkeypatch.setattr(crawler_usecases, "_write_overrides", lambda payload: written.update(payload))

    resp = await uc.config_update({"browser": {"type": "firefox"}})

    assert resp["ok"] is True
    assert set(resp["data"].keys()) == PUBLIC_CONFIG_TOP_LEVEL_KEYS
    assert written["browser"]["type"] == "firefox"


@pytest.mark.asyncio
async def test_config_update_drops_legacy_browser_backend_override(monkeypatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = crawler_usecases.CrawlerAdminUsecase(request)
    written: dict[str, object] = {}

    monkeypatch.setattr(crawler_usecases, "_read_overrides", lambda: {"browser": {"backend": "playwright_chromium"}})
    monkeypatch.setattr(crawler_usecases, "_write_overrides", lambda payload: written.update(payload))
    monkeypatch.setattr(
        crawler_usecases,
        "_load_ui_config",
        lambda: {
            "crawler": {"web_access": {"timeout_s": 25.0}},
            "browser": {"type": "chromium"},
        },
    )

    resp = await uc.config_update({"browser": {"type": "chromium"}})

    assert resp["ok"] is True
    assert written["browser"]["type"] == "chromium"
    assert "backend" not in written["browser"]

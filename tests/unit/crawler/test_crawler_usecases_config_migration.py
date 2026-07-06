from __future__ import annotations

from types import SimpleNamespace

import pytest

from crawler import config as crawler_config
from services.crawler import admin_runtime_snapshot as crawler_admin_runtime_snapshot
from services.crawler import usecases as crawler_usecases


def _patch_public_runtime_boundary(
    monkeypatch,
    *,
    read_overrides=lambda: {},
    write_overrides=lambda _payload: None,
    deep_merge=None,
    sanitize_ui_config_tree=None,
    default_config_from_env=None,
    build_ui_config=None,
) -> None:
    monkeypatch.setattr(
        crawler_usecases,
        "overrides_store",
        lambda: SimpleNamespace(
            read=read_overrides,
            write=write_overrides,
            deep_merge=deep_merge or crawler_admin_runtime_snapshot.deep_merge,
            sanitize_ui_config_tree=sanitize_ui_config_tree or crawler_admin_runtime_snapshot.sanitize_ui_config_tree,
            default_config_from_env=default_config_from_env or crawler_admin_runtime_snapshot.default_config_from_env,
            build_ui_config=build_ui_config or (lambda: {}),
        ),
    )


def test_default_ui_config_exposes_web_access_block(monkeypatch) -> None:
    monkeypatch.setenv("CRAWLER_WEB_ACCESS_TIMEOUT_S", "17")
    monkeypatch.setenv("CRAWLER_BROWSER_TYPE", "firefox")
    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            web_access_timeout_s=17.0,
            browser_type="firefox",
        ),
    )

    cfg = crawler_usecases.overrides_store().default_config_from_env()

    assert "web_access" in cfg["crawler"]
    assert cfg["crawler"]["web_access"]["timeout_s"] == 17.0
    assert cfg["browser"]["type"] == "firefox"


def test_default_ui_config_preserves_subminute_web_access_session_ttl(monkeypatch) -> None:
    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            web_access_session_ttl_s=30.0,
        ),
    )

    cfg = crawler_usecases.overrides_store().default_config_from_env()

    assert cfg["crawler"]["web_access"]["session_ttl_s"] == 30.0


def test_default_ui_config_exposes_global_deliver_notify_without_cd2_alias(monkeypatch) -> None:
    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            deliver_115_enabled=True,
            deliver_115_retry=3,
            deliver_115_timeout_s=30,
            deliver_115_save_path="/115",
            deliver_cd2_enabled=True,
            deliver_cd2_url="http://cd2.local",
            deliver_cd2_api_key="token-1",
            deliver_cd2_save_path="/cd2",
            deliver_notify_enabled=False,
            deliver_notify_success=False,
            deliver_notify_failed=True,
        ),
    )

    cfg = crawler_usecases.overrides_store().default_config_from_env()

    assert cfg["deliver"]["notify_enabled"] is False
    assert cfg["deliver"]["notify_success"] is False
    assert cfg["deliver"]["notify_failed"] is True
    assert cfg["deliver_cd2"]["enabled"] is True
    assert cfg["deliver_cd2"]["save_path"] == "/cd2"
    assert "notify_enabled" not in cfg["deliver_cd2"]
    assert "notify_success" not in cfg["deliver_cd2"]
    assert "notify_failed" not in cfg["deliver_cd2"]


def test_runtime_snapshot_sanitizes_external_search_to_canonical_storage_key() -> None:
    cfg = crawler_admin_runtime_snapshot.sanitize_ui_config_tree(
        {
            "searchProviders": [{"name": "Camel", "url": "https://camel.example/%s"}],
            "external_search": {
                "providers": [
                    {"name": " JavDB ", "url": " https://javdb.com/search?q=%s&f=all "},
                    {"name": "Bad", "url": "javascript:alert(1)"},
                    {"name": "javdb", "url": "https://duplicate.example/%s"},
                ]
            },
        }
    )

    assert "searchProviders" not in cfg
    assert cfg["external_search"]["providers"] == [{"name": "JavDB", "url": "https://javdb.com/search?q=%s&f=all"}]


def test_default_ui_config_fallback_keeps_crawler_config_defaults(monkeypatch) -> None:
    def _fail_load_config():
        raise RuntimeError("config unavailable")

    monkeypatch.setattr(crawler_config, "load_crawler_config", _fail_load_config)
    monkeypatch.delenv("CRAWLER_JOB_POLL_INTERVAL_MS", raising=False)
    monkeypatch.delenv("CRAWLER_POLL_INTERVAL_MS", raising=False)
    monkeypatch.delenv("CRAWLER_PLANNER_ENABLED", raising=False)
    monkeypatch.delenv("CRAWLER_DELIVER_115_ENABLED", raising=False)
    monkeypatch.delenv("CRAWLER_DELIVER_NOTIFY_ENABLED", raising=False)

    cfg = crawler_usecases.overrides_store().default_config_from_env()

    assert cfg["crawler"]["poll_interval_ms"] == 500
    assert cfg["planner"]["enabled"] is False
    assert cfg["deliver_115"]["enabled"] is False
    assert cfg["deliver"]["notify_enabled"] is True
    assert cfg["deliver"]["notify_success"] is True
    assert cfg["deliver"]["notify_failed"] is True


def test_default_ui_config_ignores_legacy_cd2_notify_alias_from_runtime_config(monkeypatch) -> None:
    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            deliver_115_enabled=True,
            deliver_115_retry=3,
            deliver_115_timeout_s=30,
            deliver_115_save_path="/115",
            deliver_cd2_enabled=True,
            deliver_cd2_url="http://cd2.local",
            deliver_cd2_api_key="token-1",
            deliver_cd2_save_path="/cd2",
        ),
    )

    cfg = crawler_usecases.overrides_store().default_config_from_env()

    assert cfg["deliver"]["notify_enabled"] is True


def test_usecases_no_longer_exports_status_snapshot_shims() -> None:
    assert not hasattr(crawler_usecases, "_load_ui_config")
    assert not hasattr(crawler_usecases, "load_crawler_config_snapshot")
    assert not hasattr(crawler_usecases, "query_cd2_health")
    assert not hasattr(crawler_usecases, "query_circuit_status")


@pytest.mark.asyncio
async def test_config_update_writes_web_access_patch_as_is(monkeypatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = crawler_usecases.CrawlerAdminUsecase(request)
    written: dict[str, object] = {}

    _patch_public_runtime_boundary(
        monkeypatch,
        read_overrides=lambda: {},
        write_overrides=lambda payload: written.update(payload),
        default_config_from_env=lambda: {"crawler": {}, "browser": {}},
        build_ui_config=lambda: {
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
async def test_config_update_preserves_public_keys(monkeypatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = crawler_usecases.CrawlerAdminUsecase(request)
    written: dict[str, object] = {}

    _patch_public_runtime_boundary(
        monkeypatch,
        read_overrides=lambda: {},
        write_overrides=lambda payload: written.update(payload),
        default_config_from_env=lambda: {"crawler": {}, "browser": {}},
        build_ui_config=lambda: {"browser": {"type": "firefox"}},
    )

    resp = await uc.config_update({"browser": {"type": "firefox"}})

    assert resp["ok"] is True
    assert "crawler" in resp["data"]
    assert isinstance(resp["data"]["crawler"], dict)
    assert resp["data"]["browser"]["type"] == "firefox"
    assert written["browser"]["type"] == "firefox"


@pytest.mark.asyncio
async def test_config_update_rejects_scalar_top_level_sections(monkeypatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = crawler_usecases.CrawlerAdminUsecase(request)
    writes: list[dict[str, object]] = []

    _patch_public_runtime_boundary(
        monkeypatch,
        read_overrides=lambda: {"crawler": {"enabled": True}},
        write_overrides=lambda payload: writes.append(payload),
        default_config_from_env=lambda: {"crawler": {"enabled": True}, "browser": {}},
        build_ui_config=lambda: {"crawler": {"enabled": True}, "browser": {}},
    )

    resp = await uc.config_update({"crawler": 1})

    assert resp["ok"] is False
    assert resp["error"]["code"] == "invalid_config_patch"
    assert writes == []


@pytest.mark.asyncio
async def test_config_update_rejects_non_object_crawler_web_access_patch(monkeypatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = crawler_usecases.CrawlerAdminUsecase(request)
    writes: list[dict[str, object]] = []

    _patch_public_runtime_boundary(
        monkeypatch,
        read_overrides=lambda: {"crawler": {"web_access": {"enabled": True}}},
        write_overrides=lambda payload: writes.append(payload),
        default_config_from_env=lambda: {"crawler": {"web_access": {"enabled": True}}, "browser": {}},
        build_ui_config=lambda: {"crawler": {"web_access": {"enabled": True}}, "browser": {}},
    )

    resp = await uc.config_update({"crawler": {"web_access": 1}})

    assert resp["ok"] is False
    assert resp["error"]["code"] == "invalid_config_patch"
    assert resp["error"]["details"]["sections"] == ["crawler.web_access"]
    assert writes == []


@pytest.mark.asyncio
async def test_config_update_drops_legacy_browser_backend_override(monkeypatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = crawler_usecases.CrawlerAdminUsecase(request)
    written: dict[str, object] = {}

    _patch_public_runtime_boundary(
        monkeypatch,
        read_overrides=lambda: {"browser": {"backend": "playwright_chromium"}},
        write_overrides=lambda payload: written.update(payload),
        default_config_from_env=lambda: {"crawler": {}, "browser": {}},
        build_ui_config=lambda: {
            "crawler": {"web_access": {"timeout_s": 25.0}},
            "browser": {"type": "chromium"},
        },
    )

    resp = await uc.config_update({"browser": {"type": "chromium"}})

    assert resp["ok"] is True
    assert written["browser"]["type"] == "chromium"
    assert "backend" not in written["browser"]

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace

from services.crawler import usecases as crawler_usecases


def _load_usecases_tree() -> ast.Module:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")
    return ast.parse(source, filename="services/crawler/usecases.py")


def _names_in(node: ast.AST) -> set[str]:
    return {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}


def _calls_named(node: ast.AST, func_name: str) -> bool:
    return any(isinstance(child, ast.Call) and isinstance(child.func, ast.Name) and child.func.id == func_name for child in ast.walk(node))


def _function_node(name: str) -> ast.FunctionDef:
    tree = _load_usecases_tree()
    return next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name)


def _fail_on_legacy_runtime_helper_access(*_args, **_kwargs):
    raise AssertionError("legacy runtime helper 不该被当前 boundary test 命中")


def test_crawler_usecases_uses_only_boundary_snapshot_imports() -> None:
    tree = _load_usecases_tree()

    private_imports: list[str] = []
    imported_snapshot_symbols: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "services.crawler.admin_runtime_snapshot":
            imported_snapshot_symbols.update(alias.name for alias in node.names)
            private_imports.extend(alias.name for alias in node.names if alias.name.startswith("_"))

    assert private_imports == []
    assert {"deep_merge", "default_config_from_env", "sanitize_ui_config_tree"}.isdisjoint(imported_snapshot_symbols)


def test_crawler_usecases_does_not_call_globals_for_runtime_boundary() -> None:
    tree = _load_usecases_tree()
    assert _calls_named(tree, "globals") is False


def test_crawler_usecases_load_ui_config_uses_public_builder_only() -> None:
    load_ui_config = _function_node("_load_ui_config")
    names = _names_in(load_ui_config)

    assert "overrides_store" in names
    assert {"_read_overrides", "_deep_merge", "_default_config_from_env", "_sanitize_ui_config_tree"}.isdisjoint(names)
    assert {"deep_merge", "default_config_from_env", "sanitize_ui_config_tree"}.isdisjoint(names)


def test_crawler_usecases_runtime_wiring_uses_public_overrides_store_only() -> None:
    for func_name in ("_config_handler_deps", "_service_factory", "_plan_service"):
        func_node = _function_node(func_name)
        names = _names_in(func_node)

        assert "overrides_store" in names, func_name
        assert "_resolve_ui_runtime_boundary" not in names, func_name
        assert {"_read_overrides", "_write_overrides", "_deep_merge", "_default_config_from_env", "_sanitize_ui_config_tree"}.isdisjoint(
            names
        ), func_name


def test_load_ui_config_ignores_legacy_helper_monkeypatch(monkeypatch) -> None:
    sentinel = {"browser": {"type": "firefox"}, "marker": "public-builder"}

    def _public_read() -> dict[str, object]:
        return {}

    def _public_write(_payload: object) -> None:
        return None

    def _public_merge(base: dict[str, object], patch: dict[str, object]) -> dict[str, object]:
        return {**base, **patch}

    def _public_sanitize(cfg: dict[str, object]) -> dict[str, object]:
        return cfg

    def _public_default() -> dict[str, object]:
        return {}

    def _public_ui_config() -> dict[str, object]:
        return sentinel

    public_store = SimpleNamespace(
        read=_public_read,
        write=_public_write,
        deep_merge=_public_merge,
        sanitize_ui_config_tree=_public_sanitize,
        default_config_from_env=_public_default,
        build_ui_config=_public_ui_config,
    )

    monkeypatch.setattr(crawler_usecases, "overrides_store", lambda: public_store)
    monkeypatch.setattr(crawler_usecases, "build_ui_config", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "_read_overrides", lambda: {"browser": {"type": "chromium"}}, raising=False)

    assert crawler_usecases._load_ui_config() == sentinel


def test_plan_service_ignores_legacy_helper_monkeypatch_and_uses_public_store(monkeypatch) -> None:
    def public_read() -> dict[str, dict[str, str]]:
        return {"ui": {"active_plan_id": "plan-public"}}

    def public_write(_payload: object) -> None:
        return None

    def public_merge(base: dict[str, object], patch: dict[str, object]) -> dict[str, object]:
        return {**base, **patch}

    def _public_sanitize(cfg: dict[str, object]) -> dict[str, object]:
        return cfg

    def _public_default() -> dict[str, object]:
        return {}

    def _public_ui_config() -> dict[str, object]:
        return {}

    public_store = SimpleNamespace(
        read=public_read,
        write=public_write,
        deep_merge=public_merge,
        sanitize_ui_config_tree=_public_sanitize,
        default_config_from_env=_public_default,
        build_ui_config=_public_ui_config,
    )

    monkeypatch.setattr(crawler_usecases, "overrides_store", lambda: public_store)
    monkeypatch.setattr(crawler_usecases, "_read_overrides", lambda: {"ui": {"active_plan_id": "legacy"}}, raising=False)
    monkeypatch.setattr(crawler_usecases, "_write_overrides", lambda _payload: None, raising=False)
    monkeypatch.setattr(crawler_usecases, "_deep_merge", lambda base, patch: {"legacy": True, **base, **patch}, raising=False)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = crawler_usecases.CrawlerAdminUsecase(request)._plan_service()

    assert service.read_overrides is public_read
    assert service.write_overrides is public_write
    assert service.deep_merge is public_merge


def test_config_handler_deps_ignores_legacy_helper_monkeypatch_and_uses_public_store(monkeypatch) -> None:
    public_ui_config = {"ui": {"active_plan_id": "plan-public"}}

    def public_read() -> dict[str, dict[str, str]]:
        return {"ui": {"active_plan_id": "plan-public"}}

    def public_write(_payload: object) -> None:
        return None

    def public_merge(base: dict[str, object], patch: dict[str, object]) -> dict[str, object]:
        return {"merged_by": "public", **base, **patch}

    def public_sanitize(cfg: dict[str, object]) -> dict[str, object]:
        return {"sanitized_by": "public", **cfg}

    def public_default() -> dict[str, dict[str, str]]:
        return {"crawler": {"source": "public-default"}}

    def _public_ui_config() -> dict[str, object]:
        return public_ui_config

    public_store = SimpleNamespace(
        read=public_read,
        write=public_write,
        deep_merge=public_merge,
        sanitize_ui_config_tree=public_sanitize,
        default_config_from_env=public_default,
        build_ui_config=_public_ui_config,
    )

    monkeypatch.setattr(crawler_usecases, "overrides_store", lambda: public_store)
    monkeypatch.setattr(crawler_usecases, "build_ui_config", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "_read_overrides", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "_write_overrides", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "_deep_merge", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "_default_config_from_env", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "_sanitize_ui_config_tree", _fail_on_legacy_runtime_helper_access, raising=False)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    deps = crawler_usecases.CrawlerAdminUsecase(request)._config_handler_deps()
    context = deps.context
    service = deps.service

    assert deps.config_service is service
    assert context.read_overrides is public_read
    assert context.write_overrides is public_write
    assert context.deep_merge is public_merge
    assert context.sanitize_ui_config_tree is public_sanitize
    assert context.load_ui_config is public_store.build_ui_config
    assert service.read_overrides is public_read
    assert service.write_overrides is public_write
    assert service.deep_merge is public_merge
    assert service.sanitize_ui_config_tree is public_sanitize
    assert service.load_ui_config is public_store.build_ui_config
    assert service.default_config_from_env is public_default
    assert service.get_ui_config() == public_ui_config

    payload = asyncio.run(service.config_get())
    assert payload["data"]["ui"]["active_plan_id"] == "plan-public"
    assert payload["data"]["crawler"]["source"] == "public-default"


def test_service_factory_ignores_legacy_helper_monkeypatch_and_uses_public_store(monkeypatch) -> None:
    public_ui_config = {
        "planner": {"enabled": True, "cron": "7 8 * * *"},
        "browser": {"type": "firefox"},
    }

    def public_read() -> dict[str, dict[str, str]]:
        return {"ui": {"active_plan_id": "plan-public"}}

    def _public_write(_payload: object) -> None:
        return None

    def _public_merge(base: dict[str, object], patch: dict[str, object]) -> dict[str, object]:
        return {**base, **patch}

    def _public_sanitize(cfg: dict[str, object]) -> dict[str, object]:
        return cfg

    def _public_default() -> dict[str, object]:
        return {}

    def _public_ui_config() -> dict[str, object]:
        return public_ui_config

    public_store = SimpleNamespace(
        read=public_read,
        write=_public_write,
        deep_merge=_public_merge,
        sanitize_ui_config_tree=_public_sanitize,
        default_config_from_env=_public_default,
        build_ui_config=_public_ui_config,
    )

    monkeypatch.setattr(crawler_usecases, "overrides_store", lambda: public_store)
    monkeypatch.setattr(crawler_usecases, "build_ui_config", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "_read_overrides", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "_write_overrides", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "_deep_merge", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "_default_config_from_env", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "_sanitize_ui_config_tree", _fail_on_legacy_runtime_helper_access, raising=False)
    monkeypatch.setattr(crawler_usecases, "query_db_health", lambda config_snapshot: {"ok": False, "snapshot": config_snapshot})
    monkeypatch.setattr(crawler_usecases, "_load_web_access_report", lambda _request: {})
    monkeypatch.setattr(crawler_usecases, "query_cd2_health", lambda *_args, **_kwargs: {"cd2_ok": False})
    monkeypatch.setattr(crawler_usecases, "query_circuit_status", lambda: {"rows": []})
    monkeypatch.setattr(crawler_usecases, "query_subscription_status", lambda *_args, **_kwargs: {"rows": []})
    monkeypatch.setattr(crawler_usecases, "query_queue_status", lambda *_args, **_kwargs: {"rows": []})
    monkeypatch.setattr(crawler_usecases, "build_status_response", lambda **kwargs: kwargs["config_snapshot"])

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    factory = crawler_usecases.CrawlerAdminUsecase(request)._service_factory()
    run_service = factory.run_service()
    status_service = factory.status_service()

    assert factory.read_overrides is public_read
    assert run_service.read_overrides is public_read

    payload = asyncio.run(status_service.status(request=request))
    assert payload["data"]["cron_expr"] == "7 8 * * *"

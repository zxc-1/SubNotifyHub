from __future__ import annotations

import importlib
import operator
import sys

import pytest

LAZY_MODULES = {
    "web_access.asset_service",
    "web_access.gateway",
    "web_access.service",
}


def _clear_web_access_modules() -> None:
    for module_name in list(sys.modules):
        if module_name == "web_access" or module_name.startswith("web_access."):
            sys.modules.pop(module_name, None)


@pytest.fixture(autouse=True)
def _restore_web_access_modules_after_test():  # type: ignore[no-untyped-def]
    original_modules = {
        module_name: module for module_name, module in sys.modules.items() if module_name == "web_access" or module_name.startswith("web_access.")
    }
    yield
    _clear_web_access_modules()
    sys.modules.update(original_modules)


def _fresh_web_access():
    _clear_web_access_modules()
    return importlib.import_module("web_access")


def test_web_access_runtime_facade_import_and_dir_do_not_eager_load_runtime_modules() -> None:
    web_access = _fresh_web_access()

    assert LAZY_MODULES.isdisjoint(sys.modules)

    names = dir(web_access)

    assert {"AssetService", "PageGateway", "asset_service", "page_service"} <= set(names)
    assert LAZY_MODULES.isdisjoint(sys.modules)


def test_web_access_runtime_facade_unknown_attr_does_not_pollute_namespace() -> None:
    web_access = _fresh_web_access()

    with pytest.raises(AttributeError):
        operator.attrgetter("missing_export")(web_access)

    assert "missing_export" not in vars(web_access)
    assert LAZY_MODULES.isdisjoint(sys.modules)


def test_web_access_runtime_facade_keeps_asset_service_export_identity_stable() -> None:
    web_access = _fresh_web_access()

    assert web_access.AssetService is web_access.AssetService
    assert web_access.get_or_create_asset_service is web_access.get_or_create_asset_service

    child_module = importlib.import_module("web_access.asset_service")

    assert web_access.AssetService is child_module.AssetService
    assert web_access.get_or_create_asset_service is child_module.get_or_create_asset_service


@pytest.mark.parametrize(
    "first_export",
    [
        "AssetService",
        "get_or_create_asset_service",
        "PageGateway",
    ],
)
def test_web_access_runtime_facade_asset_service_singleton_is_order_independent(first_export: str) -> None:
    web_access = _fresh_web_access()

    getattr(web_access, first_export)
    from web_access import asset_service, page_service

    service_module = sys.modules["web_access.service"]

    assert asset_service is service_module.asset_service
    assert page_service is service_module.page_service
    assert not hasattr(asset_service, "__name__")
    assert not hasattr(page_service, "__name__")


def test_web_access_runtime_facade_star_import_exports_runtime_singletons() -> None:
    _clear_web_access_modules()
    namespace: dict[str, object] = {}

    exec("from web_access import *", namespace)
    service_module = importlib.import_module("web_access.service")

    assert namespace["asset_service"] is service_module.asset_service
    assert namespace["page_service"] is service_module.page_service
    assert not hasattr(namespace["asset_service"], "__name__")
    assert not hasattr(namespace["page_service"], "__name__")


def test_web_access_runtime_facade_from_import_wins_after_explicit_asset_child_import() -> None:
    web_access = _fresh_web_access()
    child_module = importlib.import_module("web_access.asset_service")

    assert web_access.asset_service is child_module

    from web_access import asset_service, page_service

    service_module = importlib.import_module("web_access.service")
    assert asset_service is service_module.asset_service
    assert page_service is service_module.page_service
    assert web_access.asset_service is child_module


def test_web_access_runtime_facade_star_import_wins_after_explicit_asset_child_import() -> None:
    web_access = _fresh_web_access()
    child_module = importlib.import_module("web_access.asset_service")
    namespace: dict[str, object] = {}

    exec("from web_access import *", namespace)

    service_module = importlib.import_module("web_access.service")
    assert namespace["asset_service"] is service_module.asset_service
    assert namespace["page_service"] is service_module.page_service
    assert web_access.asset_service is child_module


@pytest.mark.parametrize(
    "module_name",
    [
        "web_access.asset_service",
        "web_access.gateway",
        "web_access.service",
    ],
)
def test_web_access_runtime_facade_preserves_explicit_child_module_attrs(module_name: str) -> None:
    web_access = _fresh_web_access()
    child_module = importlib.import_module(module_name)
    child_attr = module_name.rsplit(".", maxsplit=1)[1]

    assert getattr(web_access, child_attr) is child_module


@pytest.mark.parametrize(
    "module_name",
    [
        "web_access.asset_service",
        "web_access.gateway",
        "web_access.service",
    ],
)
def test_web_access_runtime_facade_allows_explicit_child_import_after_facade_lookup(module_name: str) -> None:
    web_access = _fresh_web_access()

    operator.attrgetter("AssetService")(web_access)
    operator.attrgetter("PageGateway")(web_access)
    from web_access import asset_service, page_service

    service_module = sys.modules["web_access.service"]
    assert asset_service is service_module.asset_service
    assert page_service is service_module.page_service

    child_module = importlib.import_module(module_name)
    child_attr = module_name.rsplit(".", maxsplit=1)[1]

    assert getattr(web_access, child_attr) is child_module

    operator.attrgetter("PageGateway")(web_access)
    operator.attrgetter("AssetService")(web_access)

    assert getattr(web_access, child_attr) is child_module

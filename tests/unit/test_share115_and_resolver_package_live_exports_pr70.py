from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
RESOLVER_INIT = ROOT / "application/usecases/share_resolver/__init__.py"
DOMAIN_SHARE115_INIT = ROOT / "domain/share115/__init__.py"
INTEGRATIONS_SHARE115_INIT = ROOT / "integrations/share115/__init__.py"


def _load_module(module_name: str, file_path: Path, package_name: str, monkeypatch, extra_modules: dict[str, ModuleType]) -> ModuleType:
    module = ModuleType(module_name)
    module.__file__ = str(file_path)
    module.__package__ = package_name

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, module_name, module)
    for name, value in extra_modules.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def test_share115_and_resolver_packages_follow_live_exports(monkeypatch) -> None:
    application_pkg = ModuleType("application")
    application_pkg.__path__ = []  # type: ignore[attr-defined]
    usecases_pkg = ModuleType("application.usecases")
    usecases_pkg.__path__ = []  # type: ignore[attr-defined]
    resolver_pkg = ModuleType("application.usecases.share_resolver")
    resolver_pkg.__path__ = []  # type: ignore[attr-defined]
    resolver_usecase = ModuleType("application.usecases.share_resolver.usecase")
    resolver_usecase._resolve_tmdb_for_share = object()

    domain_pkg = ModuleType("domain")
    domain_pkg.__path__ = []  # type: ignore[attr-defined]
    domain_share115_pkg = ModuleType("domain.share115")
    domain_share115_pkg.__path__ = []  # type: ignore[attr-defined]
    domain_share115_url = ModuleType("domain.share115.url")
    domain_share115_url.build_share_url = object()
    domain_share115_url.default_share_host = object()
    domain_share115_url.normalize_share_host = object()
    domain_share115_url.parse_share_url = object()
    domain_share115_url.pick_share_host_from_url = object()

    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    integrations_share115_pkg = ModuleType("integrations.share115")
    integrations_share115_pkg.__path__ = []  # type: ignore[attr-defined]
    share115_client = ModuleType("integrations.share115.share115_client")
    share115_client.Share115Client = object()
    share115_resolve = ModuleType("integrations.share115.share115_resolve")
    share115_resolve.resolve_best_video_for_share = object()
    share115_url = ModuleType("integrations.share115.share115_url")
    share115_url.build_share_url = object()
    share115_url.normalize_share_host = object()
    share115_url.parse_share_url = object()
    share115_url.pick_share_host_from_url = object()

    extra = {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.usecase": resolver_usecase,
        "domain": domain_pkg,
        "domain.share115": domain_share115_pkg,
        "domain.share115.url": domain_share115_url,
        "integrations": integrations_pkg,
        "integrations.share115": integrations_share115_pkg,
        "integrations.share115.share115_client": share115_client,
        "integrations.share115.share115_resolve": share115_resolve,
        "integrations.share115.share115_url": share115_url,
    }

    resolver_init = _load_module(
        "application.usecases.share_resolver",
        RESOLVER_INIT,
        "application.usecases.share_resolver",
        monkeypatch,
        extra,
    )
    domain_share115_init = _load_module("domain.share115", DOMAIN_SHARE115_INIT, "domain.share115", monkeypatch, extra)
    integrations_share115_init = _load_module(
        "integrations.share115",
        INTEGRATIONS_SHARE115_INIT,
        "integrations.share115",
        monkeypatch,
        extra,
    )

    new_resolver = object()
    new_domain_parser = object()
    new_domain_builder = object()
    new_client = object()
    new_resolve = object()
    new_integration_parser = object()
    new_integration_builder = object()

    resolver_usecase._resolve_tmdb_for_share = new_resolver
    domain_share115_url.parse_share_url = new_domain_parser
    domain_share115_url.build_share_url = new_domain_builder
    share115_client.Share115Client = new_client
    share115_resolve.resolve_best_video_for_share = new_resolve
    share115_url.parse_share_url = new_integration_parser
    share115_url.build_share_url = new_integration_builder

    assert resolver_init._resolve_tmdb_for_share is new_resolver
    assert domain_share115_init.parse_share_url is new_domain_parser
    assert domain_share115_init.build_share_url is new_domain_builder
    assert integrations_share115_init.Share115Client is new_client
    assert integrations_share115_init.resolve_best_video_for_share is new_resolve
    assert integrations_share115_init.parse_share_url is new_integration_parser
    assert integrations_share115_init.build_share_url is new_integration_builder


def test_share115_client_treats_false_string_shared_http_setting_as_false(monkeypatch) -> None:
    settings = ModuleType("settings")
    settings.SHARE115_USE_SHARED_HTTP_CLIENT = "false"

    class _FakeSettings:
        SHARE115_USE_SHARED_HTTP_CLIENT = "false"

    monkeypatch.setattr("integrations.share115.share115_client.get_settings", lambda: _FakeSettings(), raising=False)

    from integrations.share115.share115_client import Share115Client

    client = Share115Client(cookie="cookie")

    assert client._use_shared_http is False


def test_share115_and_resolver_package_sources_do_not_keep_static_re_exports() -> None:
    assert "from .usecase import _resolve_tmdb_for_share" not in RESOLVER_INIT.read_text(encoding="utf-8")
    assert "from .url import (" not in DOMAIN_SHARE115_INIT.read_text(encoding="utf-8")
    source = INTEGRATIONS_SHARE115_INIT.read_text(encoding="utf-8")
    assert "from .share115_client import Share115Client" not in source
    assert "from .share115_resolve import resolve_best_video_for_share" not in source
    assert "from .share115_url import (" not in source

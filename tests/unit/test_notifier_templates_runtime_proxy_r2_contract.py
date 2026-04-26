from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES_INIT = ROOT / "notifier/templates/__init__.py"


class _FakeRegistry:
    def __init__(self) -> None:
        self.renderers: dict[str, object] = {}

    def register(self, name: str):
        key = str(name or "").strip().lower()

        def _wrap(fn):
            self.renderers[key] = fn
            return fn

        return _wrap

    def get(self, name: str):
        key = str(name or "").strip().lower()
        return self.renderers.get(key)


class _ExplodingRegistry(_FakeRegistry):
    def register(self, name: str):
        raise AssertionError("builtin renderer 必须通过 registry 模块的 live register 导出注册")


def _load_module(
    module_name: str,
    file_path: Path,
    package_name: str,
    monkeypatch,
    extra_modules: dict[str, ModuleType],
) -> ModuleType:
    module = ModuleType(module_name)
    module.__file__ = str(file_path)
    module.__package__ = package_name
    module.__path__ = []  # type: ignore[attr-defined]

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, module_name, module)
    for name, value in extra_modules.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def test_template_renderer_proxy_re_registers_builtin_via_live_register_export(monkeypatch) -> None:
    notifier_pkg = ModuleType("notifier")
    notifier_pkg.__path__ = []  # type: ignore[attr-defined]
    templates_pkg = ModuleType("notifier.templates")
    templates_pkg.__path__ = []  # type: ignore[attr-defined]

    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    core_exceptions = ModuleType("core.exceptions")
    core_exceptions.__path__ = []  # type: ignore[attr-defined]
    base_exceptions = ModuleType("core.exceptions.base")
    base_exceptions.ConfigurationError = RuntimeError

    settings_pkg = ModuleType("settings")
    settings_pkg.__path__ = []  # type: ignore[attr-defined]
    settings_runtime = ModuleType("settings.runtime")
    settings_runtime.get_settings = lambda: SimpleNamespace(TEMPLATE_RENDERER="zh_cn")

    domain_pkg = ModuleType("domain")
    domain_pkg.__path__ = []  # type: ignore[attr-defined]
    domain_models = ModuleType("domain.models")
    for name in ["LocalMeta", "MediaInfo", "NfoMeta", "TmdbMeta"]:
        setattr(domain_models, name, type(name, (), {}))

    registry_mod = ModuleType("notifier.templates.registry")
    initial_registry = _FakeRegistry()
    registry_mod.default_registry = initial_registry

    register_calls: list[str] = []

    def _register(name: str):
        key = str(name or "").strip().lower()
        register_calls.append(key)

        def _wrap(fn):
            registry_mod.default_registry.renderers[key] = fn
            return fn

        return _wrap

    registry_mod.register = _register

    zh_cn_mod = ModuleType("notifier.templates.zh_cn")
    zh_cn_mod.render_notification = lambda *args, **kwargs: "old-zh"

    extra = {
        "notifier": notifier_pkg,
        "notifier.templates": templates_pkg,
        "notifier.templates.registry": registry_mod,
        "notifier.templates.zh_cn": zh_cn_mod,
        "settings": settings_pkg,
        "settings.runtime": settings_runtime,
        "core": core_pkg,
        "core.exceptions": core_exceptions,
        "core.exceptions.base": base_exceptions,
        "domain": domain_pkg,
        "domain.models": domain_models,
    }

    templates_init = _load_module("notifier.templates", TEMPLATES_INIT, "notifier.templates", monkeypatch, extra)

    replacement_registry = _ExplodingRegistry()
    registry_mod.default_registry = replacement_registry
    settings_runtime.get_settings = lambda: SimpleNamespace(TEMPLATE_RENDERER="missing")
    zh_cn_mod.render_notification = lambda *args, **kwargs: "new-zh"

    assert templates_init.renderer.render(None, None, None, False, None) == "new-zh"
    assert register_calls[-1] == "zh_cn"
    assert replacement_registry.get("zh_cn") is not None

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


def _load_module(module_name: str, file_path: Path, package_name: str, monkeypatch, extra_modules: dict[str, ModuleType]) -> ModuleType:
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


def test_notifier_templates_package_uses_runtime_settings_registry_and_template(monkeypatch) -> None:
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

    notifier_models = ModuleType("notifier.models")
    for name in ["LocalMeta", "MediaInfo", "NfoMeta", "TmdbMeta"]:
        setattr(notifier_models, name, type(name, (), {}))

    registry_mod = ModuleType("notifier.templates.registry")
    registry_mod.default_registry = _FakeRegistry()
    registry_mod.register = lambda name: registry_mod.default_registry.register(name)

    zh_cn_mod = ModuleType("notifier.templates.zh_cn")
    zh_cn_mod.render_notification = lambda *args, **kwargs: "old-zh"

    extra = {
        "notifier": notifier_pkg,
        "notifier.templates": templates_pkg,
        "notifier.models": notifier_models,
        "notifier.templates.registry": registry_mod,
        "notifier.templates.zh_cn": zh_cn_mod,
        "settings": settings_pkg,
        "settings.runtime": settings_runtime,
        "core": core_pkg,
        "core.exceptions": core_exceptions,
        "core.exceptions.base": base_exceptions,
    }

    templates_init = _load_module("notifier.templates", TEMPLATES_INIT, "notifier.templates", monkeypatch, extra)

    new_registry = _FakeRegistry()
    new_registry.register("custom")(lambda *args, **kwargs: "custom-render")
    registry_mod.default_registry = new_registry
    settings_runtime.get_settings = lambda: SimpleNamespace(TEMPLATE_RENDERER="missing")
    zh_cn_mod.render_notification = lambda *args, **kwargs: "new-zh"

    assert templates_init.default_registry is new_registry
    assert templates_init.register is registry_mod.register
    assert templates_init.renderer.render(None, None, None, False, None) == "new-zh"

    settings_runtime.get_settings = lambda: SimpleNamespace(TEMPLATE_RENDERER="custom")
    assert templates_init.renderer.render(None, None, None, False, None) == "custom-render"


def test_notifier_templates_package_source_does_not_keep_static_runtime_imports() -> None:
    source = TEMPLATES_INIT.read_text(encoding="utf-8")

    assert "from settings.runtime import get_settings" not in source
    assert "from . import zh_cn" not in source
    assert "from .registry import default_registry, register" not in source
    assert 'registry.register("zh_cn")(_render_zh_cn)' not in source
    assert '_registry_module().register("zh_cn")(_render_zh_cn)' in source

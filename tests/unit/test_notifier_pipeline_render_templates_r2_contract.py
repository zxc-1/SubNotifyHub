from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PIPELINE_RENDER = ROOT / "notifier/service/pipeline_render.py"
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


class _FakeBizLogger:
    def entry(self, **kwargs):
        class _Ctx:
            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, exc_type, exc, tb):
                return False

        return _Ctx()

    def step(self, *args, **kwargs) -> None:
        return None

    def ok(self, *args, **kwargs) -> None:
        return None

    def fail(self, *args, **kwargs) -> None:
        return None


class _RenderedContext:
    def __init__(self, **kwargs) -> None:
        self.__dict__.update(kwargs)


class _Ctx:
    def __init__(self) -> None:
        self.local_meta = SimpleNamespace(title="demo", media_type="movie")
        self.tmdb_meta = SimpleNamespace(tmdb_id=123)
        self.mediainfo = None
        self.is_adult = False
        self.nfo_meta = None

    def model_dump(self, exclude=None):
        return {
            "local_meta": self.local_meta,
            "tmdb_meta": self.tmdb_meta,
            "mediainfo": self.mediainfo,
            "is_adult": self.is_adult,
            "nfo_meta": self.nfo_meta,
        }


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


def test_pipeline_render_step_falls_back_to_builtin_renderer_via_template_proxy(monkeypatch) -> None:
    notifier_pkg = ModuleType("notifier")
    notifier_pkg.__path__ = []  # type: ignore[attr-defined]
    templates_pkg = ModuleType("notifier.templates")
    templates_pkg.__path__ = []  # type: ignore[attr-defined]
    service_pkg = ModuleType("notifier.service")
    service_pkg.__path__ = []  # type: ignore[attr-defined]

    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    core_exceptions = ModuleType("core.exceptions")
    core_exceptions.__path__ = []  # type: ignore[attr-defined]
    base_exceptions = ModuleType("core.exceptions.base")
    base_exceptions.ConfigurationError = RuntimeError
    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda name: _FakeBizLogger()

    settings_pkg = ModuleType("settings")
    settings_pkg.__path__ = []  # type: ignore[attr-defined]
    settings_runtime = ModuleType("settings.runtime")
    settings_runtime.get_settings = lambda: SimpleNamespace(TEMPLATE_RENDERER="zh_cn")

    domain_pkg = ModuleType("domain")
    domain_pkg.__path__ = []  # type: ignore[attr-defined]
    domain_models = ModuleType("domain.models")
    for name in ["LocalMeta", "MediaInfo", "NfoMeta", "TmdbMeta"]:
        setattr(domain_models, name, type(name, (), {}))
    domain_events = ModuleType("domain.events")
    domain_events.EnrichedContext = object
    domain_events.RenderedContext = _RenderedContext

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
    zh_cn_mod.render_notification = lambda *args, **kwargs: "old-pipeline-zh"

    extra = {
        "notifier": notifier_pkg,
        "notifier.templates": templates_pkg,
        "notifier.service": service_pkg,
        "notifier.templates.registry": registry_mod,
        "notifier.templates.zh_cn": zh_cn_mod,
        "settings": settings_pkg,
        "settings.runtime": settings_runtime,
        "core": core_pkg,
        "core.exceptions": core_exceptions,
        "core.exceptions.base": base_exceptions,
        "core.logging": core_logging,
        "domain": domain_pkg,
        "domain.models": domain_models,
        "domain.events": domain_events,
    }

    templates_init = _load_module("notifier.templates", TEMPLATES_INIT, "notifier.templates", monkeypatch, extra)
    extra["notifier.templates"] = templates_init
    pipeline_render = _load_module(
        "notifier.service.pipeline_render",
        PIPELINE_RENDER,
        "notifier.service",
        monkeypatch,
        extra,
    )

    replacement_registry = _ExplodingRegistry()
    registry_mod.default_registry = replacement_registry
    settings_runtime.get_settings = lambda: SimpleNamespace(TEMPLATE_RENDERER="missing")
    zh_cn_mod.render_notification = lambda *args, **kwargs: "new-pipeline-zh"

    result = asyncio.run(pipeline_render.render_step(_Ctx()))

    assert result is not None
    assert result.text == "new-pipeline-zh"
    assert register_calls[-1] == "zh_cn"
    assert replacement_registry.get("zh_cn") is not None

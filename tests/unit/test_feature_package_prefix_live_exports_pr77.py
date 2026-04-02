from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]


class _Registry:
    def __init__(self) -> None:
        self.calls: list[tuple[object, object, str]] = []

    def add_prefix(self, prefix, handler, *, name: str) -> None:
        self.calls.append((prefix, handler, name))


def _load_package_with_fake_prefix_module(
    monkeypatch,
    *,
    package_name: str,
    module_path: Path,
    prefix_attr: str,
):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    feature_registry = ModuleType("tg_bot.app.feature_registry")
    feature_registry.CallbackRegistry = object()
    feature_registry.CommandRegistry = object()
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    feature_pkg = ModuleType(package_name.rsplit(".", 1)[0])
    feature_pkg.__path__ = []  # type: ignore[attr-defined]
    package = ModuleType(package_name)
    package.__file__ = str(module_path)
    package.__package__ = package_name
    package.__path__ = []  # type: ignore[attr-defined]

    callbacks_prefixes = ModuleType("tg_bot.callbacks.prefixes")
    callbacks_prefixes.CBPrefix = SimpleNamespace(**{prefix_attr: object()})

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.app", app_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.app.feature_registry", feature_registry)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, package_name, package)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks.prefixes", callbacks_prefixes)

    exec(compile(module_path.read_text(encoding="utf-8"), str(module_path), "exec"), package.__dict__)
    return package, callbacks_prefixes


def test_type_hub_package_prefix_uses_live_prefix_module(monkeypatch) -> None:
    module_path = ROOT / "tg_bot/features/type_hub/__init__.py"
    source = module_path.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source

    package, prefixes = _load_package_with_fake_prefix_module(
        monkeypatch,
        package_name="tg_bot.features.type_hub",
        module_path=module_path,
        prefix_attr="TYPE_HUB",
    )

    new_prefix = object()
    prefixes.CBPrefix = SimpleNamespace(TYPE_HUB=new_prefix)

    reg = _Registry()
    package.register_callbacks(reg)

    assert package.TYPE_HUB_CB_PREFIX is new_prefix
    assert reg.calls[0][0] is new_prefix


def test_crawler_package_prefix_uses_live_prefix_module(monkeypatch) -> None:
    module_path = ROOT / "tg_bot/features/crawler/__init__.py"
    source = module_path.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source

    package, prefixes = _load_package_with_fake_prefix_module(
        monkeypatch,
        package_name="tg_bot.features.crawler",
        module_path=module_path,
        prefix_attr="CRAWLER",
    )

    new_prefix = object()
    prefixes.CBPrefix = SimpleNamespace(CRAWLER=new_prefix)

    reg = _Registry()
    package.register_callbacks(reg)

    assert package.CB_PREFIX is new_prefix
    assert reg.calls[0][0] is new_prefix


def test_hdhive_package_prefix_uses_live_prefix_module(monkeypatch) -> None:
    module_path = ROOT / "tg_bot/features/hdhive/__init__.py"
    source = module_path.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source

    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda *_args, **_kwargs: SimpleNamespace(detail=lambda *a, **k: None)

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "core", core_pkg)
    monkeypatch.setitem(sys_modules, "core.logging", core_logging)

    package, prefixes = _load_package_with_fake_prefix_module(
        monkeypatch,
        package_name="tg_bot.features.hdhive",
        module_path=module_path,
        prefix_attr="HDHIVE",
    )

    new_prefix = object()
    prefixes.CBPrefix = SimpleNamespace(HDHIVE=new_prefix)

    reg = _Registry()
    package.register_callbacks(reg)

    assert package.HDHIVE_CB_PREFIX is new_prefix
    assert reg.calls[0][0] is new_prefix

from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]


class _Registry:
    def __init__(self) -> None:
        self.calls: list[tuple[object, object, str]] = []

    def add_prefix(self, prefix, handler, *, name: str) -> None:
        self.calls.append((prefix, handler, name))


def _load_package_with_fake_service(
    monkeypatch,
    *,
    package_name: str,
    module_path: Path,
    prefix_name: str,
    extra_modules: dict[str, ModuleType] | None = None,
) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    feature_pkg = ModuleType(package_name.rsplit(".", 1)[0])
    feature_pkg.__path__ = []  # type: ignore[attr-defined]
    package = ModuleType(package_name)
    package.__file__ = str(module_path)
    package.__package__ = package_name
    package.__path__ = []  # type: ignore[attr-defined]

    service = ModuleType(f"{package_name}.service")
    setattr(service, prefix_name, object())

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, package_name, package)
    monkeypatch.setitem(sys_modules, f"{package_name}.service", service)
    for name, module in (extra_modules or {}).items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(module_path.read_text(encoding="utf-8"), str(module_path), "exec"), package.__dict__)
    return package, service


def test_account_package_prefix_uses_live_callbacks_export(monkeypatch) -> None:
    module_path = ROOT / "tg_bot/features/account/__init__.py"
    source = module_path.read_text(encoding="utf-8")

    assert "from .service import ACC_CB_PREFIX" not in source
    assert 'import_module("tg_bot.features.account.callbacks")' in source

    callbacks = ModuleType("tg_bot.features.account.callbacks")
    callbacks.ACC_CB_PREFIX = object()
    package, service = _load_package_with_fake_service(
        monkeypatch,
        package_name="tg_bot.features.account",
        module_path=module_path,
        prefix_name="ACC_CB_PREFIX",
        extra_modules={"tg_bot.features.account.callbacks": callbacks},
    )

    new_prefix = object()
    service.ACC_CB_PREFIX = new_prefix
    callbacks.ACC_CB_PREFIX = new_prefix

    assert package.ACC_CB_PREFIX is new_prefix


def test_http_other_package_prefix_uses_live_callbacks_export(monkeypatch) -> None:
    module_path = ROOT / "tg_bot/features/http_other/__init__.py"
    source = module_path.read_text(encoding="utf-8")

    assert "from .service import HTTP_OTHER_CB_PREFIX" not in source
    assert 'import_module("tg_bot.features.http_other.callbacks")' in source

    callbacks = ModuleType("tg_bot.features.http_other.callbacks")
    callbacks.HTTP_OTHER_CB_PREFIX = object()

    package, service = _load_package_with_fake_service(
        monkeypatch,
        package_name="tg_bot.features.http_other",
        module_path=module_path,
        prefix_name="HTTP_OTHER_CB_PREFIX",
        extra_modules={"tg_bot.features.http_other.callbacks": callbacks},
    )

    new_prefix = object()
    service.HTTP_OTHER_CB_PREFIX = new_prefix
    callbacks.HTTP_OTHER_CB_PREFIX = new_prefix

    assert package.HTTP_OTHER_CB_PREFIX is new_prefix

    reg = _Registry()
    package.register_callbacks(reg)

    assert reg.calls[0][0] is new_prefix

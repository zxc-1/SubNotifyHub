from __future__ import annotations

import pytest

from core.plugins.loader import _invoke_register
from core.plugins.registry import PluginRegistry


class _RegisterWithInternalTypeError:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def __call__(self, *, registry, app=None, settings=None):
        self.calls.append({"registry": registry, "app": app, "settings": settings})
        raise TypeError("plugin register internal typeerror")


def test_invoke_register_does_not_mask_internal_typeerror_as_signature_fallback() -> None:
    fn = _RegisterWithInternalTypeError()
    registry = PluginRegistry()

    with pytest.raises(TypeError, match="plugin register internal typeerror"):
        _invoke_register(
            fn,
            registry=registry,
            app=None,
            settings=object(),
            module_name="plugin.demo",
        )

    assert len(fn.calls) == 1


class _LegacySignatureRegister:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []

    def __call__(self, registry):
        self.calls.append((registry,))


def test_invoke_register_still_allows_legacy_signature_fallback() -> None:
    fn = _LegacySignatureRegister()
    registry = PluginRegistry()

    _invoke_register(fn, registry=registry, app=None, settings=object(), module_name="plugin.demo")

    assert fn.calls == [(registry,)]


class _FallbackInternalTypeErrorRegister:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self._first = True

    def __call__(self, registry, app=None, settings=None):
        self.calls.append(("kw", registry))
        if self._first:
            self._first = False
            raise TypeError("missing required positional argument")
        raise TypeError("plugin fallback internal typeerror")


def test_invoke_register_does_not_mask_internal_typeerror_in_keyword_fallback() -> None:
    fn = _FallbackInternalTypeErrorRegister()
    registry = PluginRegistry()

    with pytest.raises(TypeError, match="plugin fallback internal typeerror"):
        _invoke_register(fn, registry=registry, app=None, settings=object(), module_name="plugin.demo")

    assert fn.calls == [("kw", registry), ("kw", registry)]


class _StrictLegacyRegister:
    def __init__(self) -> None:
        self.calls: list[tuple[object | None, object | None, object | None, object]] = []

    def __call__(self, registry, *, app=None, settings=None):
        self.calls.append((registry, app, settings, None))
        return None


def test_invoke_register_keeps_legacy_keyword_fallback() -> None:
    fn = _StrictLegacyRegister()
    registry = PluginRegistry()

    _invoke_register(fn, registry=registry, app=None, settings=object(), module_name="plugin.demo")

    assert len(fn.calls) == 1
    assert fn.calls[0][0] is registry


def test_invoke_register_var_keyword_receives_runtime_kwargs() -> None:
    seen: dict[str, object] = {}

    def register(**kwargs: object) -> None:
        seen.update(kwargs)

    registry = PluginRegistry()
    settings = object()

    _invoke_register(register, registry=registry, app=None, settings=settings, module_name="plugin.demo")

    assert seen["registry"] is registry
    assert seen["settings"] is settings
    assert seen["module"] == "plugin.demo"

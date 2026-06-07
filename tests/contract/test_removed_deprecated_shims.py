from __future__ import annotations

import importlib

import pytest

REMOVED_DEPRECATED_SHIMS = (
    "settings._legacy_all",
    "core.logging_setup",
    "core.bizlogger_adapter",
    "core.env_store",
    "notifier.config",
    "notifier.models",
    "notifier.services",
    "notifier.security",
)


@pytest.mark.parametrize("module_name", REMOVED_DEPRECATED_SHIMS)
def test_removed_deprecated_shims_stay_unimportable(module_name: str) -> None:
    """已退场的 deprecated shim 必须保持不可导入。"""
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(module_name)

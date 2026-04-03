from __future__ import annotations

import importlib
from pathlib import Path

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

ACTIVE_LEDGER_PATH = Path("docs/compatibility-debt-ledger.md")

REMOVED_SHIM_PATH_MARKERS = (
    "settings/_legacy_all.py",
    "core/logging_setup.py",
    "notifier/config.py",
)


@pytest.mark.parametrize("module_name", REMOVED_DEPRECATED_SHIMS)
def test_removed_deprecated_shims_stay_unimportable(module_name: str) -> None:
    """已退场的 deprecated shim 必须保持不可导入。"""
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(module_name)


def test_active_ledger_does_not_list_removed_shims_as_active() -> None:
    """active ledger 主表不应继续把已退场 shim 记成活跃对象。"""
    active = ACTIVE_LEDGER_PATH.read_text(encoding="utf-8")

    for marker in REMOVED_SHIM_PATH_MARKERS:
        assert marker not in active

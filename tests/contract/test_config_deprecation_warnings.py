"""Property test: Deprecated Config Module Warning.

**Property 2: Deprecated Module Warning**
*For any* import from a deprecated config module (`notifier.config`, `notifier.settings`,
`notifier.settings.all`), the import SHALL emit a `DeprecationWarning`.

**Validates: Requirements 3.1, 3.2, 3.3, 6.3**

Feature: config-cleanup, Property 2: Deprecated Module Warning
"""
from __future__ import annotations

import importlib
import sys
import warnings

import pytest

# List of all deprecated config modules and their expected warning messages
DEPRECATED_CONFIG_MODULES = [
    ("notifier.config", "notifier.config is deprecated"),
    ("notifier.settings", "notifier.settings is deprecated"),
    ("notifier.settings.all", "notifier.settings.all is deprecated"),
]


@pytest.mark.parametrize(
    "module_name,expected_warning_substr",
    DEPRECATED_CONFIG_MODULES,
    ids=[m[0] for m in DEPRECATED_CONFIG_MODULES],
)
def test_config_module_emits_deprecation_warning(module_name: str, expected_warning_substr: str):
    """Property 2: Deprecated config modules SHALL emit DeprecationWarning on import.
    
    Feature: config-cleanup, Property 2: Deprecated Module Warning
    Validates: Requirements 3.1, 3.2, 3.3, 6.3
    """
    # Remove the module from cache to ensure fresh import triggers warning
    if module_name in sys.modules:
        del sys.modules[module_name]
    
    # Capture warnings during import
    with warnings.catch_warnings(record=True) as caught_warnings:
        warnings.simplefilter("always", DeprecationWarning)
        importlib.import_module(module_name)
    
    # Filter for DeprecationWarning
    deprecation_warnings = [
        w for w in caught_warnings 
        if issubclass(w.category, DeprecationWarning)
    ]
    
    assert len(deprecation_warnings) >= 1, (
        f"Expected DeprecationWarning when importing {module_name}, "
        f"but got {len(deprecation_warnings)} deprecation warnings"
    )
    
    # Check that at least one warning contains the expected message
    warning_messages = [str(w.message) for w in deprecation_warnings]
    assert any(expected_warning_substr in msg for msg in warning_messages), (
        f"Expected warning containing '{expected_warning_substr}', "
        f"but got: {warning_messages}"
    )

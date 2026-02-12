"""Property test: Import Path Equivalence.

**Property 1: Import Path Equivalence (Round-Trip)**
*For any* symbol exported from `core.bootstrap`, importing it via `core.bootstrap`
and via `bootstrap.bootstrap_app_factory` SHALL resolve to the identical object.

**Validates: Requirements 5.2, 7.3**

Feature: compat-layer-cleanup, Property 1: Import Path Equivalence
"""
from __future__ import annotations

import pytest


def test_create_app_import_path_equivalence():
    """Property 1: Import paths for create_app SHALL resolve to identical object.
    
    Feature: compat-layer-cleanup, Property 1: Import Path Equivalence
    Validates: Requirements 5.2, 7.3
    """
    # Import from the public API path (core.bootstrap)
    from core.bootstrap import create_app as create_app_public
    
    # Import from the canonical implementation path (bootstrap.bootstrap_app_factory)
    from bootstrap.bootstrap_app_factory import create_app as create_app_canonical
    
    # Both imports MUST resolve to the exact same function object
    assert create_app_public is create_app_canonical, (
        "create_app imported from core.bootstrap and bootstrap.bootstrap_app_factory "
        "should be the identical object (same id), but they differ.\n"
        f"core.bootstrap.create_app id: {id(create_app_public)}\n"
        f"bootstrap.bootstrap_app_factory.create_app id: {id(create_app_canonical)}"
    )


def test_core_bootstrap_exports_only_create_app():
    """Verify core.bootstrap only exports create_app (minimal public API).
    
    Feature: compat-layer-cleanup, Property 1: Import Path Equivalence
    Validates: Requirements 5.2
    """
    import core.bootstrap as cb
    
    # __all__ should only contain create_app
    assert hasattr(cb, "__all__"), "core.bootstrap should define __all__"
    assert cb.__all__ == ["create_app"], (
        f"core.bootstrap.__all__ should be ['create_app'], got {cb.__all__}"
    )


def test_core_bootstrap_no_deprecation_warning():
    """Verify core.bootstrap does NOT emit deprecation warning (it's the stable API).
    
    Feature: compat-layer-cleanup, Property 1: Import Path Equivalence
    Validates: Requirements 5.3
    """
    import importlib
    import sys
    import warnings
    
    # Remove from cache to ensure fresh import
    module_name = "core.bootstrap"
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
    
    assert len(deprecation_warnings) == 0, (
        f"core.bootstrap should NOT emit DeprecationWarning (it's the stable public API), "
        f"but got {len(deprecation_warnings)} warnings: "
        f"{[str(w.message) for w in deprecation_warnings]}"
    )

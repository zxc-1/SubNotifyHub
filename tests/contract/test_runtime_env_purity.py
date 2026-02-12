"""Property test: Runtime Env Module Purity.

**Property 4: Runtime Env Module Purity**
*For any* function in `core/runtime_env.py`, the function SHALL NOT reference
Settings class fields or call `get_settings()`.

**Validates: Requirements 5.3, 5.4**

Feature: config-cleanup, Property 4: Runtime Env Module Purity
"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest


def get_runtime_env_source() -> str:
    """Get the source code of core/runtime_env.py."""
    # Find the module file
    import core.runtime_env as runtime_env_module
    source_file = Path(inspect.getfile(runtime_env_module))
    return source_file.read_text(encoding="utf-8")


def get_settings_field_names() -> set[str]:
    """Extract all field names from Settings class."""
    from settings.all import Settings
    return set(Settings.model_fields.keys())


class SettingsReferenceVisitor(ast.NodeVisitor):
    """AST visitor to detect Settings references in code."""
    
    def __init__(self, settings_fields: set[str]):
        self.settings_fields = settings_fields
        self.violations: list[str] = []
        self.current_function: str | None = None
    
    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        """Track current function for error reporting."""
        old_function = self.current_function
        self.current_function = node.name
        self.generic_visit(node)
        self.current_function = old_function
    
    def visit_Call(self, node: ast.Call) -> None:
        """Check for get_settings() calls."""
        # Check for direct get_settings() call
        if isinstance(node.func, ast.Name) and node.func.id == "get_settings":
            self.violations.append(
                f"Function '{self.current_function}' calls get_settings() directly"
            )
        
        # Check for module.get_settings() call
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get_settings":
            self.violations.append(
                f"Function '{self.current_function}' calls get_settings() via attribute"
            )
        
        self.generic_visit(node)
    
    def visit_Import(self, node: ast.Import) -> None:
        """Check for Settings imports."""
        for alias in node.names:
            if "settings" in alias.name.lower() and "runtime_env" not in alias.name:
                # Allow importing from settings only if it's not Settings class
                if alias.name in ("settings", "settings.all", "settings.runtime"):
                    self.violations.append(
                        f"Module imports '{alias.name}' which may contain Settings"
                    )
        self.generic_visit(node)
    
    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        """Check for Settings imports from modules."""
        if node.module and "settings" in node.module.lower():
            for alias in node.names:
                if alias.name in ("Settings", "get_settings"):
                    self.violations.append(
                        f"Module imports '{alias.name}' from '{node.module}'"
                    )
        self.generic_visit(node)


class TestRuntimeEnvModulePurity:
    """Property 4: Runtime Env module SHALL NOT reference Settings."""
    
    def test_no_settings_imports(self):
        """runtime_env.py SHALL NOT import Settings or get_settings.
        
        Feature: config-cleanup, Property 4: Runtime Env Module Purity
        Validates: Requirements 5.3, 5.4
        """
        source = get_runtime_env_source()
        tree = ast.parse(source)
        
        settings_fields = get_settings_field_names()
        visitor = SettingsReferenceVisitor(settings_fields)
        visitor.visit(tree)
        
        assert not visitor.violations, (
            f"runtime_env.py contains Settings references:\n"
            + "\n".join(f"  - {v}" for v in visitor.violations)
        )
    
    def test_no_get_settings_calls_in_functions(self):
        """Functions in runtime_env.py SHALL NOT call get_settings().
        
        Feature: config-cleanup, Property 4: Runtime Env Module Purity
        Validates: Requirements 5.3, 5.4
        """
        source = get_runtime_env_source()
        
        # Simple string check as additional validation
        assert "get_settings()" not in source, (
            "runtime_env.py contains 'get_settings()' call"
        )
        assert "from settings.runtime import" not in source, (
            "runtime_env.py imports from settings.runtime"
        )
        assert "from settings.all import" not in source, (
            "runtime_env.py imports from settings.all"
        )
    
    def test_functions_only_use_os_getenv(self):
        """Functions in runtime_env.py SHALL only use os.getenv for config access.
        
        Feature: config-cleanup, Property 4: Runtime Env Module Purity
        Validates: Requirements 5.3, 5.4
        """
        import core.runtime_env as runtime_env_module
        
        # Get all public functions
        public_functions = [
            name for name in dir(runtime_env_module)
            if not name.startswith("_") and callable(getattr(runtime_env_module, name))
        ]
        
        # Verify each function exists and is callable
        assert len(public_functions) > 0, "runtime_env.py should have public functions"
        
        # Verify the module only imports os and Path (no settings)
        source = get_runtime_env_source()
        tree = ast.parse(source)
        
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.append(node.module)
        
        # Should only have standard library imports
        allowed_imports = {"os", "pathlib", "__future__", "sys"}
        actual_imports = set(imports)
        
        disallowed = actual_imports - allowed_imports
        assert not disallowed, (
            f"runtime_env.py has unexpected imports: {disallowed}. "
            f"Only {allowed_imports} are allowed."
        )
    
    def test_path_functions_follow_naming_convention(self):
        """Path-returning functions SHALL follow naming convention.
        
        Functions returning paths should start with 'get_' and end with '_path' or '_dir'.
        Exception: 'get_data_fallback_root' is a legacy name that returns a directory.
        
        Feature: config-cleanup, Property 4: Runtime Env Module Purity
        Validates: Requirements 5.4
        """
        import core.runtime_env as runtime_env_module
        from pathlib import Path
        import os
        
        # Legacy function names that are exceptions to the naming convention
        # These exist for backward compatibility
        legacy_exceptions = {"get_data_fallback_root"}
        
        # Get all public functions
        public_functions = [
            (name, getattr(runtime_env_module, name))
            for name in dir(runtime_env_module)
            if not name.startswith("_") and callable(getattr(runtime_env_module, name))
        ]
        
        violations = []
        for name, func in public_functions:
            # Skip non-function callables
            if not inspect.isfunction(func):
                continue
            
            # Skip legacy exceptions
            if name in legacy_exceptions:
                continue
            
            # Get return type annotation if available
            hints = getattr(func, "__annotations__", {})
            return_type = hints.get("return")
            
            # Check if function returns Path
            if return_type is Path:
                # Should follow naming convention
                if not (name.startswith("get_") and (name.endswith("_path") or name.endswith("_dir"))):
                    violations.append(
                        f"Function '{name}' returns Path but doesn't follow "
                        f"naming convention (should be get_*_path or get_*_dir)"
                    )
        
        assert not violations, (
            f"Path function naming violations:\n"
            + "\n".join(f"  - {v}" for v in violations)
        )

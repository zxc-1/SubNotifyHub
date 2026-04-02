"""Property test: Deprecated shim retire gate.

**Property: Removed deprecated shim imports SHALL stay absent from the repo**
*For the whole repository*, real imports of removed deprecated shims SHALL NOT
appear in `runtime / tools / scripts / tests`.
"""

from __future__ import annotations

from pathlib import Path

from tools.audit_deprecated_shim_surface import collect_surface

PROJECT_ROOT = Path(__file__).resolve().parents[2]

BLOCKED_ZONES = {"runtime", "tools", "scripts", "tests"}


def _actual_imports():
    return collect_surface(PROJECT_ROOT)["actual_imports"]


def _render_records(records) -> str:
    return "\n".join(
        f"  - [{item.category}] {item.path}:{item.line} {item.module} ({item.mechanism}) :: {item.snippet}"
        for item in records
    )


def test_deprecated_shim_actual_imports_stay_out_of_runtime_tooling() -> None:
    """真实旧 shim 导入不得重新流回仓内任何代码路径。"""
    violations = [item for item in _actual_imports() if item.category in BLOCKED_ZONES]

    assert not violations, "deprecated shim 真导入重新流回主干/工具链：\n" + _render_records(violations)

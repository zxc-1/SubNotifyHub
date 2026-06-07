from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "tools" / "baselines" / "broad_exception_paths.txt"
NO_BROAD_EXCEPTION_CONTRACT = ROOT / "tests" / "contract" / "test_no_broad_exception_outside_boundaries.py"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_r4d_dashboard_health_and_sqlite_are_scanned_by_broad_exception_contract() -> None:
    baseline = _read(BASELINE)
    contract = _read(NO_BROAD_EXCEPTION_CONTRACT)

    assert "services/dashboard/usecases.py::_dashboard_health" in baseline
    assert "services/dashboard/usecases.py::_refresh_dashboard_health" in baseline
    assert 'Path("core/services/dashboard_health.py")' in contract
    assert 'Path("crawler/db/sqlite.py")' in contract
    assert "core/services/dashboard_health.py::_check_emby" in baseline
    assert "crawler/db/sqlite.py::_ensure_sqlite_capabilities" in baseline

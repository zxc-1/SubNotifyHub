from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "tools" / "baselines" / "broad_exception_paths.txt"
NO_BROAD_EXCEPTION_CONTRACT = ROOT / "tests" / "contract" / "test_no_broad_exception_outside_boundaries.py"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_r4c_callbacks_baseline_gap_is_visible_before_rollout_completion() -> None:
    baseline = _read(BASELINE)
    contract = _read(NO_BROAD_EXCEPTION_CONTRACT)

    assert "application/usecases/share_resolver/pre_resolve.py::_fetch_weak_cache_detail" in baseline
    assert "application/usecases/share_resolver/pre_resolve.py::_resolve_from_series_cache" in baseline
    assert 'Path("tg_bot/features/share/callbacks.py")' in contract
    assert "tg_bot/features/share/callbacks.py::_share_pick_commit_job" in baseline

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.no_state_isolation


BASELINE_PATH = Path("tools/baselines/broad_exception_paths.txt")

LEGACY_CRAWLER_PATHS = {
    "services/crawler/run_handlers.py::get_run",
    "services/crawler/run_handlers.py::list_run_jobs",
    "services/crawler/run_handlers.py::list_runs",
    "services/crawler/usecases.py::_get_pool",
    "services/crawler/usecases.py::status",
}

MIGRATED_CRAWLER_PATHS = {
    "services/crawler/run_query_handlers.py::list_runs",
    "services/crawler/runtime_bootstrap.py::_build_not_ready_hint",
    "services/crawler/runtime_bootstrap.py::_close_pool_after_init_failure",
    "services/crawler/runtime_bootstrap.py::_lazy_init_pool_unlocked",
    "services/crawler/runtime_bootstrap.py::_run_ddl_best_effort",
}


def _load_baseline_paths() -> set[str]:
    return {line.strip() for line in BASELINE_PATH.read_text(encoding="utf-8").splitlines() if line.strip()}


def test_crawler_broad_exception_baseline_guard_short_circuits_state_isolation() -> None:
    spec = importlib.util.spec_from_file_location("tests_root_conftest", Path(__file__).resolve().parents[1] / "conftest.py")
    assert spec is not None and spec.loader is not None
    conftest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conftest)

    marker_queries: list[str] = []

    class _FakeRequest:
        def __init__(self) -> None:
            self.node = SimpleNamespace(get_closest_marker=self._get_closest_marker)
            self.fspath = SimpleNamespace(basename="test_crawler_broad_exception_baseline_sync.py")

        @staticmethod
        def getfixturevalue(name: str) -> object:
            raise AssertionError(f"命中 no_state_isolation 后不该再请求 fixture: {name}")

        def _get_closest_marker(self, name: str):
            marker_queries.append(name)
            if name == "no_state_isolation":
                return object()
            return None

    isolate_state = conftest._isolate_state.__wrapped__
    generator = isolate_state(_FakeRequest())

    assert next(generator) is None
    with pytest.raises(StopIteration):
        next(generator)
    assert marker_queries == ["no_state_isolation"]


def test_crawler_broad_exception_baseline_drops_legacy_paths() -> None:
    baseline_paths = _load_baseline_paths()

    for path in LEGACY_CRAWLER_PATHS:
        assert path not in baseline_paths

    assert "services/crawler/run_once_plan_selection.py::resolve_run_once_plan_id" not in baseline_paths
    assert "services/crawler/status_service.py::status" not in baseline_paths
    assert "services/crawler/query_service.py::logs" not in baseline_paths
    assert "services/crawler/admin_runtime_snapshot.py::load_crawler_config_snapshot" not in baseline_paths
    assert "services/crawler/run_query_handlers.py::get_run" not in baseline_paths
    assert "services/crawler/run_query_handlers.py::list_run_jobs" not in baseline_paths


def test_crawler_broad_exception_baseline_tracks_migrated_paths() -> None:
    baseline_paths = _load_baseline_paths()

    for path in MIGRATED_CRAWLER_PATHS:
        assert path in baseline_paths

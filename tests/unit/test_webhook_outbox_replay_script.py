from __future__ import annotations

from pathlib import Path

import pytest

from core.data_paths import clear_data_path_cache
from scripts import webhook_outbox_replay as replay_script


@pytest.fixture(autouse=True)
def _reset_data_path_cache() -> None:
    clear_data_path_cache()
    yield
    clear_data_path_cache()


def test_replay_script_parser_supports_fail_on_errors_flag() -> None:
    parser = replay_script.build_parser()
    args = parser.parse_args(
        [
            "--apply",
            "--max-attempts",
            "7",
            "--fail-on-errors",
            "--fail-on-stale-inflight",
            "--statuses",
            "pending,failed,inflight",
            "--requeue-inflight-older-than",
            "120",
            "--requeue-inflight-to",
            "pending",
            "--requeue-inflight-batch-size",
            "50",
            "--requeue-inflight-max-batches",
            "8",
            "--requeue-until-drained",
            "--requeue-time-budget-seconds",
            "12",
            "--fail-on-requeue-budget-hit",
            "--stale-inflight-seconds",
            "900",
            "--min-success-rate",
            "0.95",
            "--min-processed",
            "20",
            "--max-error-details",
            "12",
        ]
    )

    assert args.apply is True
    assert int(args.max_attempts) == 7
    assert args.fail_on_errors is True
    assert args.fail_on_stale_inflight is True
    assert args.statuses == "pending,failed,inflight"
    assert int(args.requeue_inflight_older_than) == 120
    assert args.requeue_inflight_to == "pending"
    assert int(args.requeue_inflight_batch_size) == 50
    assert int(args.requeue_inflight_max_batches) == 8
    assert args.requeue_until_drained is True
    assert int(args.requeue_time_budget_seconds) == 12
    assert args.fail_on_requeue_budget_hit is True
    assert int(args.stale_inflight_seconds) == 900
    assert float(args.min_success_rate) == 0.95
    assert int(args.min_processed) == 20
    assert int(args.max_error_details) == 12


def test_determine_exit_code_preview_always_zero() -> None:
    code = replay_script._determine_exit_code(
        apply=False,
        fail_on_errors=True,
        failed_rows=9,
        fail_on_stale_inflight=True,
        stale_inflight_rows=9,
    )
    assert code == 0


def test_determine_exit_code_apply_without_fail_flag_is_zero() -> None:
    code = replay_script._determine_exit_code(
        apply=True,
        fail_on_errors=False,
        failed_rows=3,
        fail_on_stale_inflight=False,
        stale_inflight_rows=0,
    )
    assert code == 0


def test_determine_exit_code_apply_with_fail_flag_and_failed_rows_is_nonzero() -> None:
    code = replay_script._determine_exit_code(
        apply=True,
        fail_on_errors=True,
        failed_rows=1,
        fail_on_stale_inflight=True,
        stale_inflight_rows=9,
    )
    assert code == 2


def test_determine_exit_code_apply_with_stale_inflight_only_is_nonzero() -> None:
    code = replay_script._determine_exit_code(
        apply=True,
        fail_on_errors=False,
        failed_rows=0,
        fail_on_stale_inflight=True,
        stale_inflight_rows=2,
    )
    assert code == 3


def test_determine_exit_code_apply_with_success_rate_gate_is_nonzero() -> None:
    code = replay_script._determine_exit_code(
        apply=True,
        fail_on_errors=False,
        failed_rows=0,
        fail_on_stale_inflight=False,
        stale_inflight_rows=0,
        min_success_rate=0.9,
        min_processed=5,
        processed_rows=10,
        success_rate=0.8,
    )
    assert code == 4


def test_determine_exit_code_apply_with_requeue_budget_hit_is_nonzero() -> None:
    code = replay_script._determine_exit_code(
        apply=True,
        fail_on_errors=False,
        failed_rows=0,
        fail_on_stale_inflight=False,
        stale_inflight_rows=0,
        fail_on_requeue_budget_hit=True,
        requeue_budget_hit=True,
        min_success_rate=-1.0,
        min_processed=0,
        processed_rows=0,
        success_rate=1.0,
    )
    assert code == 5


def test_determine_exit_code_success_rate_gate_skips_when_processed_too_few() -> None:
    code = replay_script._determine_exit_code(
        apply=True,
        fail_on_errors=False,
        failed_rows=0,
        fail_on_stale_inflight=False,
        stale_inflight_rows=0,
        min_success_rate=0.9,
        min_processed=10,
        processed_rows=2,
        success_rate=0.0,
    )
    assert code == 0


def test_compute_success_rate_for_empty_processed_is_one() -> None:
    rate = replay_script._compute_success_rate(sent_rows=0, processed_rows=0)
    assert rate == 1.0


def test_resolve_db_path_falls_back_to_debug_script_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DATA_FALLBACK_ROOT", str(tmp_path / "debug-root"))
    monkeypatch.delenv("WEBHOOK_OUTBOX_DB_PATH", raising=False)
    monkeypatch.delenv("TG_BOT_DB_PATH", raising=False)

    path = replay_script._resolve_db_path("")

    assert path == str(tmp_path / "debug-root" / "scripts" / "webhook_outbox" / "tg_bot.db")


def test_record_error_caps_details_but_keeps_total_and_counts() -> None:
    result: dict[str, object] = {
        "errors": [],
        "error_counts": {},
        "error_total": 0,
        "errors_truncated": False,
    }
    replay_script._record_error(result=result, row_id=1, error="e1", max_error_details=1)
    replay_script._record_error(result=result, row_id=2, error="e1", max_error_details=1)
    replay_script._record_error(result=result, row_id=3, error="e2", max_error_details=1)

    assert int(result["error_total"]) == 3
    assert bool(result["errors_truncated"]) is True
    assert result["errors"] == [{"id": 1, "error": "e1"}]
    assert result["error_counts"] == {"e1": 2, "e2": 1}


class _FakeStore:
    def __init__(self, moves: list[int]) -> None:
        self._moves = list(moves)
        self.calls: int = 0

    def requeue_stale_inflight(self, **_kwargs: object) -> int:
        self.calls += 1
        if self._moves:
            return int(self._moves.pop(0))
        return 0


def test_run_requeue_batches_respects_max_batches_when_not_until_drained() -> None:
    store = _FakeStore([1, 1, 1, 1])
    result = replay_script._run_requeue_batches(
        store=store,
        statuses=["inflight", "pending", "failed"],
        requeue_seconds=1,
        requeue_target="failed",
        batch_size=1,
        max_batches=2,
        until_drained=False,
        time_budget_seconds=99,
    )

    assert store.calls == 2
    assert int(result["requeue_batches_run"]) == 2
    assert int(result["requeued_inflight"]) == 2
    assert bool(result["requeue_budget_hit"]) is False


def test_run_requeue_batches_until_drained_ignores_max_batches() -> None:
    store = _FakeStore([1, 1, 0])
    result = replay_script._run_requeue_batches(
        store=store,
        statuses=["inflight", "pending", "failed"],
        requeue_seconds=1,
        requeue_target="failed",
        batch_size=1,
        max_batches=1,
        until_drained=True,
        time_budget_seconds=99,
    )

    assert store.calls == 3
    assert int(result["requeue_batches_run"]) == 3
    assert int(result["requeued_inflight"]) == 2
    assert bool(result["requeue_budget_hit"]) is False


def test_run_requeue_batches_until_drained_stops_on_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    store = _FakeStore([1, 1, 1])
    ticks = iter([0.0, 1.5, 1.5, 1.5])
    monkeypatch.setattr(replay_script.time, "monotonic", lambda: next(ticks))

    result = replay_script._run_requeue_batches(
        store=store,
        statuses=["inflight", "pending", "failed"],
        requeue_seconds=1,
        requeue_target="failed",
        batch_size=1,
        max_batches=10,
        until_drained=True,
        time_budget_seconds=1,
    )

    assert store.calls == 1
    assert int(result["requeue_batches_run"]) == 1
    assert int(result["requeued_inflight"]) == 1
    assert bool(result["requeue_budget_hit"]) is True

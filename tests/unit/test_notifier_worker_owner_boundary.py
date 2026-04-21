from __future__ import annotations

from pathlib import Path


def test_notification_worker_moves_lifecycle_helpers_out_of_main_file() -> None:
    source = Path("notifier/worker.py").read_text(encoding="utf-8")

    assert "async def start(" not in source
    assert "async def stop(" not in source


def test_notification_worker_moves_context_helpers_out_of_main_file() -> None:
    source = Path("notifier/worker.py").read_text(encoding="utf-8")

    assert "def _inherit_context(" not in source
    assert "def _prepare_task_envelope(" not in source
    assert "def _attach_enqueue_dedup(" not in source


def test_notification_worker_does_not_keep_context_aliases_or_duplicate_enqueue_builder() -> None:
    worker_source = Path("notifier/worker.py").read_text(encoding="utf-8")
    enqueue_flow_source = Path("notifier/worker_enqueue_flow.py").read_text(encoding="utf-8")

    assert "_inherit_context =" not in worker_source
    assert "_prepare_task_envelope =" not in worker_source
    assert "_first_payload_line =" not in worker_source
    assert "_attach_enqueue_dedup =" not in worker_source
    assert "def build_worker_state(" not in enqueue_flow_source

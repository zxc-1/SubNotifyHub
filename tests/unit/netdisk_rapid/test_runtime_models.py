from datetime import UTC, datetime

from services.netdisk_rapid.models import RapidBatchSubmitReceipt, RapidSubmitReceipt, TaskStatus


def test_submit_receipts_do_not_include_execution_fields():
    accepted_at = datetime.now(UTC)
    receipt = RapidSubmitReceipt(task_id="task-1", kind="task", status="pending", accepted_at=accepted_at)
    assert receipt.kind == "task"
    assert receipt.status == "pending"
    assert not hasattr(receipt, "transfer_mode")
    assert not hasattr(receipt, "error_code")


def test_batch_receipt_total_count_is_none_until_expansion_finishes():
    receipt = RapidBatchSubmitReceipt(
        batch_id="batch-1",
        kind="batch",
        status="pending",
        expansion_status="pending",
        total_count=None,
        discovered_count=0,
        accepted_at=datetime.now(UTC),
    )
    assert receipt.total_count is None
    assert receipt.discovered_count == 0


def test_task_status_contains_cancel_and_skipped_states():
    assert TaskStatus.CANCEL_REQUESTED.value == "cancel_requested"
    assert TaskStatus.CANCELLED.value == "cancelled"
    assert TaskStatus.SKIPPED.value == "skipped"

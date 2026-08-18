from __future__ import annotations

from copy import deepcopy

import pytest
from pydantic import ValidationError

from services.dedup.api._schemas import CleanExecuteResponse, CleanFileResponse, CleanPreviewResponse


def _plan_payload() -> dict[str, object]:
    return {
        "plan_id": "plan-1",
        "task_id": None,
        "request": {
            "file_ids": ["file-1"],
            "action": "trash",
            "target_dir": None,
            "local_action": "quarantine",
            "task_id": None,
        },
        "items": [
            {
                "file_id": "file-1",
                "provenance": {
                    "data_source": "115",
                    "strm_path": "emby/Movie.strm",
                    "playback_identity": "pickcode-1",
                    "cloud115_file_id": "123",
                    "cloud115_parent_cid": 456,
                    "emby_item_id": "emby-1",
                    "ownership": "owned",
                    "verified_account_identity": "account-1",
                },
                "remote_action": "trash",
                "local_action": "quarantine",
                "allowed": True,
                "warnings": [],
                "original_path": "/media/emby/Movie.strm",
                "quarantine_path": "/quarantine/plan-1/Movie.strm",
                "source_fingerprint": {
                    "device": 1,
                    "inode": 2,
                    "size": 3,
                    "mtime_ns": 4,
                    "sha256": "a" * 64,
                },
                "size_bytes": 3,
                "status": "planned",
            }
        ],
        "summary": {
            "total_items": 1,
            "executable_items": 1,
            "blocked_items": 0,
            "remote_items": 1,
            "local_items": 1,
            "total_bytes": 3,
        },
        "status": "planned",
        "created_at": "2026-08-17T00:00:00+00:00",
        "expires_at": "2026-08-17T00:15:00+00:00",
    }


def test_clean_preview_schema_preserves_plan_provenance_and_fingerprint() -> None:
    payload = CleanPreviewResponse.model_validate({"success": True, "data": _plan_payload(), "timestamp": "now"})
    item = payload.data.items[0]
    assert item.provenance is not None
    assert item.provenance.cloud115_file_id == "123"
    assert item.source_fingerprint is not None
    assert item.source_fingerprint.sha256 == "a" * 64


def test_clean_file_schema_uses_the_same_clean_plan_contract() -> None:
    payload = CleanFileResponse.model_validate({"success": True, "data": _plan_payload(), "timestamp": "now"})

    assert payload.data.plan_id == "plan-1"
    assert payload.data.items[0].provenance.cloud115_file_id == "123"


def test_clean_preview_schema_requires_complete_runtime_plan_shape() -> None:
    plan = _plan_payload()
    del plan["request"]

    with pytest.raises(ValidationError, match="request"):
        CleanPreviewResponse.model_validate({"success": True, "data": plan, "timestamp": "now"})


def test_clean_preview_schema_requires_complete_runtime_provenance_shape() -> None:
    plan = deepcopy(_plan_payload())
    provenance = plan["items"][0]["provenance"]  # type: ignore[index]
    del provenance["data_source"]

    with pytest.raises(ValidationError, match="data_source"):
        CleanPreviewResponse.model_validate({"success": True, "data": plan, "timestamp": "now"})


def test_clean_execute_schema_preserves_phase_states_and_errors() -> None:
    payload = CleanExecuteResponse.model_validate(
        {
            "success": True,
            "data": {
                "plan_id": "plan-1",
                "status": "partial",
                "items": [
                    {
                        "file_id": "file-1",
                        "remote_state": "succeeded",
                        "local_state": "failed",
                        "remote_error_code": "",
                        "local_error_code": "LOCAL_QUARANTINE_FAILED",
                        "original_path": "/media/emby/Movie.strm",
                        "quarantine_path": "/quarantine/plan-1/Movie.strm",
                    }
                ],
                "success_count": 0,
                "failed_count": 1,
            },
            "timestamp": "now",
        }
    )
    assert payload.data.items[0].local_error_code == "LOCAL_QUARANTINE_FAILED"


def test_clean_execute_schema_requires_complete_runtime_execution_item_shape() -> None:
    with pytest.raises(ValidationError, match="remote_state"):
        CleanExecuteResponse.model_validate(
            {
                "success": True,
                "data": {
                    "plan_id": "plan-1",
                    "status": "completed",
                    "items": [
                        {
                            "file_id": "file-1",
                            "local_state": "succeeded",
                            "remote_error_code": "",
                            "local_error_code": "",
                            "original_path": "/media/emby/Movie.strm",
                            "quarantine_path": "/quarantine/plan-1/Movie.strm",
                        }
                    ],
                    "success_count": 1,
                    "failed_count": 0,
                },
                "timestamp": "now",
            }
        )

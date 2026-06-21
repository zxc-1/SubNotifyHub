from __future__ import annotations

import pytest
from pydantic import ValidationError

from services.netdisk_rapid.api_schemas import RapidTaskCreateRequest, RapidTaskListView


def test_task_create_request_discriminates_share_source() -> None:
    req = RapidTaskCreateRequest(source_type="share_url", raw_url="https://115.com/s/swn123", target_cid="0", target_type="115_normal")
    assert req.raw_url == "https://115.com/s/swn123"


@pytest.mark.parametrize(
    "payload",
    [
        {"source_type": "share_url", "target_cid": "0", "target_type": "115_normal"},
        {"source_type": "openlist_path", "target_cid": "0", "target_type": "115_normal"},
        {"source_type": "openlist_share", "share_id": "sid", "target_cid": "0", "target_type": "115_normal"},
    ],
)
def test_task_create_request_requires_source_specific_fields(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        RapidTaskCreateRequest(**payload)


def test_task_list_view_has_items_and_next_cursor_fields() -> None:
    view = RapidTaskListView(items=[], next_cursor="cursor-1")
    assert view.model_dump() == {"items": [], "next_cursor": "cursor-1"}


def test_task_create_request_rejects_blank_target_cid() -> None:
    with pytest.raises(ValidationError):
        RapidTaskCreateRequest(source_type="share_url", raw_url="https://115.com/s/swn123", target_cid="   ", target_type="115_normal")


@pytest.mark.parametrize(
    "payload",
    [
        {"source_type": "share_url", "raw_url": " \t", "target_cid": "0", "target_type": "115_normal"},
        {"source_type": "openlist_path", "path": "   ", "target_cid": "0", "target_type": "115_normal"},
        {"source_type": "openlist_share", "share_id": "sid", "entry_path": "   ", "target_cid": "0", "target_type": "115_normal"},
    ],
)
def test_task_create_request_rejects_blank_source_specific_fields(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        RapidTaskCreateRequest(**payload)

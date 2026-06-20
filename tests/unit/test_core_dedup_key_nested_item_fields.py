from __future__ import annotations

from core.dedup_key import compute_enqueue_dedup


def test_compute_enqueue_dedup_supports_nested_lowercase_item_fields() -> None:
    payload = {
        "event": "ItemAdded",
        "libraryId": "lib1",
        "item": {
            "itemId": "ep-2",
            "type": "Episode",
            "name": "S01E01",
            "seriesId": "series-9",
            "parentIndexNumber": 1,
            "indexNumber": 1,
        },
    }

    dedup_key, event, media_sig = compute_enqueue_dedup(payload)

    assert event == "itemadded"
    assert media_sig == "lib:lib1|item:ep-2"
    assert dedup_key == "lib:lib:lib1|item:ep-2"

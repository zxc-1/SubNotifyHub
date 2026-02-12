from __future__ import annotations

from domain.events import SourceEvent


def test_source_event_contract_event_item_library_fields():
    payload = {
        "Event": "library.new",
        "Library": "Movies",
        "Item": {"Id": "1", "Type": "Movie", "Name": "Example"},
    }
    ev = SourceEvent.from_payload(payload)
    assert ev.source == "emby"
    assert ev.event == "library.new"
    assert ev.library_name == "Movies"
    assert ev.item_id == "1"
    assert ev.item_raw.get("Name") == "Example"


def test_source_event_contract_lowercase_keys():
    payload = {
        "event": "PlaybackStart",
        "libraryName": "TV",
        "item": {"itemId": "2", "type": "Episode", "name": "S01E01"},
    }
    ev = SourceEvent.from_payload(payload)
    assert ev.event == "PlaybackStart"
    assert ev.library_name == "TV"
    assert ev.item_id == "2"
    assert ev.item_raw.get("type") == "Episode"


def test_source_event_contract_flat_item_fields_fallback():
    payload = {
        "NotificationType": "ItemAdded",
        "ItemId": "3",
        "ItemName": "FlatExample",
        "LibraryId": "L1",
        "LibraryName": "Docs",
    }
    ev = SourceEvent.from_payload(payload)
    # event prefers Event/event/NotificationType
    assert ev.event == "ItemAdded"
    assert ev.library_name == "Docs"
    assert ev.library_id == "L1"
    assert ev.item_id == "3"
    assert ev.item_raw.get("Name") == "FlatExample"

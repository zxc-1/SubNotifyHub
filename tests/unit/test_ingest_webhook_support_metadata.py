from __future__ import annotations

from application.usecases import ingest_emby_webhook_support as support


def test_decorate_payload_metadata_overwrites_external_internal_metadata(monkeypatch) -> None:
    monkeypatch.setattr(support, "get_trace_id", lambda: "trace-current")
    payload = {
        "Event": "library.new",
        "Item": {"Id": "1", "Name": "Demo"},
        "_trace_id": "external-trace",
        "_source": "spoofed-source",
        "_kind": "spoofed-kind",
    }

    decorated = support.decorate_payload_metadata(payload)

    assert decorated is not payload
    assert decorated["_trace_id"] == "trace-current"
    assert decorated["_source"] == "emby"
    assert decorated["_kind"] == "webhook"
    assert payload["_trace_id"] == "external-trace"
    assert payload["_source"] == "spoofed-source"
    assert payload["_kind"] == "spoofed-kind"

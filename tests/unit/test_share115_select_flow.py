from integrations.share115.share115_select_flow import _merge_payload_state


def test_merge_payload_state_treats_false_string_fallback_as_false() -> None:
    merged = _merge_payload_state({"ok": True, "fallback": "false", "filename": "demo.mkv"})
    assert merged["fallback"] is False


def test_merge_payload_state_tolerates_non_numeric_video_count() -> None:
    merged = _merge_payload_state({"ok": True, "video_count": "bad", "filename": "demo.mkv"})

    assert merged["video_count"] == 0
    assert merged["filename"] == "demo.mkv"

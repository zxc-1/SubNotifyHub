from tg_bot.common.pick_ui import build_pick_keyboard, format_candidate_line


def test_pick_ui_candidate_line_includes_tmdb_link() -> None:
    cand = {
        "title": "Cowards",
        "year": 2009,
        "media_type": "movie",
        "rating": 7.0,
        "tmdb_id": 81903,
    }
    line = format_candidate_line(0, cand)
    assert "TMDB" in line
    # Ensure HTML anchor is present so Telegram can render a clickable link.
    assert '<a href="' in line and "</a>" in line


def test_pick_ui_keyboard_labels_are_informative() -> None:
    cand = {
        "title": "Cowards",
        "year": 2009,
        "media_type": "movie",
        "tmdb_id": 81903,
    }
    kb = build_pick_keyboard("tok", [cand])
    first = kb["inline_keyboard"][0][0]["text"]
    assert "Cowards" in first
    assert "2009" in first

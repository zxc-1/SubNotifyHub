from __future__ import annotations

from notifier.service.enrich_covers_local_ops import find_local_poster_in_dir


def test_find_local_poster_in_dir_accepts_mixed_case_names(tmp_path) -> None:
    poster = tmp_path / "Poster.jpg"
    poster.write_bytes(b"image")

    assert find_local_poster_in_dir(tmp_path) == str(poster)

from __future__ import annotations

from tg_bot.features.hotlist.snapshot import items_from_snapshot


def test_items_from_snapshot_accepts_numeric_string_rating_and_rank() -> None:
    items = items_from_snapshot(
        [
            {
                "subject_id": "123",
                "title": "Movie",
                "url": "https://movie.douban.com/subject/123/",
                "rating": "8.6",
                "rank": "2",
            }
        ]
    )

    assert len(items) == 1
    assert items[0].rating == 8.6
    assert items[0].rank == 2

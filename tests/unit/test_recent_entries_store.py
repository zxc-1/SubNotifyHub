from __future__ import annotations

import asyncio

from application.recent_entries import RecentEntriesConfig, RecentEntriesStore
from domain.models import NotificationContent


class _PosterCache:
    async def ensure_web_cover(self, _content: NotificationContent) -> None:
        return None


def test_replace_series_entries_preserves_newest_first_order(tmp_path) -> None:
    async def _go() -> None:
        store = RecentEntriesStore(tmp_path / "recent.json", _PosterCache(), RecentEntriesConfig(store_max=10))
        store.stop_accepting()  # avoid background save/cover tasks in this ordering-only test
        newest = NotificationContent(text="new", series_name="Demo", added_at="2026-06-08T12:00:00Z")
        older = NotificationContent(text="old", series_name="Demo", added_at="2026-06-08T11:00:00Z")

        await store.replace_series_entries("Demo", [newest, older])

        assert [item.text for item in await store.snapshot()] == ["new", "old"]

    asyncio.run(_go())


def test_list_for_ui_backfills_after_episode_compaction_to_display_max(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("RECENT_EPISODE_COMPACT", "1")

    def _episode(ep: int) -> NotificationContent:
        return NotificationContent(
            text=f"episode-{ep}",
            media_type="Episode",
            series_name="Demo",
            season_number=1,
            episode_number=ep,
            display_title=f"Demo S01E{ep:02d}",
        )

    async def _go() -> None:
        store = RecentEntriesStore(tmp_path / "recent.json", _PosterCache(), RecentEntriesConfig(store_max=10, display_max=4))
        store.stop_accepting()

        await store.push(NotificationContent(text="old-2", media_type="Movie", display_title="Old 2"))
        await store.push(NotificationContent(text="old-1", media_type="Movie", display_title="Old 1"))
        await store.push(_episode(1))
        await store.push(_episode(2))
        await store.push(_episode(3))
        await store.push(NotificationContent(text="newest", media_type="Movie", display_title="Newest"))

        items = await store.list_for_ui()

        assert [item.text for item in items] == ["newest", "episode-3", "old-1", "old-2"]
        assert items[1].display_title == "Demo S01E01-S01E03"

    asyncio.run(_go())

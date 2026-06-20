from __future__ import annotations

from types import SimpleNamespace


def test_add_seen_many_returns_insert_delta_only(monkeypatch) -> None:
    from douban_hotlist import store_seen_auto_ops
    from settings import runtime as settings_runtime

    inserted: set[tuple[int, str, str]] = set()

    class _FakeConnection:
        total_changes = 0

        def executemany(self, _sql, rows):  # type: ignore[no-untyped-def]
            for chat_id, list_key, subject_id, _ts, _source in rows:
                key = (int(chat_id), str(list_key), str(subject_id))
                if key not in inserted:
                    inserted.add(key)
                    self.total_changes += 1

        def execute(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            return None

    connection = _FakeConnection()

    monkeypatch.setattr(store_seen_auto_ops, "init_db", lambda: None)
    monkeypatch.setattr(store_seen_auto_ops, "_now", lambda: 100.0)
    monkeypatch.setattr(settings_runtime, "get_settings", lambda: SimpleNamespace(HOTLIST_SEEN_GC_INTERVAL_SEC=9999, HOTLIST_SEEN_MAX_PER_SUB=0))
    monkeypatch.setattr(store_seen_auto_ops._db, "_with_retry", lambda work, *, retries: work(connection))

    first = store_seen_auto_ops.add_seen_many(chat_id=42, list_key="hk", subject_ids=["100", "101"], source="poll")
    second = store_seen_auto_ops.add_seen_many(chat_id=42, list_key="hk", subject_ids=["100", "101"], source="poll")
    third = store_seen_auto_ops.add_seen_many(chat_id=42, list_key="hk", subject_ids=["101", "102"], source="poll")

    assert first == 2
    assert second == 0
    assert third == 1

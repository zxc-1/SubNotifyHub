from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_list_tasks_orders_pending_tasks_by_created_at_desc() -> None:
    from services.dedup.stores.task_store import TaskStore

    store = TaskStore()
    older = await store.create_task()
    newer = await store.create_task()

    older.created_at = "2026-06-18T10:00:00Z"
    newer.created_at = "2026-06-18T11:00:00Z"
    older.task_id = "zzzz-older"
    newer.task_id = "aaaa-newer"

    tasks = await store.list_tasks(status="pending")

    assert [task.task_id for task in tasks[:2]] == ["aaaa-newer", "zzzz-older"]


@pytest.mark.asyncio
async def test_get_latest_completed_task_uses_real_time_not_lexicographic_sort() -> None:
    from services.dedup.stores.task_store import TaskStore

    store = TaskStore()
    older = await store.create_task()
    newer = await store.create_task()

    older.status = "completed"
    newer.status = "completed"
    older.completed_at = "2026-06-18T10:30:00+01:00"  # 09:30 UTC
    newer.completed_at = "2026-06-18T10:00:00Z"  # 10:00 UTC, later in real time
    older.task_id = "zzzz-older"
    newer.task_id = "aaaa-newer"

    latest = await store.get_latest_completed_task()

    assert latest is not None
    assert latest.task_id == "aaaa-newer"


@pytest.mark.asyncio
async def test_get_latest_active_task_uses_stable_tiebreaker_when_times_match() -> None:
    from services.dedup.stores.task_store import TaskStore

    store = TaskStore()
    older = await store.create_task()
    newer = await store.create_task()

    older.status = "running"
    newer.status = "running"
    older.started_at = "2026-06-18T10:00:00Z"
    newer.started_at = "2026-06-18T10:00:00Z"
    older.task_id = "aaaa-older"
    newer.task_id = "zzzz-newer"

    latest = await store.get_latest_active_task()

    assert latest is not None
    assert latest.task_id == "zzzz-newer"


@pytest.mark.asyncio
async def test_results_are_isolated_from_external_mutation() -> None:
    from services.dedup.models.media import DuplicateGroup
    from services.dedup.stores.task_store import TaskStore

    store = TaskStore()
    task = await store.create_task()
    groups = [
        DuplicateGroup(
            group_id="group1",
            media_title="Test Movie",
            media_id="tmdb:12345",
            media_type="movie",
            file_count=2,
            total_size=1024,
            reclaimable_size=512,
            files=[],
        ),
    ]

    await store.set_results(task.task_id, groups)
    groups[0].media_title = "Mutated"
    groups.append(
        DuplicateGroup(
            group_id="group2",
            media_title="Other Movie",
            media_id="tmdb:67890",
            media_type="movie",
        )
    )

    results = await store.get_results(task.task_id)
    assert results is not None
    assert len(results) == 1
    assert results[0].media_title == "Test Movie"

    results[0].media_title = "Changed Again"
    results_again = await store.get_results(task.task_id)
    assert results_again is not None
    assert results_again[0].media_title == "Test Movie"


def test_task_store_realtime_push_treats_false_string_websocket_flag_as_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    from types import ModuleType, SimpleNamespace

    import settings.runtime as runtime_settings
    from services.dedup.stores import task_store as task_store_module

    store = task_store_module.TaskStore()
    monkeypatch.setattr(
        runtime_settings,
        "get_settings",
        lambda: SimpleNamespace(WEBSOCKET_ENABLED="false"),
    )

    websocket_module = ModuleType("core.websocket")
    websocket_module.emit = lambda *_args, **_kwargs: None
    websocket_module.get_event_bus = lambda: SimpleNamespace(is_active=False)
    channels_module = ModuleType("core.websocket.channels")
    channels_module.dedup_scan_channel = lambda task_id: f"dedup.scan.{task_id}"
    monkeypatch.setitem(sys.modules, "core.websocket", websocket_module)
    monkeypatch.setitem(sys.modules, "core.websocket.channels", channels_module)

    task_store_module._wire_realtime_push(store)

    assert store.on_task_change is None

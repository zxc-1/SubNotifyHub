from __future__ import annotations

import asyncio

from tests.unit.test_app_dispatcher_live_modules_pr103 import MODULE_PATH, _load_dispatcher_with_fake_modules


def test_dispatcher_source_does_not_keep_cloud115_submit_shim() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "_run_cloud115_offline_submit" not in source


def test_dispatcher_process_update_still_runs_after_cloud115_shim_removal(monkeypatch) -> None:
    dispatcher, modules = _load_dispatcher_with_fake_modules(monkeypatch)
    seen: list[tuple[str, dict[str, object]]] = []

    async def _record_inner(*, update, _log_pfx, update_id, trace_id):
        seen.append(
            (
                "inner",
                {
                    "update": update,
                    "_log_pfx": _log_pfx,
                    "update_id": update_id,
                    "trace_id": trace_id,
                },
            )
        )

    modules["tg_bot.storage"].init_db = lambda: seen.append(("init", {}))
    dispatcher._process_update_inner = _record_inner  # type: ignore[assignment]

    asyncio.run(dispatcher.process_update({"update_id": 123}))

    assert seen[0] == ("init", {})
    assert seen[1][0] == "inner"
    assert seen[1][1]["update"] == {"update_id": 123}
    assert seen[1][1]["_log_pfx"] == ""
    assert seen[1][1]["update_id"] == "123"
    assert isinstance(seen[1][1]["trace_id"], str)
    assert seen[1][1]["trace_id"]

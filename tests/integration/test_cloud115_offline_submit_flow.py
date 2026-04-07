from __future__ import annotations

import asyncio
from types import ModuleType

from tests.unit.test_app_dispatcher_live_modules_pr103 import _load_dispatcher_with_fake_modules


def test_dispatcher_cloud115_submit_with_job_id_delegates_to_handlers_entry(monkeypatch) -> None:
    dispatcher, modules = _load_dispatcher_with_fake_modules(monkeypatch)
    observed: list[dict[str, object]] = []

    handlers_module = ModuleType("tg_bot.app.handlers_cloud115")

    async def _fake_run_cloud115_offline_submit(**kwargs):
        observed.append(dict(kwargs))
        return {
            "job_id": "job-1",
            "error_code": "timeout",
            "messages": [],
        }

    handlers_module.run_cloud115_offline_submit = _fake_run_cloud115_offline_submit
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.app.handlers_cloud115", handlers_module)

    result = asyncio.run(
        dispatcher._run_cloud115_offline_submit(
            chat_id=30,
            user_id=40,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=7,
            edit_message_id=99,
            job_id="job-1",
        )
    )

    assert result == {
        "job_id": "job-1",
        "error_code": "timeout",
        "messages": [],
    }
    assert observed == [
        {
            "chat_id": 30,
            "user_id": 40,
            "urls": ["magnet:?xt=urn:btih:abc"],
            "wp_path_id_override": 7,
            "edit_message_id": 99,
            "job_id": "job-1",
        }
    ]


def test_dispatcher_cloud115_submit_without_job_id_still_delegates_to_handlers_entry(monkeypatch) -> None:
    dispatcher, modules = _load_dispatcher_with_fake_modules(monkeypatch)
    observed: list[dict[str, object]] = []

    handlers_module = ModuleType("tg_bot.app.handlers_cloud115")

    async def _fake_run_cloud115_offline_submit(**kwargs):
        observed.append(dict(kwargs))
        return {
            "job_id": "",
            "error_code": None,
            "messages": [],
            "processing_message_id": 88,
            "terminal": False,
        }

    handlers_module.run_cloud115_offline_submit = _fake_run_cloud115_offline_submit
    monkeypatch.setitem(__import__("sys").modules, "tg_bot.app.handlers_cloud115", handlers_module)

    result = asyncio.run(
        dispatcher._run_cloud115_offline_submit(
            chat_id=30,
            user_id=40,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=88,
            job_id=None,
        )
    )

    assert result == {
        "job_id": "",
        "error_code": None,
        "messages": [],
        "processing_message_id": 88,
        "terminal": False,
    }
    assert observed == [
        {
            "chat_id": 30,
            "user_id": 40,
            "urls": ["magnet:?xt=urn:btih:abc"],
            "wp_path_id_override": None,
            "edit_message_id": 88,
            "job_id": None,
        }
    ]

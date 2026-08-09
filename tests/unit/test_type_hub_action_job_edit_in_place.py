from __future__ import annotations

import asyncio
import importlib.util as _ilu
from pathlib import Path as _Path
from types import SimpleNamespace

_HELPER_PATH = _Path(__file__).with_name("test_type_hub_usecase_live_prefix_pr85.py")
_spec = _ilu.spec_from_file_location("_th_edit_in_place_helper", _HELPER_PATH)
_helper = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_helper)
_load = _helper._load_type_hub_usecase_with_fake_prefix_modules


class _FakePm:
    """Fake progress message that records done_ok and drives a real heartbeat task."""

    def __init__(self, message_id: int) -> None:
        self.message_id = message_id
        self.done_ok_texts: list[str] = []
        self.done_fail_texts: list[str] = []

    async def step(self, *args, **kwargs) -> None:
        return None

    async def info(self, *args, **kwargs) -> None:
        return None

    async def done_ok(self, text: str) -> None:
        self.done_ok_texts.append(text)

    async def done_fail(self, text: str) -> None:
        self.done_fail_texts.append(text)

    def start_heartbeat(self, *, hint: str = "", interval_s: float = 3.0):
        stop = asyncio.Event()

        async def _beat() -> None:
            await stop.wait()

        task = asyncio.create_task(_beat())
        return task, stop


def _run_job(usecase, *, action: str, pm: _FakePm, **overrides):
    kwargs = dict(
        action=action,
        pm=pm,
        chat_id=1,
        user_id=2,
        chat_type="private",
        share_urls=[],
        offline_urls=[],
        hdhive_urls=[],
        wp_path_id=None,
        tmdb_id=None,
        season=None,
        hint_text=None,
        hint_text_raw=None,
        job_id="job1",
        tok="tok1",
    )
    kwargs.update(overrides)
    asyncio.run(usecase._run_action_job(**kwargs))


def test_hdhive_action_reuses_card_and_skips_redundant_done_ok(monkeypatch) -> None:
    usecase, *_ = _load(monkeypatch)

    seen: list[dict] = []

    async def _spy_hdhive(*, chat_id, user_id, chat_type, url, edit_message_id):
        seen.append({"url": url, "edit_message_id": edit_message_id})
        return True

    monkeypatch.setattr(usecase, "handle_hdhive_link", _spy_hdhive)

    pm = _FakePm(message_id=5)
    _run_job(usecase, action="hdhive", pm=pm, hdhive_urls=["https://hdhive.example/x"])

    # First hdhive result must land on the progress card (edit in place), not a new message.
    assert seen and seen[0]["edit_message_id"] == 5
    # No redundant closing "已结束" message on top of the actual result.
    assert pm.done_ok_texts == [], f"hdhive should not emit a separate done_ok card: {pm.done_ok_texts}"


def test_hdhive_action_does_not_log_success_when_handler_returns_false(monkeypatch) -> None:
    usecase, *_ = _load(monkeypatch)
    logs: list[tuple[str, str]] = []

    async def _failed_hdhive(**_kwargs):
        return False

    monkeypatch.setattr(usecase, "handle_hdhive_link", _failed_hdhive)
    usecase.biz = SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        ok=lambda message, **_kwargs: logs.append(("ok", message)),
        warn=lambda message, **_kwargs: logs.append(("warn", message)),
        fail=lambda message, **_kwargs: logs.append(("fail", message)),
        info=lambda message, **_kwargs: logs.append(("info", message)),
    )

    pm = _FakePm(message_id=5)
    _run_job(usecase, action="hdhive", pm=pm, hdhive_urls=["https://hdhive.example/x"])

    assert not any(kind == "ok" and "后台任务已完成" in message for kind, message in logs)
    assert any(kind == "warn" and "HDHive" in message for kind, message in logs)


def test_share_action_reuses_card_and_skips_redundant_done_ok(monkeypatch) -> None:
    usecase, *_ = _load(monkeypatch)

    seen: list[dict] = []

    async def _spy_run_share(*, chat_id, user_id, share_urls, tmdb_id, season, hint_text, hint_text_raw, edit_message_id, **kwargs):
        seen.append({"share_urls": list(share_urls or []), "edit_message_id": edit_message_id})

    async def _noop_prepare(*args, **kwargs):
        return None

    monkeypatch.setattr(usecase, "run_share_urls", _spy_run_share)
    monkeypatch.setattr(usecase, "prepare_pending_password_assist", _noop_prepare)

    pm = _FakePm(message_id=7)
    _run_job(usecase, action="share", pm=pm, share_urls=["https://115.com/s/x"])

    assert seen and seen[0]["edit_message_id"] == 7
    assert pm.done_ok_texts == [], f"share should not emit a separate done_ok card: {pm.done_ok_texts}"

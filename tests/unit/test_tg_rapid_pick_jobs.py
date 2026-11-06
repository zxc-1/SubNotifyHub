from __future__ import annotations

from types import SimpleNamespace

import pytest

from tg_bot.features.rapid import pick_jobs

pytestmark = pytest.mark.asyncio


def setup_function() -> None:
    pick_jobs.reset_pick_jobs()


async def test_create_and_get_pick_job_roundtrip() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="https://pan.quark.cn/s/q", password="pw")
    job = pick_jobs.get_pick_job(token)

    assert job is not None
    assert job.chat_id == 1
    assert job.url == "https://pan.quark.cn/s/q"
    assert job.password == "pw"
    assert job.cwd_ref == "0"
    assert job.page == 0
    assert job.selected == set()
    assert job.breadcrumb == []


async def test_toggle_selection_adds_and_removes_ref() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)

    pick_jobs.toggle_selection(token, "file-a")
    assert pick_jobs.get_pick_job(token).selected == {"file-a"}

    pick_jobs.toggle_selection(token, "file-a")
    assert pick_jobs.get_pick_job(token).selected == set()


async def test_enter_directory_pushes_breadcrumb_and_resets_page() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)
    pick_jobs.set_page(token, 3)

    pick_jobs.enter_directory(token, "season1-ref", label="season1")

    job = pick_jobs.get_pick_job(token)
    assert job.cwd_ref == "season1-ref"
    assert job.page == 0
    assert job.breadcrumb == [("0", "根目录")]


async def test_go_up_pops_breadcrumb() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)
    pick_jobs.enter_directory(token, "season1-ref", label="season1")
    pick_jobs.enter_directory(token, "ep-ref", label="episodes")

    pick_jobs.go_up(token)
    job = pick_jobs.get_pick_job(token)
    assert job.cwd_ref == "season1-ref"
    assert job.breadcrumb == [("0", "根目录")]

    pick_jobs.go_up(token)
    assert pick_jobs.get_pick_job(token).cwd_ref == "0"
    assert pick_jobs.get_pick_job(token).breadcrumb == []


async def test_delete_pick_job_removes_it() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)
    pick_jobs.delete_pick_job(token)
    assert pick_jobs.get_pick_job(token) is None


async def test_selection_survives_directory_navigation() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)
    pick_jobs.toggle_selection(token, "root-file")
    pick_jobs.enter_directory(token, "sub-ref", label="sub")
    pick_jobs.toggle_selection(token, "sub-file")

    assert pick_jobs.get_pick_job(token).selected == {"root-file", "sub-file"}


async def test_claim_succeeds_once_until_released() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)

    assert pick_jobs.claim_pick_job(token) is True
    assert pick_jobs.get_pick_job(token).claimed is True
    assert pick_jobs.claim_pick_job(token) is False

    pick_jobs.release_pick_job(token)
    assert pick_jobs.get_pick_job(token).claimed is False
    assert pick_jobs.claim_pick_job(token) is True


async def test_claim_and_release_of_missing_job() -> None:
    assert pick_jobs.claim_pick_job("missing") is False
    pick_jobs.release_pick_job("missing")  # 会话已经没了：放开是空操作，不抛异常
    assert pick_jobs.get_pick_job("missing") is None


async def test_finished_job_is_gone_but_remembered() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)

    pick_jobs.finish_pick_job(token)

    assert pick_jobs.get_pick_job(token) is None
    assert pick_jobs.pick_job_finished(token) is True


async def test_deleted_or_unknown_job_is_not_finished() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)
    pick_jobs.delete_pick_job(token)

    assert pick_jobs.pick_job_finished(token) is False
    assert pick_jobs.pick_job_finished("missing") is False


async def test_reset_forgets_finished_jobs() -> None:
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None)
    pick_jobs.finish_pick_job(token)

    pick_jobs.reset_pick_jobs()

    assert pick_jobs.pick_job_finished(token) is False


async def test_finished_marker_expires_with_session_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(pick_jobs, "time", SimpleNamespace(monotonic=lambda: clock.now))
    token = pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None, ttl=60)
    pick_jobs.finish_pick_job(token)

    clock.now += 60  # 正好到 TTL：还记得
    pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None, ttl=60)
    assert pick_jobs.pick_job_finished(token) is True

    clock.now += 1
    pick_jobs.create_pick_job(chat_id=1, user_id=2, url="u", password=None, ttl=60)
    assert pick_jobs.pick_job_finished(token) is False

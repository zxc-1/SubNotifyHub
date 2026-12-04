"""CD2 回调/轮询的终态守卫：只允许非终态 → 终态，同一终态只发一次 TG 通知。"""

from __future__ import annotations

import hmac
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from api import webhook as webhook_module
from crawler import delivery_notify, loop_terminal_flow
from crawler.db.sqlite import create_sqlite_pool, run_ddl

DDL_PATH = Path(__file__).resolve().parents[3] / "crawler" / "db" / "ddl_sqlite.sql"
SECRET = "hook-secret"


class _SilentLog:
    def __getattr__(self, _name: str) -> Any:
        return lambda *_args, **_kwargs: None


async def _pool_with_task(tmp_path: Path, *, status: str) -> Any:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, DDL_PATH)
    await pool.execute(
        """
        INSERT INTO crawler.crawler_delivery_tasks
          (id, article_id, deliver_to, magnet, save_path, status, run_after, remote_task_id, remote_status,
           notify_success, notify_failed, created_at, updated_at)
        VALUES ($1, 1, 'cd2', 'magnet:?xt=urn:btih:abc', '/downloads', $2, now(), 'remote-1', $3, 1, 1, now(), now())
        """,
        "task-1",
        status,
        "success" if status == "success" else "running",
    )
    return pool


async def _task_row(pool: Any) -> dict[str, Any]:
    return await pool.fetchone(
        "SELECT status, remote_status, remote_error_msg FROM crawler.crawler_delivery_tasks WHERE id=$1",
        "task-1",
    )


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    messages: list[str] = []

    async def _fake_send_tg(message: str) -> None:
        messages.append(message)

    monkeypatch.setattr(delivery_notify, "send_tg", _fake_send_tg)
    monkeypatch.setattr("crawler.config.load_crawler_config", lambda: SimpleNamespace(deliver_cd2_webhook_secret=SECRET))
    return messages


async def _callback(pool: Any, payload: dict[str, Any], *, token: str = SECRET) -> tuple[int, dict[str, Any]]:
    async def _json() -> dict[str, Any]:
        return payload

    request = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        headers={"X-CD2-Token": token},
        query_params={},
        url=SimpleNamespace(path="/cd2/task"),
        app=SimpleNamespace(state=SimpleNamespace(crawler_db_pool=pool)),
        json=_json,
    )
    resp = await webhook_module.cd2_task_webhook(request)  # type: ignore[arg-type]
    body = json.loads(bytes(resp.body))
    return resp.status_code, body.get("data") or {}


@pytest.mark.asyncio
async def test_webhook_terminal_transition_happens_once_and_notifies_once(tmp_path: Path, sent: list[str]) -> None:
    pool = await _pool_with_task(tmp_path, status="submitted")
    try:
        first = await _callback(pool, {"task_id": "remote-1", "status": "success", "progress": 100})
        repeat = await _callback(pool, {"task_id": "remote-1", "status": "success", "progress": 100})
        late_fail = await _callback(pool, {"task_id": "remote-1", "status": "failed", "error": "late"})
        row = await _task_row(pool)
    finally:
        await pool.close()

    assert first == (200, {"status": "UPDATED", "remote_status": "success", "terminal": True})
    assert repeat == (200, {"status": "IGNORED", "reason": "already_terminal"})
    assert late_fail == (200, {"status": "IGNORED", "reason": "already_terminal"})
    # 终态不被后到的回调改写，TG 只收到第一次的完成通知。
    assert row == {"status": "success", "remote_status": "success", "remote_error_msg": None}
    assert len(sent) == 1
    assert sent[0].startswith("✅ CD2 下载完成")


@pytest.mark.asyncio
async def test_poll_skips_notify_when_task_already_terminal(tmp_path: Path, sent: list[str]) -> None:
    pool = await _pool_with_task(tmp_path, status="success")

    class _Cli:
        async def get_download_task(self, task_id: str, *, save_path: str = "") -> dict[str, Any]:
            return {"ok": True, "status": "success", "progress": 100}

    task = {"id": "task-1", "remote_task_id": "remote-1", "remote_status": "running", "poll_attempts": 0, "article_id": 1}
    try:
        await loop_terminal_flow.poll_one_cd2_task(pool=pool, cfg=None, cli=_Cli(), task=task, logger=_SilentLog())
        row = await _task_row(pool)
    finally:
        await pool.close()

    assert row["status"] == "success"
    assert sent == []


@pytest.mark.asyncio
async def test_webhook_secret_uses_constant_time_compare(tmp_path: Path, sent: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    compared: list[tuple[bytes, bytes]] = []
    real_compare = hmac.compare_digest

    def _spy(a: Any, b: Any) -> bool:
        compared.append((a, b))
        return real_compare(a, b)

    monkeypatch.setattr(hmac, "compare_digest", _spy)
    pool = await _pool_with_task(tmp_path, status="submitted")
    try:
        wrong = await _callback(pool, {"task_id": "remote-1", "status": "success"}, token="wrong")
        non_ascii = await _callback(pool, {"task_id": "remote-1", "status": "success"}, token="错误令牌")
        row = await _task_row(pool)
    finally:
        await pool.close()

    assert wrong[0] == 403
    assert non_ascii[0] == 403
    assert compared == [(b"wrong", SECRET.encode()), ("错误令牌".encode(), SECRET.encode())]
    assert row["status"] == "submitted"
    assert sent == []


@pytest.mark.asyncio
async def test_webhook_rejects_callbacks_when_no_secret_configured(tmp_path: Path, sent: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    # 没配 Secret 时任何人都能伪造第一个终态；CD2 自己不会调这个接口，任务终态靠轮询。
    monkeypatch.setattr("crawler.config.load_crawler_config", lambda: SimpleNamespace(deliver_cd2_webhook_secret=""))
    pool = await _pool_with_task(tmp_path, status="submitted")
    try:
        status, _data = await _callback(pool, {"task_id": "remote-1", "status": "success"}, token="")
        row = await _task_row(pool)
    finally:
        await pool.close()

    assert status == 403
    assert row["status"] == "submitted"
    assert sent == []


class _NotFoundCli:
    """离线列表里找不到任务；existing 是保存目录里已有的路径（模拟 CD2 的 FindFileByPath）。"""

    def __init__(self, existing: tuple[str, ...] = (), *, lookup_error: Exception | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self.looked_up: list[str] = []
        self.existing = set(existing)
        self.lookup_error = lookup_error

    async def get_download_task(self, task_id: str, *, save_path: str = "") -> dict[str, Any]:
        self.calls.append((task_id, save_path))
        return {"ok": True, "status": "not_found"}

    async def path_exists(self, path: str) -> bool:
        self.looked_up.append(path)
        if self.lookup_error is not None:
            raise self.lookup_error
        return path in self.existing


def _submitted_task(*, poll_attempts: int, remote_status: str = "pending") -> dict[str, Any]:
    return {
        "id": "task-1",
        "article_id": 1,
        "remote_task_id": "remote-1",
        "remote_status": remote_status,
        "save_path": "/downloads",
        "poll_attempts": poll_attempts,
        "notify_failed": 1,
    }


@pytest.mark.asyncio
async def test_poll_passes_save_path_and_keeps_waiting_for_task_not_listed_yet(tmp_path: Path, sent: list[str]) -> None:
    pool = await _pool_with_task(tmp_path, status="submitted")
    cli = _NotFoundCli()
    try:
        await loop_terminal_flow.poll_one_cd2_task(pool=pool, cfg=None, cli=cli, task=_submitted_task(poll_attempts=3), logger=_SilentLog())
        row = await _task_row(pool)
    finally:
        await pool.close()

    assert cli.calls == [("remote-1", "/downloads")]
    assert row["status"] == "submitted"
    assert row["remote_status"] == "not_found"
    assert sent == []


@pytest.mark.asyncio
async def test_poll_fails_task_that_never_shows_up_in_cd2(tmp_path: Path, sent: list[str]) -> None:
    pool = await _pool_with_task(tmp_path, status="submitted")
    try:
        await loop_terminal_flow.poll_one_cd2_task(
            pool=pool, cfg=None, cli=_NotFoundCli(), task=_submitted_task(poll_attempts=12, remote_status="not_found"), logger=_SilentLog()
        )
        row = await _task_row(pool)
    finally:
        await pool.close()

    assert row["status"] == "failed"
    assert "cd2_task_not_found" in str(row["remote_error_msg"])
    assert len(sent) == 1
    assert sent[0].startswith("🧨 CD2 投递失败")


@pytest.mark.asyncio
async def test_poll_does_not_fail_running_task_missing_from_one_listing(tmp_path: Path, sent: list[str]) -> None:
    # 上一轮还在下载，这一轮离线列表恰好没返回它：先记 not_found，连续两次找不到才判失败。
    pool = await _pool_with_task(tmp_path, status="submitted")
    try:
        await loop_terminal_flow.poll_one_cd2_task(
            pool=pool, cfg=None, cli=_NotFoundCli(), task=_submitted_task(poll_attempts=15, remote_status="running"), logger=_SilentLog()
        )
        row = await _task_row(pool)
    finally:
        await pool.close()

    assert row["status"] == "submitted"
    assert row["remote_status"] == "not_found"
    assert sent == []


async def _task_meta(pool: Any) -> dict[str, Any]:
    row = await pool.fetchone("SELECT meta, result_paths FROM crawler.crawler_delivery_tasks WHERE id=$1", "task-1")
    return {"meta": json.loads(row["meta"] or "{}"), "result_paths": json.loads(row["result_paths"]) if row["result_paths"] else None}


@pytest.mark.asyncio
async def test_poll_remembers_the_name_cd2_shows_for_the_task(tmp_path: Path, sent: list[str]) -> None:
    pool = await _pool_with_task(tmp_path, status="submitted")

    class _Cli:
        async def get_download_task(self, task_id: str, *, save_path: str = "") -> dict[str, Any]:
            return {"ok": True, "status": "running", "progress": 40, "name": "Movie.2024.1080p"}

    try:
        await loop_terminal_flow.poll_one_cd2_task(pool=pool, cfg=None, cli=_Cli(), task=_submitted_task(poll_attempts=1), logger=_SilentLog())
        saved = await _task_meta(pool)
    finally:
        await pool.close()

    assert saved["meta"]["cd2_name"] == "Movie.2024.1080p"


@pytest.mark.asyncio
async def test_task_cleared_from_the_offline_list_counts_as_done_when_its_files_are_there(tmp_path: Path, sent: list[str]) -> None:
    # 网盘在我们看到「完成」之前就把任务从离线列表里清掉了：文件其实已经下好，不能判失败
    pool = await _pool_with_task(tmp_path, status="submitted")
    task = {**_submitted_task(poll_attempts=12, remote_status="not_found"), "meta": json.dumps({"cd2_name": "Movie.2024.1080p"})}
    cli = _NotFoundCli(existing=("/downloads/Movie.2024.1080p",))
    try:
        await loop_terminal_flow.poll_one_cd2_task(pool=pool, cfg=None, cli=cli, task=task, logger=_SilentLog())
        row = await _task_row(pool)
        saved = await _task_meta(pool)
    finally:
        await pool.close()

    assert row["status"] == "success"
    assert saved["result_paths"] == ["/downloads/Movie.2024.1080p"]
    assert len(sent) == 1
    assert sent[0].startswith("✅ CD2 下载完成")


@pytest.mark.asyncio
async def test_vanished_task_without_a_known_name_is_looked_up_by_the_magnet_display_name(tmp_path: Path, sent: list[str]) -> None:
    pool = await _pool_with_task(tmp_path, status="submitted")
    task = {**_submitted_task(poll_attempts=12, remote_status="not_found"), "magnet": "magnet:?xt=urn:btih:abc&dn=Show%20S01"}
    cli = _NotFoundCli(existing=("/downloads/Show S01",))
    try:
        await loop_terminal_flow.poll_one_cd2_task(pool=pool, cfg=None, cli=cli, task=task, logger=_SilentLog())
        row = await _task_row(pool)
    finally:
        await pool.close()

    assert cli.looked_up == ["/downloads/Show S01"]
    assert row["status"] == "success"


@pytest.mark.asyncio
async def test_vanished_task_is_not_failed_while_the_save_dir_cannot_be_checked(tmp_path: Path, sent: list[str]) -> None:
    # 查保存目录时 CD2 连不上：这一轮不下结论，按退避再查，不能把可能已下好的任务判失败
    pool = await _pool_with_task(tmp_path, status="submitted")
    task = {**_submitted_task(poll_attempts=12, remote_status="not_found"), "meta": json.dumps({"cd2_name": "Movie"})}
    cli = _NotFoundCli(lookup_error=ConnectionError("cd2 down"))
    try:
        await loop_terminal_flow.poll_one_cd2_task(pool=pool, cfg=None, cli=cli, task=task, logger=_SilentLog())
        row = await _task_row(pool)
    finally:
        await pool.close()

    assert row["status"] == "submitted"
    assert "cd2 down" in str(row["remote_error_msg"])
    assert sent == []


@pytest.mark.asyncio
async def test_vanished_task_failure_says_the_save_dir_was_checked(tmp_path: Path, sent: list[str]) -> None:
    pool = await _pool_with_task(tmp_path, status="submitted")
    task = {**_submitted_task(poll_attempts=12, remote_status="not_found"), "meta": json.dumps({"cd2_name": "Movie"})}
    cli = _NotFoundCli()
    try:
        await loop_terminal_flow.poll_one_cd2_task(pool=pool, cfg=None, cli=cli, task=task, logger=_SilentLog())
        row = await _task_row(pool)
    finally:
        await pool.close()

    assert cli.looked_up == ["/downloads/Movie"]
    assert row["status"] == "failed"
    assert "cd2_task_not_found" in str(row["remote_error_msg"])
    assert "保存目录里也没有" in sent[0]

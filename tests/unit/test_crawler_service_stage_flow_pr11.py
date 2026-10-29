from __future__ import annotations

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import pytest


def test_service_loop_stage_modules_exist() -> None:
    from crawler import loop_sleep_flow, loop_submit_flow, loop_terminal_flow

    assert callable(getattr(loop_sleep_flow, "load_optional_cfg_for_context", None))
    assert callable(getattr(loop_sleep_flow, "sleep_for_loop", None))
    assert callable(getattr(loop_submit_flow, "submit_115_delivery", None))
    assert callable(getattr(loop_submit_flow, "submit_cd2_delivery", None))
    assert callable(getattr(loop_terminal_flow, "poll_one_cd2_task", None))
    assert callable(getattr(loop_terminal_flow, "poll_one_115_task", None))


@pytest.mark.asyncio
async def test_service_loops_sleep_wrapper_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import loop_sleep_flow, service_loops
    from crawler.service_runtime import CrawlerLoopRuntime, DeliveryLoopContext

    loop_ctx = DeliveryLoopContext(
        loop_name="worker:http",
        pool=object(),  # type: ignore[arg-type]
        ctx={},
        logger=object(),
        stop_event=SimpleNamespace(is_set=lambda: False),
        poll_interval_ms=250,
        worker_id="worker-1",
        runtime=CrawlerLoopRuntime(enabled=True, poll_interval_ms=250),
    )
    marker = (SimpleNamespace(enabled=True, poll_interval_ms=333), True)
    seen: dict[str, Any] = {}

    async def _fake_handler(*, loop_ctx: Any, site: str, enabled_attr: str, default_enabled: bool, load_optional_cfg: Any, runtime_cls: Any):
        seen.update(
            {
                "loop_ctx": loop_ctx,
                "site": site,
                "enabled_attr": enabled_attr,
                "default_enabled": default_enabled,
                "load_optional_cfg": load_optional_cfg,
                "runtime_cls": runtime_cls,
            }
        )
        return marker

    monkeypatch.setattr(loop_sleep_flow, "load_optional_cfg_for_context", _fake_handler)

    result = await service_loops._load_optional_cfg_for_context(
        loop_ctx,
        site="crawler/service:test",
        enabled_attr="deliver_cd2_enabled",
        default_enabled=False,
    )

    assert result is marker
    assert seen["loop_ctx"] is loop_ctx
    assert seen["site"] == "crawler/service:test"


@pytest.mark.asyncio
async def test_service_loops_submit_wrapper_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import loop_submit_flow, service_loops

    marker = {"ok": True}
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(loop_submit_flow, "submit_115_delivery", _fake_handler)

    result = await service_loops._submit_115_delivery(
        pool=object(),  # type: ignore[arg-type]
        task={"id": "task-1"},
        cfg=SimpleNamespace(),
        fallback_path_id=1,
        logger=object(),
    )

    assert result is marker
    assert seen["task"]["id"] == "task-1"
    assert seen["fallback_path_id"] == 1


@pytest.mark.asyncio
async def test_submit_115_delivery_marks_missing_magnet_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import loop_submit_flow

    calls: list[dict[str, str]] = []

    async def _mark_invalid(pool: object, task_id: str, *, error: str) -> None:
        calls.append({"pool": str(pool), "task_id": task_id, "error": error})

    monkeypatch.setattr(loop_submit_flow, "mark_delivery_invalid", _mark_invalid, raising=False)

    await loop_submit_flow.submit_115_delivery(
        pool="pool-1",  # type: ignore[arg-type]
        task={"id": "task-115", "magnet": ""},
        cfg=SimpleNamespace(),
        fallback_path_id=None,
        logger=SimpleNamespace(detail=lambda *_args, **_kwargs: None),
    )

    assert calls == [{"pool": "pool-1", "task_id": "task-115", "error": "missing_magnet"}]


@pytest.mark.asyncio
async def test_submit_cd2_delivery_marks_missing_magnet_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import loop_submit_flow

    calls: list[dict[str, str]] = []

    async def _mark_invalid(pool: object, task_id: str, *, error: str) -> None:
        calls.append({"pool": str(pool), "task_id": task_id, "error": error})

    monkeypatch.setattr(loop_submit_flow, "mark_delivery_invalid", _mark_invalid, raising=False)

    await loop_submit_flow.submit_cd2_delivery(
        pool="pool-1",  # type: ignore[arg-type]
        task={"id": "task-cd2", "magnet": ""},
        cfg=SimpleNamespace(deliver_cd2_save_path="/downloads"),
        logger=SimpleNamespace(detail=lambda *_args, **_kwargs: None),
    )

    assert calls == [{"pool": "pool-1", "task_id": "task-cd2", "error": "missing_magnet"}]


@pytest.mark.asyncio
async def test_v2_115_default_directory_does_not_reuse_legacy_path_or_env_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import loop_submit_flow

    submitted: list[int | None] = []

    class Client:
        async def get_downpath(self) -> list[dict[str, Any]]:
            raise AssertionError("v2 target must not resolve a legacy path name")

        async def add_offline_url(self, _magnet: str, *, wp_path_id: int | None = None) -> None:
            submitted.append(wp_path_id)

    async def mark_submitted(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(loop_submit_flow, "get_cloud115_client", lambda: Client())
    monkeypatch.setattr(loop_submit_flow, "mark_delivery_submitted", mark_submitted)
    logger = SimpleNamespace(
        entry=lambda **_kwargs: nullcontext(),
        step=lambda *_args, **_kwargs: None,
        ok=lambda *_args, **_kwargs: None,
    )

    await loop_submit_flow.submit_115_delivery(
        pool=object(),  # type: ignore[arg-type]
        task={
            "id": "task-v2-default",
            "article_id": 1,
            "magnet": "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
            "directory_cid": None,
            "save_path": "",
            "meta": {
                "delivery_contract_version": 2,
                "delivery_target": {"provider": "115", "directory_cid": None, "save_path": None},
            },
        },
        cfg=SimpleNamespace(deliver_115_save_path="legacy-name"),
        fallback_path_id=91,
        logger=logger,
    )

    assert submitted == [None]


@pytest.mark.asyncio
async def test_v2_cd2_missing_frozen_path_never_falls_back_to_current_config(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import loop_submit_flow

    submit_calls: list[dict[str, Any]] = []

    async def submit_to_cd2(**kwargs: Any) -> dict[str, str]:
        submit_calls.append(kwargs)
        return {"task_id": "remote-1"}

    monkeypatch.setattr(loop_submit_flow, "submit_to_cd2", submit_to_cd2)
    logger = SimpleNamespace(
        entry=lambda **_kwargs: nullcontext(),
        step=lambda *_args, **_kwargs: None,
        ok=lambda *_args, **_kwargs: None,
    )

    with pytest.raises(ValueError, match="save_path_required"):
        await loop_submit_flow.submit_cd2_delivery(
            pool=object(),  # type: ignore[arg-type]
            task={
                "id": "task-v2-cd2",
                "article_id": 1,
                "magnet": "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                "save_path": "",
                "meta": {
                    "delivery_contract_version": 2,
                    "delivery_target": {"provider": "cd2", "directory_cid": None, "save_path": None},
                },
            },
            cfg=SimpleNamespace(deliver_cd2_save_path="/legacy", deliver_cd2_mode="cloudapi"),
            logger=logger,
        )

    assert submit_calls == []


@pytest.mark.asyncio
async def test_service_loops_terminal_wrapper_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import loop_terminal_flow, service_loops

    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> None:
        seen.update(kwargs)

    monkeypatch.setattr(loop_terminal_flow, "poll_one_cd2_task", _fake_handler)

    await service_loops._poll_one_cd2_task(
        pool=object(),  # type: ignore[arg-type]
        cfg=SimpleNamespace(),
        cli=object(),
        task={"id": "task-2"},
        logger=object(),
    )

    assert seen["task"]["id"] == "task-2"
    assert seen["cli"] is not None


@pytest.mark.asyncio
async def test_run_cd2_poll_loop_closes_batch_client_after_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import service_loops

    stop_event = asyncio.Event()
    calls: list[str] = []

    async def _fake_load_optional(*_args: Any, **_kwargs: Any) -> tuple[SimpleNamespace, bool]:
        return SimpleNamespace(deliver_cd2_enabled=True), True

    async def _fake_pick_tasks(_pool: Any, *, limit: int) -> list[dict[str, str]]:
        assert limit == 50
        return [{"id": "task-1"}]

    class _Client:
        async def aconnect(self) -> None:
            calls.append("connect")

        async def aclose(self) -> None:
            calls.append("close")

    client = _Client()

    def _fake_build_client(_cfg: Any) -> _Client:
        calls.append("build")
        return client

    async def _fake_poll_one(**kwargs: Any) -> None:
        assert kwargs["cli"] is client
        calls.append("poll")
        stop_event.set()

    monkeypatch.setattr(service_loops, "_load_optional_cfg_for_context", _fake_load_optional)
    monkeypatch.setattr(service_loops, "cd2_pick_tasks_to_poll", _fake_pick_tasks)
    monkeypatch.setattr(service_loops, "_build_cd2_client", _fake_build_client)
    monkeypatch.setattr(service_loops, "_poll_one_cd2_task", _fake_poll_one)

    await service_loops.run_cd2_poll_loop(
        stop_event=stop_event,
        pool=object(),  # type: ignore[arg-type]
        poll_interval_ms=500,
        logger=SimpleNamespace(detail=lambda *_args, **_kwargs: None),
    )

    # 整批只连接（登录）一次，再逐个轮询，最后关闭。
    assert calls == ["build", "connect", "poll", "close"]


@pytest.mark.asyncio
async def test_run_cd2_poll_loop_backs_off_whole_batch_when_connect_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler import loop_terminal_flow, service_loops

    stop_event = asyncio.Event()
    calls: list[str] = []
    updates: list[dict[str, Any]] = []
    due = [
        {"id": "t1", "remote_task_id": "r1", "remote_status": "running", "poll_attempts": 0},
        {"id": "t2", "remote_task_id": "r2", "remote_status": "pending", "poll_attempts": 3},
    ]

    async def _fake_load_optional(*_args: Any, **_kwargs: Any) -> tuple[SimpleNamespace, bool]:
        return SimpleNamespace(deliver_cd2_enabled=True), True

    async def _fake_pick_tasks(_pool: Any, *, limit: int) -> list[dict[str, Any]]:
        return due

    class _Client:
        async def aconnect(self) -> None:
            calls.append("connect")
            stop_event.set()
            raise RuntimeError("CD2 登录失败：用户名或密码错误")

        async def get_download_task(self, *, task_id: str, save_path: str = "") -> dict[str, Any]:
            calls.append(f"get:{task_id}")
            stop_event.set()
            raise RuntimeError("CD2 登录失败：用户名或密码错误")

        async def aclose(self) -> None:
            calls.append("close")

    async def _fake_update(_pool: Any, **kwargs: Any) -> None:
        updates.append(kwargs)

    monkeypatch.setattr(service_loops, "_load_optional_cfg_for_context", _fake_load_optional)
    monkeypatch.setattr(service_loops, "cd2_pick_tasks_to_poll", _fake_pick_tasks)
    monkeypatch.setattr(service_loops, "_build_cd2_client", lambda _cfg: _Client())
    monkeypatch.setattr(loop_terminal_flow, "cd2_update_poll_result", _fake_update)

    await service_loops.run_cd2_poll_loop(
        stop_event=stop_event,
        pool=object(),  # type: ignore[arg-type]
        poll_interval_ms=500,
        logger=SimpleNamespace(warn=lambda *_args, **_kwargs: None, detail=lambda *_args, **_kwargs: None),
    )

    # 连接失败：只尝试登录一次，不再逐任务查询；整批写退避（保留原状态、记录原因）。
    assert calls == ["connect", "close"]
    assert updates == [
        {
            "task_id": "t1",
            "remote_status": "running",
            "remote_error_msg": "CD2 登录失败：用户名或密码错误",
            "next_poll_after_sec": 10,
            "terminal": False,
        },
        {
            "task_id": "t2",
            "remote_status": "pending",
            "remote_error_msg": "CD2 登录失败：用户名或密码错误",
            "next_poll_after_sec": 80,
            "terminal": False,
        },
    ]

from __future__ import annotations

import asyncio
import contextlib
from types import SimpleNamespace

import pytest


def test_crawler_runtime_helper_exports_exist() -> None:
    from crawler import service_runtime as runtime_module

    helper_names = [
        "CrawlerLoopRuntime",
        "DeliveryLoopContext",
        "reload_worker_runtime",
        "build_job_result_summary",
        "parse_delivery_progress",
        "map_115_remote_status",
        "extract_115_task_items",
        "hash_token_bytes",
    ]
    for helper_name in helper_names:
        assert getattr(runtime_module, helper_name, None) is not None, helper_name


def test_reload_worker_runtime_updates_ctx_and_pause_switch() -> None:
    from crawler.service_runtime import reload_worker_runtime

    ctx = {
        "t66y_sections": ("old",),
        "x1080x_sections": (1,),
        "x1080x_base_url": "https://old.example",
        "x1080x_fid": 1,
        "x1080x_page_limit": 1,
        "web_access_enabled": False,
        "network_timeout_s": 3,
        "heartbeat_interval_s": 5,
        "sehuatang_discover_mode": "legacy",
    }
    cfg = SimpleNamespace(
        enabled=False,
        poll_interval_ms=4321,
        t66y_sections=("tech", "movie"),
        x1080x_sections=(5206, 5207),
        x1080x_base_url="https://agaghhh.cc",
        x1080x_fid="244",
        x1080x_page_limit=8,
        web_access_enabled=True,
        web_access_timeout_s=12.5,
        web_access_max_attempts=3,
        web_access_session_ttl_s=45.0,
        web_access_preheat_enabled=True,
        web_access_preheat_interval_s=60.0,
        circuit_fail_threshold=4,
        circuit_cool_down_s=22.0,
        circuit_cool_down_jitter_s=3.5,
        network_user_agent="ua",
        network_proxy_url="http://proxy",
        network_timeout_s=18,
        network_locale="zh-CN",
        network_timezone_id="Asia/Shanghai",
        browser_type="chromium",
        heartbeat_interval_s=29,
        job_stale_timeout_s=90,
        delivery_stale_timeout_s=120,
        reaper_interval_s=30,
        sehuatang_page_limit=9,
        sehuatang_discover_mode="stop_tid",
    )

    runtime = reload_worker_runtime(ctx, cfg=cfg, poll_interval_ms=100)

    assert runtime.enabled is False
    assert runtime.poll_interval_ms == 4321
    assert ctx["t66y_sections"] == ("tech", "movie")
    assert ctx["x1080x_fid"] == 244
    assert ctx["network_timeout_s"] == 18
    assert ctx["heartbeat_interval_s"] == 29
    assert ctx["sehuatang_discover_mode"] == "stop_tid"


@pytest.mark.parametrize(
    ("raw_status", "progress", "expected"),
    [
        (2, None, "success"),
        ("Finished", None, "success"),
        ("doing", None, "running"),
        ("queue", None, "pending"),
        ("mystery", 100, "success"),
        ("mystery", 12, "unknown"),
    ],
)
def test_map_115_remote_status_is_tolerant(raw_status: object, progress: int | None, expected: str) -> None:
    from crawler.service_runtime import map_115_remote_status

    assert map_115_remote_status(raw_status, progress) == expected


def test_extract_115_task_items_supports_nested_shapes() -> None:
    from crawler.service_runtime import extract_115_task_items

    resp = {
        "data": {
            "tasks": [
                {"info_hash": "aaa"},
                {"info_hash": "bbb"},
            ]
        }
    }

    assert extract_115_task_items(resp) == [{"info_hash": "aaa"}, {"info_hash": "bbb"}]


def test_hash_token_bytes_accepts_hex_and_base32() -> None:
    from crawler.service_runtime import hash_token_bytes

    raw = bytes.fromhex("00112233445566778899aabbccddeeff00112233")
    assert hash_token_bytes("00112233445566778899aabbccddeeff00112233") == raw
    assert hash_token_bytes("AAISEM2EKVTHPCEZVK54ZXPO74ABCIRT") == raw


def test_build_job_result_summary_keeps_metrics_and_skip_reason() -> None:
    from crawler.service_runtime import build_job_result_summary

    summary = build_job_result_summary(
        {
            "candidates": 4,
            "saved": 2,
            "detail_enqueued": 1,
            "skipped": True,
            "reason": "disabled",
        }
    )

    assert summary.candidates == 4
    assert summary.saved == 2
    assert summary.detail_enqueued == 1
    assert summary.skipped is True
    assert summary.reason == "disabled"


class _LoopLogger:
    def entry(self, **kwargs):  # type: ignore[no-untyped-def]
        del kwargs
        return contextlib.nullcontext()

    def step(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        del args, kwargs

    def ok(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        del args, kwargs

    def warn(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        del args, kwargs

    def detail(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        del args, kwargs


def test_run_worker_loop_builds_delivery_context_before_reload(monkeypatch) -> None:
    from crawler import service_loops
    from crawler.service_runtime import CrawlerLoopRuntime, DeliveryLoopContext

    calls: list[str] = []
    built: dict[str, DeliveryLoopContext] = {}

    def fake_build_context(**kwargs):  # type: ignore[no-untyped-def]
        calls.append("build")
        loop_ctx = DeliveryLoopContext(runtime=CrawlerLoopRuntime(enabled=True, poll_interval_ms=kwargs["poll_interval_ms"]), **kwargs)
        built["ctx"] = loop_ctx
        return loop_ctx

    async def fake_reload(ctx, *, poll_interval_ms, logger):  # type: ignore[no-untyped-def]
        del ctx, logger
        calls.append("reload")
        built["ctx"].stop_event.set()
        return CrawlerLoopRuntime(enabled=False, poll_interval_ms=poll_interval_ms)

    async def fake_sleep(seconds):  # type: ignore[no-untyped-def]
        calls.append(f"sleep:{seconds}")

    monkeypatch.setattr(service_loops, "_build_delivery_loop_context", fake_build_context)
    monkeypatch.setattr(service_loops, "_try_reload_worker_runtime", fake_reload)
    monkeypatch.setattr(service_loops.asyncio, "sleep", fake_sleep)

    asyncio.run(
        service_loops.run_worker_loop(
            stop_event=asyncio.Event(),
            worker_id="worker-1",
            pool=object(),  # type: ignore[arg-type]
            queue="http",
            ctx={"hello": "world"},
            poll_interval_ms=250,
            logger=_LoopLogger(),
        )
    )

    assert calls[:2] == ["build", "reload"]
    assert built["ctx"].loop_name == "worker:http"
    assert built["ctx"].worker_id == "worker-1"
    assert built["ctx"].poll_interval_ms == 250


def test_try_reload_worker_runtime_fail_closes_worker(monkeypatch) -> None:
    from crawler import loop_sleep_flow

    def fail_load_config():  # type: ignore[no-untyped-def]
        raise RuntimeError("config unavailable")

    monkeypatch.setattr(loop_sleep_flow, "load_crawler_config", fail_load_config)

    runtime = asyncio.run(
        loop_sleep_flow.try_reload_worker_runtime(
            {},
            poll_interval_ms=250,
            logger=_LoopLogger(),
        )
    )

    assert runtime.enabled is False
    assert runtime.poll_interval_ms == 250


def test_run_115_poll_loop_builds_delivery_context_before_optional_cfg(monkeypatch) -> None:
    from crawler import service_loops
    from crawler.service_runtime import CrawlerLoopRuntime, DeliveryLoopContext

    calls: list[str] = []

    def fake_build_context(**kwargs):  # type: ignore[no-untyped-def]
        calls.append("build")
        return DeliveryLoopContext(runtime=CrawlerLoopRuntime(enabled=True, poll_interval_ms=kwargs["poll_interval_ms"]), **kwargs)

    async def fake_load_optional(loop_ctx, *, site, enabled_attr, default_enabled):  # type: ignore[no-untyped-def]
        del site, enabled_attr, default_enabled
        calls.append("load")
        loop_ctx.stop_event.set()
        return SimpleNamespace(enabled=False, poll_interval_ms=loop_ctx.poll_interval_ms), False

    async def fake_sleep(seconds):  # type: ignore[no-untyped-def]
        calls.append(f"sleep:{seconds}")

    monkeypatch.setattr(service_loops, "_build_delivery_loop_context", fake_build_context)
    monkeypatch.setattr(service_loops, "_load_optional_cfg_for_context", fake_load_optional)
    monkeypatch.setattr(service_loops.asyncio, "sleep", fake_sleep)

    asyncio.run(
        service_loops.run_115_poll_loop(
            stop_event=asyncio.Event(),
            pool=object(),  # type: ignore[arg-type]
            poll_interval_ms=500,
            logger=_LoopLogger(),
        )
    )

    assert calls[:2] == ["build", "load"]

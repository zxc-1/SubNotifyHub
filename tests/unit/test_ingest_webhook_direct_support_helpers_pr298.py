from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
USECASE_PATH = ROOT / "application/usecases/ingest_emby_webhook.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_usecase_with_live_support(monkeypatch) -> tuple[ModuleType, list[tuple[str, object]], list[object]]:  # noqa: C901  # modularity: ignore
    sys_modules = __import__("sys").modules
    calls: list[tuple[str, object]] = []
    enqueued_payloads: list[object] = []

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")

    support_module = ModuleType("application.usecases.ingest_emby_webhook_support")

    def _extract_item_fields(payload):  # type: ignore[no-untyped-def]
        calls.append(("extract", payload))
        return ("stub-id", "stub-name", "stub-created")

    def _decorate_payload_metadata(payload):  # type: ignore[no-untyped-def]
        calls.append(("decorate", payload))
        cloned = dict(payload)
        cloned["_decorated"] = True
        return cloned

    def _resolve_ingest_status(result, *, ok: bool):  # type: ignore[no-untyped-def]
        calls.append(("status", {"ok": ok, "status": getattr(result, "status", None)}))
        return "ACCEPTED" if ok else "ERROR"

    def _record_webhook_received() -> None:
        calls.append(("received_metric", None))

    def _record_duplicate_dropped() -> None:
        calls.append(("duplicate_metric", None))

    def _is_duplicate_before_enqueue(deduper, dedup_key: str) -> bool:  # type: ignore[no-untyped-def]
        calls.append(("duplicate_check", {"deduper": deduper, "dedup_key": dedup_key}))
        return False

    def _observe_enqueue_latency(started_monotonic: float) -> None:
        calls.append(("latency", started_monotonic))

    def _mark_dedup_after_success(deduper, dedup_key: str) -> None:  # type: ignore[no-untyped-def]
        calls.append(("mark_dedup", {"deduper": deduper, "dedup_key": dedup_key}))

    def _record_recent_webhook_time(ctx) -> None:  # type: ignore[no-untyped-def]
        calls.append(("recent_time", ctx))

    async def _write_shadow_outbox(**kwargs):  # type: ignore[no-untyped-def]
        calls.append(("shadow", kwargs))

    support_module.extract_item_fields = _extract_item_fields
    support_module.decorate_payload_metadata = _decorate_payload_metadata
    support_module.resolve_ingest_status = _resolve_ingest_status
    support_module.record_webhook_received = _record_webhook_received
    support_module.record_duplicate_dropped = _record_duplicate_dropped
    support_module.is_duplicate_before_enqueue = _is_duplicate_before_enqueue
    support_module.observe_enqueue_latency = _observe_enqueue_latency
    support_module.mark_dedup_after_success = _mark_dedup_after_success
    support_module.record_recent_webhook_time = _record_recent_webhook_time
    support_module.write_shadow_outbox = _write_shadow_outbox

    core_dedup_key = ModuleType("core.dedup_key")
    core_dedup_key.compute_enqueue_dedup = lambda *_args, **_kwargs: ("dedup-1", "", "")

    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger_adapter = lambda *_args, **_kwargs: SimpleNamespace(
        detail=lambda *_a, **_k: None,
        warn_once=lambda *_a, **_k: None,
    )
    core_logging.get_trace_id = lambda: "trace-298"

    core_metrics = ModuleType("core.metrics")
    core_metrics.metrics = SimpleNamespace(
        inc=lambda *_args, **_kwargs: None,
        observe=lambda *_args, **_kwargs: None,
    )

    ports_contracts = ModuleType("ports.contracts")
    ports_contracts.WorkerPort = object

    settings_provider = ModuleType("ports.settings_provider")
    settings_provider.get_settings = lambda: SimpleNamespace(EPISODE_DEDUP_STRATEGY="default")

    module = ModuleType("application.usecases.ingest_emby_webhook")
    module.__file__ = str(USECASE_PATH)
    module.__package__ = "application.usecases"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.ingest_emby_webhook": module,
        "application.usecases.ingest_emby_webhook_support": support_module,
        "core.dedup_key": core_dedup_key,
        "core.logging": core_logging,
        "core.metrics": core_metrics,
        "ports.contracts": ports_contracts,
        "ports.settings_provider": settings_provider,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), module.__dict__)

    class _Worker:
        async def enqueue(self, payload):  # type: ignore[no-untyped-def]
            enqueued_payloads.append(payload)
            return SimpleNamespace(ok=True, status="accepted", reason="")

    module._test_worker = _Worker()
    return module, calls, enqueued_payloads


def test_ingest_webhook_uses_live_support_helpers(monkeypatch) -> None:
    module, calls, enqueued_payloads = _load_usecase_with_live_support(monkeypatch)

    result = asyncio.run(
        module.ingest_emby_webhook(
            {"Event": "library.new", "Item": {"Id": "1", "Name": "Name"}},
            ctx=SimpleNamespace(recent_webhook_times=[]),
            worker=module._test_worker,
            deduper=SimpleNamespace(),
            started_monotonic=123.0,
        )
    )

    assert result.item_id == "stub-id"
    assert result.item_name == "stub-name"
    assert [name for name, _payload in calls] == [
        "received_metric",
        "extract",
        "duplicate_check",
        "decorate",
        "latency",
        "mark_dedup",
        "recent_time",
        "status",
        "shadow",
    ]
    assert enqueued_payloads == [{"Event": "library.new", "Item": {"Id": "1", "Name": "Name"}, "_decorated": True}]


def test_ingest_webhook_source_uses_direct_support_module_import() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "from .ingest_emby_webhook_support import (" in source
    assert "is_duplicate_before_enqueue," in source
    assert "mark_dedup_after_success," in source
    assert "observe_enqueue_latency," in source
    assert "record_duplicate_dropped," in source
    assert "record_recent_webhook_time," in source
    assert "record_webhook_received," in source
    assert "def _extract_item_fields(" not in source
    assert "async def _write_shadow_outbox(" not in source
    assert 'metrics.inc("webhook_received")' not in source
    assert 'metrics.observe("webhook_enqueue_ms"' not in source
    assert "recent_webhook_times" not in source
    assert "deduper.mark(" not in source

from __future__ import annotations

from typing import Any

import pytest

import tg_bot.features.crawler.handlers as handlers
from tg_bot.common.callback_codec import pack


def _callback(data: str) -> dict[str, Any]:
    return {
        "id": "cb-run",
        "data": data,
        "message": {"message_id": 601, "chat": {"id": 1101, "type": "private"}},
        "from": {"id": 2202},
    }


@pytest.fixture
def capture_tg(monkeypatch: pytest.MonkeyPatch) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]]:
    edits: list[dict[str, Any]] = []
    sends: list[dict[str, Any]] = []
    answers: list[tuple[str, str]] = []

    async def _edit(chat_id: int, message_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})

    async def _send(chat_id: int, text: str, reply_markup=None) -> None:  # type: ignore[no-untyped-def]
        sends.append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})

    async def _answer(cbid: str, text: str, *args: Any, **kwargs: Any) -> None:
        del args, kwargs
        answers.append((cbid, text))

    monkeypatch.setattr(handlers, "tg_edit_message_kb", _edit)
    monkeypatch.setattr(handlers, "tg_send_message", _send)
    monkeypatch.setattr(handlers, "tg_answer_callback", _answer)
    return edits, sends, answers


@pytest.mark.asyncio
async def test_plan_save_create_uses_draft_payload_without_id_and_clears_draft(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg
    created: list[dict[str, Any]] = []

    async def _create(payload: dict[str, Any]) -> str:
        created.append(payload)
        return "new-plan-id"

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, **created[-1], "last_run_summary": {}}

    monkeypatch.setattr(handlers, "_create_plan_for_tg", _create, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "name"})))
    assert await handlers.handle_plan_draft_text(chat_id=1101, user_id=2202, text="保存计划") is True
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_set_freq", {"value": "daily"})))

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_save", {})))

    assert created == [
        {
            "name": "保存计划",
            "enabled": True,
            "sources": ["sehuatang"],
            "sections": {},
            "keywords": [],
            "page_limit": 9,
            "freq": "daily",
        }
    ]
    assert handlers._get_active_plan_draft_for_tg(1101, 2202) is None
    assert "📄 保存计划" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_plan_save_edit_updates_existing_plan_with_id(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    updates: list[tuple[str, dict[str, Any]]] = []

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {
            "id": plan_id,
            "name": "旧计划",
            "enabled": False,
            "sources": ["t66y"],
            "sections": {},
            "keywords": ["旧"],
            "page_limit": 3,
            "freq": "manual",
            "last_run_summary": {},
        }

    async def _update(plan_id: str, payload: dict[str, Any]) -> str:
        updates.append((plan_id, payload))
        return plan_id

    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)
    monkeypatch.setattr(handlers, "_update_plan_for_tg", _update, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_edit", {"id": "plan-1"})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "keywords"})))
    assert await handlers.handle_plan_draft_text(chat_id=1101, user_id=2202, text="新 4K") is True

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_save", {})))

    assert updates == [
        (
            "plan-1",
            {
                "name": "旧计划",
                "enabled": False,
                "sources": ["t66y"],
                "sections": {},
                "keywords": ["新", "4K"],
                "page_limit": 1,
                "freq": "manual",
            },
        )
    ]
    assert handlers._get_active_plan_draft_for_tg(1101, 2202) is None


@pytest.mark.asyncio
async def test_plan_save_run_saves_first_then_runs_saved_plan_id(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, sends, _answers = capture_tg
    calls: list[tuple[str, Any]] = []

    async def _create(payload: dict[str, Any]) -> str:
        calls.append(("create", payload["name"]))
        return "saved-plan-id"

    async def _run(plan_id: str) -> dict[str, Any]:
        calls.append(("run", plan_id))
        return {"plan_id": plan_id, "run_id": "run-1", "planned": 2, "processed": 2, "failed": 0, "duration_s": 1.25, "stop_reason": "queue_empty"}

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "name": "保存后执行", "sources": ["sehuatang"], "sections": {}, "keywords": [], "page_limit": 9, "freq": "manual"}

    monkeypatch.setattr(handlers, "_create_plan_for_tg", _create, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", _run, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "name"})))
    assert await handlers.handle_plan_draft_text(chat_id=1101, user_id=2202, text="保存后执行") is True

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_save_run", {})))

    assert calls == [("create", "保存后执行"), ("run", "saved-plan-id")]
    assert handlers._get_active_plan_draft_for_tg(1101, 2202) is None
    assert sends == []
    assert "采集完成" in edits[-1]["text"]
    assert "run-1" in edits[-1]["text"]
    kb_text = str(edits[-1]["reply_markup"])
    assert "🆕 查看最近入库" in kb_text
    assert "📄 返回计划详情" in kb_text
    assert "📋 返回计划列表" in kb_text


@pytest.mark.asyncio
async def test_plan_run_requires_confirmation_and_runs_bound_plan_id(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, sends, _answers = capture_tg
    runs: list[str] = []

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "name": "默认计划", "sources": ["sehuatang"], "sections": {}, "keywords": [], "page_limit": 9, "freq": "manual"}

    async def _run(plan_id: str) -> dict[str, Any]:
        runs.append(plan_id)
        return {"plan_id": plan_id, "run_id": "run-confirm", "planned": 1, "processed": 1, "failed": 0, "duration_s": 0.5, "stop_reason": "queue_empty"}

    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", _run, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_run_confirm", {"id": "plan-1"})))

    assert runs == []
    assert "确认执行采集计划？" in edits[-1]["text"]
    assert "▶️ 确认执行" in str(edits[-1]["reply_markup"])

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_run", {"id": "plan-1"})))

    assert runs == ["plan-1"]
    assert sends == []
    assert "采集完成" in edits[-1]["text"]
    assert "run-confirm" in edits[-1]["text"]
    kb_text = str(edits[-1]["reply_markup"])
    assert "🆕 查看最近入库" in kb_text
    assert "📄 返回计划详情" in kb_text
    assert "📋 返回计划列表" in kb_text


@pytest.mark.asyncio
async def test_plan_run_reports_busy_scheduled_run_instead_of_generic_failure(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    # 定时 run 还在抓时不启动：告诉用户原因，而不是「❌ 操作失败，请稍后重试」
    import crawler.runtime as crawler_runtime

    edits, sends, _answers = capture_tg

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "name": "定时计划", "sources": ["sehuatang"], "sections": {}, "keywords": [], "page_limit": 9, "freq": "daily"}

    async def _busy(plan_id: str) -> dict[str, Any]:
        raise crawler_runtime.PlanRunBusyError(plan_id=plan_id, run_id="run-cron-1", trigger="cron")

    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", _busy, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_run", {"id": "plan-1"})))

    assert sends == []
    assert "定时抓取还在进行" in edits[-1]["text"]
    assert "定时计划" in edits[-1]["text"]
    assert "📄 返回计划详情" in str(edits[-1]["reply_markup"])


@pytest.mark.asyncio
async def test_plan_run_tells_when_scheduled_retries_will_run(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    # 定时 run 只在等重试（刚失败、还在熔断冷却）：说清几个页面、约多久后重试，不说「还在进行」
    import crawler.runtime as crawler_runtime

    edits, _sends, _answers = capture_tg

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "name": "定时计划", "sources": ["sehuatang"], "sections": {}, "keywords": [], "page_limit": 9, "freq": "daily"}

    async def _busy(plan_id: str) -> dict[str, Any]:
        raise crawler_runtime.PlanRunBusyError(plan_id=plan_id, run_id="run-cron-1", trigger="cron", retry_jobs=2, expedited_jobs=2, retry_in_s=150)

    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", _busy, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_run", {"id": "plan-1"})))

    text = edits[-1]["text"]
    assert "定时计划" in text and "2 个页面" in text and "约 3 分钟后重试" in text
    assert "定时抓取还在进行" not in text


@pytest.mark.asyncio
async def test_plan_run_paths_never_call_legacy_run_once_none(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    import crawler.runtime as crawler_runtime

    async def _legacy_run_once(_state: Any = None) -> dict[str, Any]:
        raise AssertionError("legacy run_once(None) must not be called")

    async def _run_plan_once(plan_id: str) -> dict[str, Any]:
        return {"plan_id": plan_id, "run_id": "run-safe", "planned": 0, "processed": 0, "failed": 0, "duration_s": 0, "stop_reason": "queue_empty"}

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "name": "安全计划", "sources": ["sehuatang"], "sections": {}, "keywords": [], "page_limit": 9, "freq": "manual"}

    monkeypatch.setattr(crawler_runtime, "run_once", _legacy_run_once)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", _run_plan_once, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_run", {"id": "plan-safe"})))

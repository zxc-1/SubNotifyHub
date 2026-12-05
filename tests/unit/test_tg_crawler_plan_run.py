from __future__ import annotations

import asyncio
from typing import Any

import pytest

import tg_bot.features.crawler.handlers as handlers
import tg_bot.features.crawler.plan_draft as plan_draft
from tg_bot.common.callback_codec import pack


def _callback(data: str, *, message_id: int = 601) -> dict[str, Any]:
    return {
        "id": "cb-run",
        "data": data,
        "message": {"message_id": message_id, "chat": {"id": 1101, "type": "private"}},
        "from": {"id": 2202},
    }


def _plan_run_tasks() -> list[asyncio.Task[Any]]:
    return [task for task in asyncio.all_tasks() if task.get_name().startswith("tg_crawler_plan_run:")]


async def _plan_run_finished() -> None:
    """立即运行放在后台：回调先返回，等那一轮跑完再看结果。"""
    tasks = _plan_run_tasks()
    if tasks:
        await asyncio.wait(tasks, timeout=2)


def _run_done(jobs: int = 1, saved: int = 0) -> dict[str, Any]:
    """run_plan_once 带回的这一轮 run 的状态：这一轮已经跑完。"""
    summary = {"jobs_total": jobs, "jobs_pending": 0, "jobs_running": 0, "jobs_done": jobs, "jobs_failed": 0, "saved": saved, "errors": 0}
    return {"run_status": "success", "run_summary": summary, "run_duration_s": 0.5}


def _summary(plan_id: str, run_id: str = "run-1") -> dict[str, Any]:
    return {"plan_id": plan_id, "run_id": run_id, "planned": 1, "processed": 1, "failed": 0, "duration_s": 0.5, "stop_reason": "queue_empty", **_run_done()}


async def _named_plan(plan_id: str) -> dict[str, Any]:
    return {"id": plan_id, "name": "默认计划", "sources": ["sehuatang"], "sections": {}, "keywords": [], "page_limit": 9, "freq": "manual"}


@pytest.fixture(autouse=True)
def _no_round_left_over(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(plan_draft, "_PLAN_RUNS_IN_FLIGHT", {}, raising=False)
    monkeypatch.setattr(plan_draft, "_SAVED_DRAFT_MESSAGES", {}, raising=False)
    monkeypatch.setattr(plan_draft, "_SAVING_DRAFTS", set(), raising=False)


@pytest.fixture
def resent(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """最终回执编辑说不准时改发的那条和删掉的原消息；一直替换掉，免得用例真去调 Telegram。"""
    calls: dict[str, list[Any]] = {"send": [], "delete": []}

    async def _send_ret(chat_id: int, text: str, reply_markup=None, **_kwargs: Any) -> int:  # type: ignore[no-untyped-def]
        calls["send"].append({"chat_id": chat_id, "text": text, "reply_markup": reply_markup})
        return 9001

    async def _delete(chat_id: int, message_id: int) -> bool:
        calls["delete"].append((chat_id, message_id))
        return True

    monkeypatch.setattr(handlers, "tg_send_message_ret", _send_ret)
    monkeypatch.setattr("ports.tg_bot_api.tg_send_message_ret", _send_ret)
    monkeypatch.setattr("ports.tg_bot_api.tg_delete_message", _delete)
    return calls


@pytest.fixture
def capture_tg(monkeypatch: pytest.MonkeyPatch, resent: dict[str, list[Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]]:
    del resent
    edits: list[dict[str, Any]] = []
    sends: list[dict[str, Any]] = []
    answers: list[tuple[str, str]] = []

    async def _edit(chat_id: int, message_id: int, text: str, reply_markup=None) -> bool:  # type: ignore[no-untyped-def]
        # 编辑接口改好时返回 True；None 表示说不准（最终回执会改发）
        edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})
        return True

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
        return {
            "plan_id": plan_id,
            "run_id": "run-1",
            "planned": 2,
            "processed": 2,
            "failed": 0,
            "duration_s": 1.25,
            "stop_reason": "queue_empty",
            **_run_done(2),
        }

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "name": "保存后执行", "sources": ["sehuatang"], "sections": {}, "keywords": [], "page_limit": 9, "freq": "manual"}

    monkeypatch.setattr(handlers, "_create_plan_for_tg", _create, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", _run, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "name"})))
    assert await handlers.handle_plan_draft_text(chat_id=1101, user_id=2202, text="保存后执行") is True

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_save_run", {})))
    await _plan_run_finished()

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
        return {
            "plan_id": plan_id,
            "run_id": "run-confirm",
            "planned": 1,
            "processed": 1,
            "failed": 0,
            "duration_s": 0.5,
            "stop_reason": "queue_empty",
            **_run_done(),
        }

    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", _run, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_run_confirm", {"id": "plan-1"})))

    assert runs == []
    assert "确认执行采集计划？" in edits[-1]["text"]
    assert "▶️ 确认执行" in str(edits[-1]["reply_markup"])

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_run", {"id": "plan-1"})))
    await _plan_run_finished()

    assert runs == ["plan-1"]
    assert sends == []
    assert "采集完成" in edits[-1]["text"]
    assert "run-confirm" in edits[-1]["text"]
    kb_text = str(edits[-1]["reply_markup"])
    assert "🆕 查看最近入库" in kb_text
    assert "📄 返回计划详情" in kb_text
    assert "📋 返回计划列表" in kb_text


@pytest.mark.asyncio
async def test_plan_run_waits_for_background_jobs_before_reporting(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    """立即执行先返回、剩下的作业还在后台 worker 手里：等这一轮跑完再出结果，数字取整轮的汇总。

    验证环境实测：原来立即执行跑完自己那 1 个作业就报「采集完成 · 新增 1」，这一轮其实还在跑。
    """
    edits, sends, _answers = capture_tg
    waited: list[str] = []

    async def _run(plan_id: str) -> dict[str, Any]:
        running = {"jobs_total": 8, "jobs_pending": 0, "jobs_running": 7, "jobs_done": 1, "jobs_failed": 0, "saved": 0, "errors": 0}
        return {
            "plan_id": plan_id,
            "run_id": "run-bg",
            "planned": 8,
            "processed": 1,
            "failed": 0,
            "duration_s": 3.2,
            "stop_reason": "queue_empty",
            "run_status": "running",
            "run_summary": running,
            "run_duration_s": 3.2,
        }

    async def _wait(run_id: str, *, on_progress: Any) -> dict[str, Any]:
        waited.append(run_id)
        half = {"jobs_total": 8, "jobs_pending": 0, "jobs_running": 4, "jobs_done": 4, "jobs_failed": 0, "saved": 60, "errors": 0}
        await on_progress({"run_status": "running", "run_summary": half})
        # 一分钟内又有进展：不再改消息（最多一分钟改一次）
        await on_progress({"run_status": "running", "run_summary": {**half, "jobs_running": 3, "jobs_done": 5, "saved": 75}})
        done = {"jobs_total": 8, "jobs_pending": 0, "jobs_running": 0, "jobs_done": 8, "jobs_failed": 0, "saved": 120, "errors": 0}
        return {"run_status": "success", "run_summary": done, "run_duration_s": 16.4, "wait_result": "finished"}

    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", _run, raising=False)
    monkeypatch.setattr(handlers, "_wait_run_end_for_tg", _wait, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_run", {"id": "plan-bg"})))
    await _plan_run_finished()

    assert waited == ["run-bg"]
    assert sends == []
    assert edits[0]["text"].startswith("⏳ 正在执行计划「默认计划」")
    progress = [e for e in edits if "还在后台抓取" in e["text"]]
    assert [e["text"] for e in progress] == ["⏳ 计划「默认计划」还在后台抓取：已入库 60 条，任务 4/8 结束，还剩 4 个。\n\n全部跑完后这条消息会更新。"]
    # 跑完之前不给按钮：结果会写进这条消息
    assert [e["reply_markup"] for e in progress] == [{"inline_keyboard": []}]
    final = edits[-1]["text"]
    assert final.startswith("🔞【NSFW 采集完成】")
    assert "📥 入库 120 条" in final and "📋 任务 8/8 完成" in final and "⏱ 用时：16.4 秒" in final
    assert "🆕 查看最近入库" in str(edits[-1]["reply_markup"])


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
    await _plan_run_finished()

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
    await _plan_run_finished()

    text = edits[-1]["text"]
    assert "定时计划" in text and "2 个页面" in text and "约 3 分钟后重试" in text
    assert "定时抓取还在进行" not in text


@pytest.mark.asyncio
async def test_plan_run_says_the_previous_run_now_is_still_crawling(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    # 网页上点的那一轮还在后台抓：挡住的是上一次立即运行，不能说成定时抓取
    import crawler.runtime as crawler_runtime

    edits, sends, _answers = capture_tg

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "name": "手动计划", "sources": ["sehuatang"], "sections": {}, "keywords": [], "page_limit": 9, "freq": "manual"}

    async def _busy(plan_id: str) -> dict[str, Any]:
        raise crawler_runtime.PlanRunBusyError(plan_id=plan_id, run_id="run-manual-1", trigger="manual")

    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", _busy, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_run", {"id": "plan-1"})))
    await _plan_run_finished()

    assert sends == []
    text = edits[-1]["text"]
    assert text.startswith("⏳ 计划「手动计划」：上一轮立即运行还在后台抓取，本次立即运行没有启动（不会重复抓取）。")
    assert "定时" not in text
    assert "📄 返回计划详情" in str(edits[-1]["reply_markup"])


@pytest.mark.asyncio
async def test_plan_run_paths_never_call_legacy_run_once_none(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    import crawler.runtime as crawler_runtime

    async def _legacy_run_once(_state: Any = None) -> dict[str, Any]:
        raise AssertionError("legacy run_once(None) must not be called")

    async def _run_plan_once(plan_id: str) -> dict[str, Any]:
        return {
            "plan_id": plan_id,
            "run_id": "run-safe",
            "planned": 0,
            "processed": 0,
            "failed": 0,
            "duration_s": 0,
            "stop_reason": "queue_empty",
            **_run_done(0),
        }

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "name": "安全计划", "sources": ["sehuatang"], "sections": {}, "keywords": [], "page_limit": 9, "freq": "manual"}

    monkeypatch.setattr(crawler_runtime, "run_once", _legacy_run_once)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", _run_plan_once, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_run", {"id": "plan-safe"})))
    await _plan_run_finished()


class _BlockedRound:
    """一轮采集：卡在 release 上，模拟要跑很久；failure 不为空时放开后抛出来。"""

    def __init__(self, failure: BaseException | None = None) -> None:
        self.runs: list[str] = []
        self.release = asyncio.Event()
        self.failure = failure

    async def __call__(self, plan_id: str) -> dict[str, Any]:
        self.runs.append(plan_id)
        await self.release.wait()
        if self.failure is not None:
            raise self.failure
        return _summary(plan_id, run_id=f"run-{len(self.runs)}")


async def _tap(data: str, *, message_id: int = 601) -> None:
    # 回调必须马上返回：等一轮跑完的话这里会超时，不会把测试挂住
    await asyncio.wait_for(handlers.process_crawler_callback(_callback(data, message_id=message_id)), timeout=1)
    await asyncio.sleep(0)


async def _tap_run(plan_id: str = "plan-1", *, message_id: int = 601) -> None:
    await _tap(pack("tgc:", "plan_run", {"id": plan_id}), message_id=message_id)


@pytest.mark.asyncio
async def test_plan_run_answers_right_away_and_reports_when_the_round_finishes(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    # 以前回调等整轮跑完（最多 120 秒）：轮询逐条处理 update，这段时间机器人对谁都不回；webhook 请求挂这么久 Telegram 可能重投
    edits, sends, _answers = capture_tg
    blocked = _BlockedRound()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)

    await _tap_run()

    assert blocked.runs == ["plan-1"]
    assert "正在执行" in edits[-1]["text"] and "默认计划" in edits[-1]["text"]
    assert edits[-1]["reply_markup"] == {"inline_keyboard": []}

    blocked.release.set()
    await _plan_run_finished()

    assert sends == []
    assert edits[-1]["message_id"] == 601
    assert "采集完成" in edits[-1]["text"] and "run-1" in edits[-1]["text"]
    assert "📄 返回计划详情" in str(edits[-1]["reply_markup"])


@pytest.mark.asyncio
async def test_second_tap_on_the_same_message_during_a_round_changes_nothing(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, sends, _answers = capture_tg
    blocked = _BlockedRound()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)

    await _tap_run()
    edits_after_first_tap = list(edits)
    await _tap_run()

    assert edits == edits_after_first_tap
    assert sends == []
    assert len(_plan_run_tasks()) == 1

    blocked.release.set()
    await _plan_run_finished()

    assert blocked.runs == ["plan-1"]


@pytest.mark.asyncio
async def test_tap_from_another_message_during_a_round_says_where_the_result_goes(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg
    blocked = _BlockedRound()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)

    await _tap_run(message_id=601)
    await _tap_run(message_id=777)

    assert edits[-1]["message_id"] == 777
    assert "已经在执行" in edits[-1]["text"] and "默认计划" in edits[-1]["text"]
    assert "📄 返回计划详情" in str(edits[-1]["reply_markup"])

    blocked.release.set()
    await _plan_run_finished()

    assert blocked.runs == ["plan-1"]
    assert edits[-1]["message_id"] == 601
    assert "采集完成" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_different_plans_run_side_by_side(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    _edits, _sends, _answers = capture_tg
    blocked = _BlockedRound()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)

    await _tap_run("plan-a", message_id=601)
    await _tap_run("plan-b", message_id=602)

    assert blocked.runs == ["plan-a", "plan-b"]

    blocked.release.set()
    await _plan_run_finished()


@pytest.mark.asyncio
async def test_plan_can_run_again_once_the_round_is_over(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg
    blocked = _BlockedRound()
    blocked.release.set()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)

    await _tap_run()
    await _plan_run_finished()
    await _tap_run()
    await _plan_run_finished()

    assert blocked.runs == ["plan-1", "plan-1"]
    assert "run-2" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_failed_round_replaces_the_running_message_and_frees_the_plan(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    # 后台没有回调入口的兜底：出错不改消息的话会一直停在「正在执行」
    edits, sends, _answers = capture_tg
    blocked = _BlockedRound(failure=RuntimeError("secret upstream detail"))
    blocked.release.set()
    warned: list[dict[str, Any]] = []
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)
    monkeypatch.setattr(plan_draft.biz, "warn", lambda _message, **fields: warned.append(fields))

    await _tap_run()
    await _plan_run_finished()

    assert [(item["计划"], item["错误"]) for item in warned] == [("plan-1", "secret upstream detail")]
    assert sends == []
    assert edits[-1]["message_id"] == 601
    assert "失败" in edits[-1]["text"]
    assert "secret upstream detail" not in edits[-1]["text"]
    assert "📄 返回计划详情" in str(edits[-1]["reply_markup"])

    blocked.failure = None
    await _tap_run()
    await _plan_run_finished()

    assert "采集完成" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_stopping_the_service_mid_round_rewrites_the_message_and_stays_cancelled(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg
    blocked = _BlockedRound()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)

    await _tap_run()
    (task,) = _plan_run_tasks()
    task.cancel()
    await asyncio.wait([task], timeout=2)

    assert task.cancelled()
    assert edits[-1]["message_id"] == 601
    assert "服务停止" in edits[-1]["text"]
    assert "📄 返回计划详情" in str(edits[-1]["reply_markup"])

    blocked.release.set()
    await _tap_run()
    await _plan_run_finished()

    assert "采集完成" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_failed_rewrite_during_shutdown_still_stays_cancelled_and_frees_the_plan(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    _edits, _sends, _answers = capture_tg
    blocked = _BlockedRound()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)

    await _tap_run()

    async def _edit_fails(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("telegram down")

    monkeypatch.setattr(handlers, "tg_edit_message_kb", _edit_fails)
    (task,) = _plan_run_tasks()
    task.cancel()
    await asyncio.wait([task], timeout=2)

    assert task.cancelled()
    assert plan_draft._PLAN_RUNS_IN_FLIGHT == {}


@pytest.mark.asyncio
async def test_round_does_not_start_when_the_running_message_cannot_be_written(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    # 「正在执行」都写不进去时不开跑：用户看到的是失败提示，可以再点一次
    _edits, sends, _answers = capture_tg
    blocked = _BlockedRound()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)

    async def _edit_fails(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("telegram down")

    monkeypatch.setattr(handlers, "tg_edit_message_kb", _edit_fails)

    await _tap_run()

    assert blocked.runs == []
    assert _plan_run_tasks() == []
    assert plan_draft._PLAN_RUNS_IN_FLIGHT == {}
    assert "失败" in sends[-1]["text"]


@pytest.mark.asyncio
async def test_second_tap_on_save_and_run_leaves_the_running_message_alone(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    # 第一下保存时清掉了草稿：第二下不能再报「当前没有正在编辑的采集计划」，那样用户会以为没保存上
    edits, _sends, _answers = capture_tg
    blocked = _BlockedRound()
    created: list[str] = []

    async def _create(payload: dict[str, Any]) -> str:
        created.append(payload["name"])
        return "saved-plan-id"

    monkeypatch.setattr(handlers, "_create_plan_for_tg", _create, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)

    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_new", {})))
    await handlers.process_crawler_callback(_callback(pack("tgc:", "plan_field", {"field": "name"})))
    assert await handlers.handle_plan_draft_text(chat_id=1101, user_id=2202, text="保存后执行") is True

    await _tap(pack("tgc:", "plan_save_run", {}))
    edits_after_first_tap = list(edits)
    await _tap(pack("tgc:", "plan_save_run", {}))

    assert edits == edits_after_first_tap
    assert "正在执行" in edits[-1]["text"]

    blocked.release.set()
    await _plan_run_finished()

    assert created == ["保存后执行"]
    assert blocked.runs == ["saved-plan-id"]
    assert "采集完成" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_save_and_run_from_another_message_still_says_when_there_is_no_draft(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    # 只有这条消息自己发起的那一轮才算连点；别的消息没草稿时照常提示
    edits, _sends, _answers = capture_tg
    blocked = _BlockedRound()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)

    await _tap_run(message_id=601)
    await _tap(pack("tgc:", "plan_save_run", {}), message_id=777)

    assert edits[-1]["message_id"] == 777
    assert "当前没有正在编辑的采集计划" in edits[-1]["text"]

    blocked.release.set()
    await _plan_run_finished()


async def _draft_named(name: str, *, message_id: int = 601) -> None:
    await _tap(pack("tgc:", "plan_new", {}), message_id=message_id)
    await _tap(pack("tgc:", "plan_field", {"field": "name"}), message_id=message_id)
    assert await handlers.handle_plan_draft_text(chat_id=1101, user_id=2202, text=name) is True


@pytest.mark.asyncio
async def test_late_second_tap_on_save_and_run_after_the_round_keeps_the_result(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    # 第二下晚到、这一轮已经跑完：也不能把结果盖成「当前没有正在编辑的采集计划」
    edits, sends, _answers = capture_tg
    created: list[str] = []

    async def _create(payload: dict[str, Any]) -> str:
        created.append(payload["name"])
        return "saved-plan-id"

    blocked = _BlockedRound()
    blocked.release.set()
    monkeypatch.setattr(handlers, "_create_plan_for_tg", _create, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)

    await _draft_named("保存后执行")
    await _tap(pack("tgc:", "plan_save_run", {}))
    await _plan_run_finished()
    edits_after_round = list(edits)
    assert "采集完成" in edits[-1]["text"]

    await _tap(pack("tgc:", "plan_save_run", {}))
    await _plan_run_finished()

    assert edits == edits_after_round
    assert sends == []
    assert created == ["保存后执行"]
    assert blocked.runs == ["saved-plan-id"]


@pytest.mark.asyncio
async def test_second_tap_on_save_keeps_the_plan_detail(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, sends, _answers = capture_tg
    created: list[str] = []

    async def _create(payload: dict[str, Any]) -> str:
        created.append(payload["name"])
        return "saved-plan-id"

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {**(await _named_plan(plan_id)), "name": "只保存", "last_run_summary": {}}

    monkeypatch.setattr(handlers, "_create_plan_for_tg", _create, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)

    await _draft_named("只保存")
    await _tap(pack("tgc:", "plan_save", {}))
    edits_after_save = list(edits)
    assert "📄 只保存" in edits[-1]["text"]

    await _tap(pack("tgc:", "plan_save", {}))

    assert edits == edits_after_save
    assert sends == []
    assert created == ["只保存"]


@pytest.mark.asyncio
async def test_save_tap_on_another_message_after_saving_still_says_there_is_no_draft(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    # 只认保存时点的那条消息：旧消息上残留的保存按钮照常提示没有草稿
    edits, _sends, _answers = capture_tg

    async def _create(_payload: dict[str, Any]) -> str:
        return "saved-plan-id"

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {**(await _named_plan(plan_id)), "last_run_summary": {}}

    monkeypatch.setattr(handlers, "_create_plan_for_tg", _create, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)

    await _draft_named("计划甲", message_id=601)
    await _tap(pack("tgc:", "plan_save", {}), message_id=601)
    await _tap(pack("tgc:", "plan_save", {}), message_id=777)

    assert edits[-1]["message_id"] == 777
    assert "当前没有正在编辑的采集计划" in edits[-1]["text"]


@pytest.mark.asyncio
async def test_new_draft_after_saving_saves_normally(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    edits, _sends, _answers = capture_tg
    created: list[str] = []

    async def _create(payload: dict[str, Any]) -> str:
        created.append(payload["name"])
        return f"plan-{len(created)}"

    async def _get_plan(plan_id: str) -> dict[str, Any]:
        return {**(await _named_plan(plan_id)), "name": created[-1], "last_run_summary": {}}

    monkeypatch.setattr(handlers, "_create_plan_for_tg", _create, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _get_plan, raising=False)

    await _draft_named("第一个")
    await _tap(pack("tgc:", "plan_save", {}))
    await _draft_named("第二个")
    await _tap(pack("tgc:", "plan_save", {}))

    assert created == ["第一个", "第二个"]
    assert "📄 第二个" in edits[-1]["text"]


def _unclear_when(marker: str, edits: list[dict[str, Any]]):  # type: ignore[no-untyped-def]
    """编辑接口：文字里有 marker 的那次结果说不准（返回 None），其余改好。"""

    async def _edit(chat_id: int, message_id: int, text: str, reply_markup=None) -> bool | None:  # type: ignore[no-untyped-def]
        edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})
        return None if marker in text else True

    return _edit


@pytest.mark.asyncio
async def test_round_result_is_resent_when_the_edit_is_unclear(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
    resent: dict[str, list[Any]],
) -> None:
    # 结果编辑说不准：消息可能还停在「正在执行」，用户以为没跑又点一次。改发一条结果，删掉原消息
    edits, _sends, _answers = capture_tg
    blocked = _BlockedRound()
    blocked.release.set()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _unclear_when("采集完成", edits))

    await _tap_run()
    await _plan_run_finished()

    assert len(resent["send"]) == 1
    assert "采集完成" in resent["send"][0]["text"] and "run-1" in resent["send"][0]["text"]
    assert "📄 返回计划详情" in str(resent["send"][0]["reply_markup"])
    assert resent["delete"] == [(1101, 601)]


@pytest.mark.asyncio
async def test_failure_notice_is_resent_when_the_edit_is_unclear(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
    resent: dict[str, list[Any]],
) -> None:
    edits, _sends, _answers = capture_tg
    blocked = _BlockedRound(failure=RuntimeError("secret upstream detail"))
    blocked.release.set()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)
    monkeypatch.setattr(plan_draft.biz, "warn", lambda _message, **_fields: None)
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _unclear_when("失败", edits))

    await _tap_run()
    await _plan_run_finished()

    assert len(resent["send"]) == 1
    assert "失败" in resent["send"][0]["text"]
    assert "secret upstream detail" not in resent["send"][0]["text"]
    assert resent["delete"] == [(1101, 601)]
    assert plan_draft._PLAN_RUNS_IN_FLIGHT == {}


@pytest.mark.asyncio
async def test_busy_notice_is_resent_when_the_edit_is_unclear(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
    resent: dict[str, list[Any]],
) -> None:
    import crawler.runtime as crawler_runtime

    edits, _sends, _answers = capture_tg

    async def _busy(plan_id: str) -> dict[str, Any]:
        raise crawler_runtime.PlanRunBusyError(plan_id=plan_id, run_id="run-cron-1", trigger="cron")

    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", _busy, raising=False)
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _unclear_when("定时抓取还在进行", edits))

    await _tap_run()
    await _plan_run_finished()

    assert len(resent["send"]) == 1
    assert "定时抓取还在进行" in resent["send"][0]["text"]
    assert resent["delete"] == [(1101, 601)]


@pytest.mark.asyncio
async def test_round_result_edit_that_works_is_not_resent(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
    resent: dict[str, list[Any]],
) -> None:
    _edits, _sends, _answers = capture_tg
    blocked = _BlockedRound()
    blocked.release.set()
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)

    await _tap_run()
    await _plan_run_finished()

    assert resent == {"send": [], "delete": []}


@pytest.mark.asyncio
async def test_concurrent_second_tap_on_save_and_run_saves_and_runs_once(
    monkeypatch: pytest.MonkeyPatch,
    capture_tg: tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]],
) -> None:
    # webhook 模式下两下可能并发：第一下还在写库、草稿还在，第二下不能再建一个计划、再跑一轮
    edits, _sends, _answers = capture_tg
    created: list[str] = []
    gate = asyncio.Event()

    async def _create(payload: dict[str, Any]) -> str:
        created.append(payload["name"])
        await gate.wait()
        return "saved-plan-id"

    blocked = _BlockedRound()
    blocked.release.set()
    monkeypatch.setattr(handlers, "_create_plan_for_tg", _create, raising=False)
    monkeypatch.setattr(handlers, "_run_plan_once_for_tg", blocked, raising=False)
    monkeypatch.setattr(handlers, "_get_plan_for_tg", _named_plan, raising=False)

    await _draft_named("并发保存")
    first = asyncio.create_task(handlers.process_crawler_callback(_callback(pack("tgc:", "plan_save_run", {}))))
    while not created:
        await asyncio.sleep(0)
    await _tap(pack("tgc:", "plan_save_run", {}))
    gate.set()
    await asyncio.wait_for(first, timeout=2)
    await _plan_run_finished()

    assert created == ["并发保存"]
    assert blocked.runs == ["saved-plan-id"]
    assert not any("当前没有正在编辑的采集计划" in edit["text"] for edit in edits)
    assert "采集完成" in edits[-1]["text"]

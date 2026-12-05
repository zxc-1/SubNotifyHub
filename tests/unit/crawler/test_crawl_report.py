"""立即运行结果消息（网页、TG 共用）：标题按这一轮是否真的跑完，数字取 run 汇总。

原来「🆕 新增」显示的是立即执行亲手跑完的作业数（processed），更新 / 跳过永远是 0，
没跑完也报「采集完成」；「📂 板块统计」其实只是计划里选的板块。
"""

from __future__ import annotations

from crawler.notify import build_crawl_report, format_crawl_message

_PLAN = {"id": "p1", "name": "夜间计划", "sources": ["sehuatang", "t66y"], "sections": {"sehuatang": ["亚洲有码", "高清中文字幕"]}}


def _result(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "run_id": "run-1",
        "plan_id": "p1",
        "planned": 8,
        "processed": 1,
        "failed": 0,
        "duration_s": 369.832,
        "stop_reason": "budget_time",
        "run_status": "success",
        "run_duration_s": 1323.2,
        "run_summary": {"jobs_total": 8, "jobs_pending": 0, "jobs_running": 0, "jobs_done": 8, "jobs_failed": 0, "saved": 2160, "errors": 0},
    }
    base.update(overrides)
    return base


def test_finished_run_reports_saved_items_of_the_whole_run() -> None:
    text = format_crawl_message(build_crawl_report(_result(), _PLAN))

    assert text.startswith("🔞【NSFW 采集完成】")
    assert "📥 入库 2160 条" in text
    assert "📋 任务 8/8 完成" in text
    assert "⏱ 用时：22 分 3 秒" in text
    assert "📡 源：sehuatang, t66y" in text
    assert "- sehuatang：亚洲有码, 高清中文字幕\n- t66y：默认" in text
    assert "📂 采集板块" in text
    assert text.rstrip().endswith("run_id=run-1")
    # 立即执行亲手跑完的作业数不再冒充「新增」，内部的停止原因也不再露给用户
    assert "新增" not in text and "stop=" not in text and "板块统计" not in text


def test_finished_run_with_failed_jobs_says_so() -> None:
    summary = {"jobs_total": 8, "jobs_pending": 0, "jobs_running": 0, "jobs_done": 7, "jobs_failed": 1, "saved": 300, "errors": 2}
    text = format_crawl_message(build_crawl_report(_result(run_status="failed", run_summary=summary), _PLAN))

    assert text.startswith("🔞【NSFW 采集结束：有任务失败】")
    assert "📋 任务 7/8 完成，1 个失败" in text
    assert "❌ 出错条目 2" in text


def test_unfinished_run_is_not_reported_as_done() -> None:
    summary = {"jobs_total": 8, "jobs_pending": 5, "jobs_running": 2, "jobs_done": 1, "jobs_failed": 0, "saved": 270, "errors": 0}
    text = format_crawl_message(build_crawl_report(_result(run_status="running", run_summary=summary, wait_result="no_workers", run_duration_s=372.0), _PLAN))

    assert text.startswith("⏳【NSFW 采集还没跑完】")
    assert "采集完成" not in text
    assert "📥 入库 270 条" in text
    assert "📋 任务 1/8 完成，还剩 7 个" in text
    assert "剩下的任务要等采集服务运行时才会继续。" in text


def test_stalled_run_tells_where_to_look() -> None:
    summary = {"jobs_total": 3, "jobs_pending": 0, "jobs_running": 1, "jobs_done": 2, "jobs_failed": 0, "saved": 9, "errors": 0}
    text = format_crawl_message(build_crawl_report(_result(run_status="running", run_summary=summary, wait_result="stalled"), _PLAN))

    assert text.startswith("⏳【NSFW 采集还没跑完】")
    assert "后台超过 30 分钟没有进展" in text


def test_without_run_summary_only_claims_what_run_once_itself_did() -> None:
    result = _result()
    for key in ("run_status", "run_summary", "run_duration_s"):
        result.pop(key)

    text = format_crawl_message(build_crawl_report(result, _PLAN))

    assert text.startswith("🔞【NSFW 采集结束】")
    assert "📋 任务 1/8 完成" in text
    assert "⏱ 用时：6 分 10 秒" in text
    assert "没读到这一轮的汇总" in text


def test_web_notification_keeps_plan_name_in_tail() -> None:
    report = build_crawl_report(_result(), _PLAN, plan_name_in_tail=True)

    assert report["tail_hint"] == "plan=夜间计划 / run_id=run-1"


def test_short_runs_show_seconds() -> None:
    report = build_crawl_report(_result(run_duration_s=3.256), _PLAN)

    assert report["duration"] == "3.3 秒"

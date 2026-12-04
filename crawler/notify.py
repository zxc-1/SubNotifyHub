from datetime import datetime, timezone
from typing import Any

from domain.models import NotificationContent
from notifier.telegram import TelegramNotifier

_TITLE_DONE = "🔞【NSFW 采集完成】"
_TITLE_DONE_WITH_FAILURES = "🔞【NSFW 采集结束：有任务失败】"
_TITLE_UNFINISHED = "⏳【NSFW 采集还没跑完】"
_TITLE_UNKNOWN = "🔞【NSFW 采集结束】"
# wait_for_run_end 没等到跑完的原因
_UNFINISHED_NOTES = {
    "no_workers": "剩下的任务要等采集服务运行时才会继续。",
    "stalled": "后台超过 30 分钟没有进展，先不等了。稍后到计划详情看结果。",
    "missing": "没找到这一轮的运行记录，到计划详情看结果。",
}
_UNKNOWN_NOTE = "没读到这一轮的汇总，上面只算了立即执行亲手跑完的部分，到计划详情看完整结果。"


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def _join(values: Any, *, empty: str) -> str:
    out = [str(x).strip() for x in (values or []) if str(x).strip()]
    return ", ".join(out) if out else empty


def _fmt_duration(value: Any) -> str:
    try:
        seconds = max(0.0, float(value or 0))
    except (TypeError, ValueError):
        return "-"
    if seconds < 60:
        return f"{seconds:.1f} 秒"
    minutes, sec = divmod(int(round(seconds)), 60)
    if minutes < 60:
        return f"{minutes} 分 {sec} 秒"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} 小时 {minutes} 分"


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _section_rows(plan: dict[str, Any]) -> str:
    sources = [str(x).strip() for x in (plan.get("sources") or []) if str(x).strip()]
    sections = _as_dict(plan.get("sections"))
    rows = [f"- {source}：{_join(sections.get(source), empty='默认')}" for source in sources]
    return "\n".join(rows) if rows else "（计划没有选来源）"


def _title_and_note(result: dict[str, Any], summary: dict[str, Any]) -> tuple[str, str]:
    status = str(result.get("run_status") or "")
    if not status:
        return _TITLE_UNKNOWN, _UNKNOWN_NOTE
    if status == "running":
        return _TITLE_UNFINISHED, _UNFINISHED_NOTES.get(str(result.get("wait_result") or ""), "剩下的任务还在后台跑。")
    return (_TITLE_DONE_WITH_FAILURES if _int(summary.get("jobs_failed")) else _TITLE_DONE), ""


def build_crawl_report(result: dict[str, Any], plan: dict[str, Any] | None, *, plan_name_in_tail: bool = False) -> dict[str, Any]:
    """立即运行（网页、TG）的结果 → format_crawl_message 的字段。

    数字取这一轮 run 的汇总（run_plan_once / wait_for_run_end 带的 run_summary）：processed 只是立即执行亲手跑完的
    作业数，不是入库条数；剩下的作业可能还在后台 worker 手里。没有汇总时（读失败）才退回立即执行自己的计数。
    """
    plan = plan or {}
    summary = _as_dict(result.get("run_summary"))
    has_summary = bool(summary)
    total = _int(summary.get("jobs_total")) if has_summary else _int(result.get("planned"))
    done = _int(summary.get("jobs_done")) if has_summary else _int(result.get("processed"))
    failed = _int(summary.get("jobs_failed"))
    left = _int(summary.get("jobs_pending")) + _int(summary.get("jobs_running"))
    jobs = f"{done}/{total} 完成" + (f"，{failed} 个失败" if failed else "") + (f"，还剩 {left} 个" if left else "")
    title, note = _title_and_note(result, summary)
    name = str(plan.get("name") or "").strip()
    run_id = str(result.get("run_id") or "").strip()
    tail = [f"plan={name}" if plan_name_in_tail and name else "", f"run_id={run_id}" if run_id else ""]
    return {
        "title": title,
        "note": note,
        "sources": _join(plan.get("sources"), empty="-"),
        "duration": _fmt_duration(result.get("run_duration_s", result.get("duration_s", result.get("duration", 0)))),
        "saved": _int(summary.get("saved")),
        "jobs": jobs,
        "errors": _int(summary.get("errors")),
        "section_rows": _section_rows(plan),
        "tail_hint": " / ".join(x for x in tail if x),
    }


def format_crawl_message(summary):
    note = str(summary.get("note") or "").strip()
    note_block = f"\n{note}\n" if note else ""
    return f"""{summary.get("title") or _TITLE_DONE}

📡 源：{summary.get("sources", "")}
⏱ 用时：{summary.get("duration", "-")}

📥 入库 {summary.get("saved", 0)} 条
📋 任务 {summary.get("jobs", "-")}
❌ 出错条目 {summary.get("errors", 0)}
{note_block}
━━━━━━━━━━━━━━
📂 采集板块

{summary.get("section_rows", "")}

━━━━━━━━━━━━━━
{summary.get("tail_hint", "")}
"""


def format_delivery_success(method, item):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    return f"""☁️ 投递成功

📥 {method}
🗂 {item.get("source", "")}/{item.get("section", "")}
🧩 {item.get("title", "")[:40]}

🕒 {now}
"""


def format_delivery_failed(method, item, error):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    return f"""🧨 投递失败

📥 {method}
🗂 {item.get("source", "")}/{item.get("section", "")}
🧩 {item.get("title", "")[:40]}

💥 {str(error)[:120]}
🕒 {now}
"""


async def send_tg(text: str):
    notifier = TelegramNotifier()
    content = NotificationContent(text=text)
    await notifier.send(content)

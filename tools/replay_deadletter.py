"""Replay dead-letter records.

This is an operator tool for best-effort recovery after outages.

Example:
  python -m tools.replay_deadletter --file /data/deadletter/notify_deadletter_20260101.jsonl \
      --endpoint http://127.0.0.1:8080/emby/webhook --token "$WEBHOOK_SECRET" --limit 50
  python -m tools.replay_deadletter --apply --file /data/deadletter/notify_deadletter_20260101.jsonl \
      --endpoint http://127.0.0.1:8080/emby/webhook --token "$WEBHOOK_SECRET" --limit 50
  # merged episode notifications (kind=aggregate_notification): preview, then resend one group
  # (ts comes from the preview line; --trace-id works too when it is not empty)
  python -m tools.replay_deadletter --aggregated --file /data/deadletter/notify_deadletter_20260101.jsonl
  python -m tools.replay_deadletter --aggregated --apply --since <ts> --limit 1 \
      --file /data/deadletter/notify_deadletter_20260101.jsonl

Notes:
  - Default mode is preview only (lists each matched record); pass --apply to send.
  - Webhook mode (default) POSTs the recorded Emby payload to the webhook endpoint and
    skips aggregate notification records: they hold a rendered notification, not a
    webhook payload. --endpoint and --token only apply to webhook mode.
  - --aggregated sends the saved notification straight to the notifier channel built
    from the current settings, bypassing aggregation and webhook enqueue dedup. Run it
    inside the container so it reads the same config as the service. It refuses to run
    while NOTIFIER_DRY_RUN is on (nothing would be sent). Add --sleep 3 when resending
    many to one chat (Telegram rate-limits bursts).
  - Aggregate records retain the complete final NotificationContent in the same
    retention-managed JSONL directory. They exclude raw source events, arbitrary
    plugin fields and exception text, but notification text/paths/URLs remain
    private operational data; protect NOTIFIER_DEADLETTER_DIR accordingly.
  - Recovery is at-least-once: records stay in the file, a timeout can follow a
    successful external send, and repeating --apply sends the same record again.
    Inspect delivery_id, trace_id, media_sig and channel history before replaying
    uncertain outcomes. Offline replay does not update the running app's
    recent-notification list.
  - The dead-letter payload may be truncated if it contained huge strings; this tool
    replays what is recorded. Aggregate notification records are not truncated.
  - If WEBHOOK_ALLOWED_IPS is configured, webhook replays must come from an allowed IP.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import httpx

from core.exceptions import safe_call
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


@safe_call(catch=(json.JSONDecodeError, TypeError), default=None, log_level="debug")
def _parse_json_line(line: str) -> Dict[str, Any] | None:
    """安全解析 JSON 行。"""
    obj = json.loads(line)
    if isinstance(obj, dict):
        return obj
    return None


def _iter_jsonl(path: Path) -> Iterable[Dict[str, Any]]:
    with path.open("rb") as f:
        for line_number, raw in enumerate(f, start=1):
            try:
                line = raw.decode("utf-8").strip()
            except UnicodeDecodeError:
                sys.stderr.write(f"deadletter skipped line={line_number} reason=invalid_utf8\n")
                continue
            if not line:
                continue
            obj = _parse_json_line(line)
            if obj is not None:
                yield obj
            else:
                sys.stderr.write(f"deadletter skipped line={line_number} reason=invalid_json_object\n")


@safe_call(catch=(ValueError, TypeError), default=0, log_level="debug")
def _parse_ts(rec: Dict[str, Any]) -> int:
    """安全解析时间戳。"""
    return int(rec.get("ts") or 0)


def _match(rec: Dict[str, Any], *, reason: Optional[str], trace_id: Optional[str], since_ts: Optional[int]) -> bool:
    if reason and str(rec.get("reason") or "") != reason:
        return False
    if trace_id and str(rec.get("trace_id") or "") != trace_id:
        return False
    if since_ts is not None:
        ts = _parse_ts(rec)
        if ts < since_ts:
            return False
    return True


def _build_url(endpoint: str, token: Optional[str]) -> str:
    ep = (endpoint or "").strip()
    if not ep:
        raise SystemExit("--endpoint is required")
    if token:
        sep = "&" if "?" in ep else "?"
        return f"{ep}{sep}token={token}"
    return ep


def _is_aggregate(rec: Dict[str, Any]) -> bool:
    from notifier.aggregation_delivery import AGGREGATION_DEADLETTER_KIND

    return rec.get("kind") == AGGREGATION_DEADLETTER_KIND


def _select(path: Path, args: argparse.Namespace) -> tuple[List[Dict[str, Any]], int]:
    """按过滤条件和 --aggregated 取出要处理的记录；webhook 模式顺带数出跳过的合并通知。"""
    limit = max(int(args.limit or 0), 1)
    selected: List[Dict[str, Any]] = []
    skipped_aggregate = 0
    for rec in _iter_jsonl(path):
        if not _match(rec, reason=args.reason, trace_id=args.trace_id, since_ts=args.since):
            continue
        if not isinstance(rec.get("payload"), dict):
            continue
        if _is_aggregate(rec) != args.aggregated:
            if not args.aggregated:
                skipped_aggregate += 1
            continue
        selected.append(rec)
        if len(selected) >= limit:
            break
    return selected, skipped_aggregate


def _title(rec: Dict[str, Any]) -> str:
    payload = rec.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    # 合并通知的成品在 payload.content 里；其余记录的 payload 就是原始内容
    content = payload.get("content") if isinstance(payload.get("content"), dict) else payload
    for value in (content.get("display_title"), content.get("series_name"), rec.get("item_name")):
        if value:
            return str(value)
    lines = str(content.get("text") or "").strip().splitlines()
    return lines[0][:80] if lines else "-"


def _preview(records: List[Dict[str, Any]]) -> None:
    for rec in records:
        ts = _parse_ts(rec)
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else "-"
        # ts 原样打出来：trace_id 可能为空，--since <ts> --limit 1 总能只选中这一条
        fields = f"ts={ts} reason={rec.get('reason') or '-'} attempts={rec.get('attempts') or 0} trace_id={rec.get('trace_id') or '-'}"
        sys.stdout.write(f"{when}  {fields}  {_title(rec)}\n")
    sys.stdout.write(f"preview matched={len(records)} apply=false\n")


def _replay_webhook(records: List[Dict[str, Any]], args: argparse.Namespace) -> tuple[int, int]:
    url = _build_url(args.endpoint, args.token)
    sent = 0
    failed = 0
    with httpx.Client(timeout=args.timeout) as client:
        for rec in records:
            try:
                r = client.post(url, json=rec["payload"])
                if 200 <= r.status_code < 300:
                    sent += 1
                else:
                    failed += 1
                    sys.stderr.write(f"replay failed status={r.status_code} reason={rec.get('reason')} trace_id={rec.get('trace_id')}\n")
            except Exception as e:
                failed += 1
                sys.stderr.write(f"replay exception: {type(e).__name__}: {e}\n")

            if args.sleep > 0:
                time.sleep(args.sleep)
    return sent, failed


async def replay_aggregation_record(record: Dict[str, Any], *, notifier: Any) -> None:
    from notifier.aggregation_delivery import content_from_deadletter

    await notifier.send(content_from_deadletter(record))


def _build_channel(settings: Any) -> Any:
    """按当前配置建通知渠道，注入 TG caller 的方式和服务启动时一样；不套聚合和去重，直接发。"""
    from integrations.telegram_caller_deps import inject_telegram_caller
    from notifier.notifier_factory import build_base_notifier
    from notifier.notifiers.registry import NotifierRegistry

    registry = NotifierRegistry()
    inject_telegram_caller(registry, settings)
    return build_base_notifier(settings, registry=registry)


async def _send_aggregates(channel: Any, records: List[Dict[str, Any]], *, sleep: float, timeout: float) -> tuple[int, int]:
    from core.http import close_http_client

    sent = 0
    failed = 0
    try:
        for rec in records:
            try:
                await asyncio.wait_for(replay_aggregation_record(rec, notifier=channel), timeout=timeout)
                sent += 1
            except Exception as exc:
                # 一条失败不影响后面的；trace_id 打出来，修好后可以用 --trace-id 单独补这一条。
                # 不打异常正文：TG 请求的 URL 里带 Bot Token
                failed += 1
                sys.stderr.write(f"replay failed reason={rec.get('reason')} trace_id={rec.get('trace_id')}: {type(exc).__name__}\n")
            if sleep > 0:
                await asyncio.sleep(sleep)
    finally:
        # 共享的 HTTP 客户端绑在这个事件循环上，循环结束前关掉
        await close_http_client()
    return sent, failed


def _replay_aggregates(records: List[Dict[str, Any]], args: argparse.Namespace) -> tuple[int, int] | None:
    from notifier.notifiers.base import DummyNotifier
    from settings.runtime import get_settings

    channel = _build_channel(get_settings())
    if isinstance(channel, DummyNotifier):
        # 演练模式什么都不发，照常跑会报成功，像是补发过了
        sys.stderr.write("refused: NOTIFIER_DRY_RUN is on, nothing would be sent. Turn it off and retry.\n")
        return None
    return asyncio.run(_send_aggregates(channel, records, sleep=args.sleep, timeout=args.timeout))


def _parse_args(argv: Optional[list[str]]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Replay notify_deadletter_*.jsonl records")
    p.add_argument("--file", required=True, help="path to notify_deadletter_*.jsonl")
    p.add_argument(
        "--aggregated",
        action="store_true",
        help="select aggregate notification records; --apply sends them through the current notifier channel",
    )
    p.add_argument("--endpoint", default="http://127.0.0.1:8080/emby/webhook", help="webhook endpoint (webhook mode)")
    p.add_argument("--token", default=None, help="WEBHOOK_SECRET token (query param, webhook mode)")
    p.add_argument("--reason", default=None, help="filter by reason")
    p.add_argument("--trace-id", default=None, help="filter by trace_id")
    p.add_argument("--since", type=int, default=None, help="filter by ts >= since (unix seconds)")
    p.add_argument("--limit", type=int, default=100, help="max matching records to inspect or replay")
    p.add_argument("--sleep", type=float, default=0.0, help="sleep seconds between requests")
    p.add_argument("--timeout", type=float, default=10.0, help="per request timeout seconds")
    p.add_argument("--apply", action="store_true", help="send matched records (default: preview only)")
    return p.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = _parse_args(argv)
    path = Path(args.file)
    if not path.exists():
        raise SystemExit(f"file not found: {path}")
    if args.apply and not args.aggregated:
        _build_url(args.endpoint, args.token)

    records, skipped_aggregate = _select(path, args)
    if skipped_aggregate:
        sys.stderr.write(f"skipped {skipped_aggregate} aggregate notification record(s): not webhook payloads, replay them with --aggregated\n")
    if not args.apply:
        _preview(records)
        return 0

    if args.aggregated:
        result = _replay_aggregates(records, args)
        if result is None:
            return 2
        sent, failed = result
    else:
        sent, failed = _replay_webhook(records, args)
    sys.stdout.write(f"replay done sent={sent} failed={failed}\n")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())

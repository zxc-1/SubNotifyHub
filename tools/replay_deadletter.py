"""Replay dead-letter records back into the webhook endpoint.

This is an operator tool for best-effort recovery after outages.

Example:
  python -m tools.replay_deadletter --file /data/deadletter/notify_deadletter_20260101.jsonl \
      --endpoint http://127.0.0.1:8080/emby/webhook --token "$WEBHOOK_SECRET" --limit 50
  python -m tools.replay_deadletter --apply --file /data/deadletter/notify_deadletter_20260101.jsonl \
      --endpoint http://127.0.0.1:8080/emby/webhook --token "$WEBHOOK_SECRET" --limit 50

Notes:
  - Default mode is preview only; pass --apply to send webhook POST requests.
  - Aggregate delivery records are excluded from webhook mode. Inspect with
    --aggregated; add --apply to send the saved notification through locally
    configured channels (NOTIFIER_DRY_RUN still applies), bypassing aggregation
    and webhook enqueue dedup. --endpoint and --token only apply to webhook mode.
  - Aggregate records retain the complete final NotificationContent in the same
    retention-managed JSONL directory. They exclude raw source events, arbitrary
    plugin fields and exception text, but notification text/paths/URLs remain
    private operational data; protect NOTIFIER_DEADLETTER_DIR accordingly.
  - Recovery is at-least-once: a timeout can follow a successful external send,
    and repeating --apply can send the same record again. Inspect delivery_id,
    trace_id, media_sig and channel history before replaying uncertain outcomes.
    Offline replay does not update the running app's recent-notification list.
  - The dead-letter payload may be truncated if it contained huge strings; this tool
    replays what is recorded. Aggregate notification records are not truncated.
  - If WEBHOOK_ALLOWED_IPS is configured, replays must come from an allowed IP.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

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


def _selected_records(path: Path, args) -> Iterable[Dict[str, Any]]:
    from notifier.aggregation_delivery import AGGREGATION_DEADLETTER_KIND

    matched = 0
    for record in _iter_jsonl(path):
        if not _match(record, reason=args.reason, trace_id=args.trace_id, since_ts=args.since):
            continue
        if (record.get("kind") == AGGREGATION_DEADLETTER_KIND) != args.aggregated:
            continue
        if not isinstance(record.get("payload"), dict):
            continue
        yield record
        matched += 1
        if matched >= int(args.limit or 0):
            return


async def replay_aggregation_record(record: Dict[str, Any], *, notifier: Any) -> None:
    from notifier.aggregation_delivery import content_from_deadletter

    await notifier.send(content_from_deadletter(record))


async def _replay_aggregated(path: Path, args) -> int:
    from core.http import close_http_client
    from integrations.telegram_client import TelegramBotCaller
    from notifier.notifier_factory import build_base_notifier
    from notifier.notifiers.registry import NotifierRegistry
    from settings.runtime import get_settings

    settings = get_settings()
    registry = NotifierRegistry()
    token = str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip()
    if token:
        registry.set_deps(tg=TelegramBotCaller(token=token, timeout=args.timeout))
    notifier = build_base_notifier(settings, registry=registry)
    sent = failed = 0
    try:
        for record in _selected_records(path, args):
            try:
                await asyncio.wait_for(replay_aggregation_record(record, notifier=notifier), timeout=args.timeout)
                sent += 1
            except Exception as exc:
                failed += 1
                sys.stderr.write(f"aggregate replay failed: {type(exc).__name__} trace_id={record.get('trace_id')}\n")
            if args.sleep > 0:
                await asyncio.sleep(args.sleep)
    finally:
        await close_http_client()
    sys.stdout.write(f"aggregate replay done sent={sent} failed={failed}\n")
    return 0 if failed == 0 else 2


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Replay notify_deadletter_*.jsonl records to webhook")
    p.add_argument("--file", required=True, help="path to notify_deadletter_*.jsonl")
    p.add_argument("--endpoint", default="http://127.0.0.1:8080/emby/webhook", help="webhook endpoint")
    p.add_argument("--token", default=None, help="WEBHOOK_SECRET token (query param)")
    p.add_argument("--reason", default=None, help="filter by reason")
    p.add_argument("--trace-id", default=None, help="filter by trace_id")
    p.add_argument("--since", type=int, default=None, help="filter by ts >= since (unix seconds)")
    p.add_argument("--limit", type=int, default=100, help="max matching records to inspect or replay")
    p.add_argument("--sleep", type=float, default=0.0, help="sleep seconds between requests")
    p.add_argument("--timeout", type=float, default=10.0, help="per request timeout seconds")
    p.add_argument("--apply", action="store_true", help="send matched payloads to the webhook endpoint")
    p.add_argument("--aggregated", action="store_true", help="select aggregate notification records; --apply sends through locally configured channels")
    args = p.parse_args(argv)

    path = Path(args.file)
    if not path.exists():
        raise SystemExit(f"file not found: {path}")

    url = _build_url(args.endpoint, args.token) if args.apply else ""
    sent = 0
    failed = 0
    matched = 0

    if not args.apply:
        for _record in _selected_records(path, args):
            matched += 1
        sys.stdout.write(f"preview matched={matched} apply=false\n")
        return 0

    if args.aggregated:
        return asyncio.run(_replay_aggregated(path, args))

    with httpx.Client(timeout=args.timeout) as client:
        for rec in _selected_records(path, args):
            payload = rec.get("payload")
            try:
                r = client.post(url, json=payload)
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

    sys.stdout.write(f"replay done sent={sent} failed={failed}\n")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())

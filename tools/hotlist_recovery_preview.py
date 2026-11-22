"""根据显式导出的本地证据生成只读清单；不读取生产状态，不联网。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from douban_hotlist.evaluation import evaluate_rules
from douban_hotlist.instance_state import decode_permits, shared_success
from douban_hotlist.models import HotlistItem
from douban_hotlist.rules import auto_state_pref, read_auto_rules, read_top_n


def _snapshots_by_key(snapshots):
    if isinstance(snapshots, dict):
        return snapshots
    return {str(row.get("list_key") or ""): row for row in snapshots if isinstance(row, dict)}


def _item_evidence(sub, snapshot):
    if isinstance(snapshot, dict):
        if "items" not in snapshot and "last_items" not in snapshot:
            raise ValueError("快照缺少 items 或 last_items")
        raw_items = snapshot.get("items", snapshot.get("last_items"))
    else:
        raw_items = snapshot
    if not isinstance(raw_items, list):
        raise ValueError("快照条目必须为数组")
    items = {str(item["subject_id"]): dict(item) for item in raw_items or [] if isinstance(item, dict) and item.get("subject_id")}
    filters = sub.get("filters") or {}
    pending = (filters.get("_hotlist_state") or {}).get("pending") or {}
    for sid, row in pending.items():
        if not isinstance(row, dict) or not isinstance(row.get("item"), dict):
            continue
        stored = dict(row["item"])
        # The saved admission rank is the rule evidence even after rank movement.
        combined = {**stored, **{key: value for key, value in items.get(str(sid), {}).items() if value is not None}}
        combined["rank"] = row.get("admitted_rank", stored.get("rank"))
        items[str(sid)] = combined
    return items


def _identity_mismatches(item, state):
    resolved = state.get("resolved_identity") or {}
    if not isinstance(resolved, dict) or not item:
        return []
    reasons = []
    original_year, matched_year = item.get("year"), resolved.get("year")
    movie_years = item.get("media_type") == "movie" and resolved.get("media_type") == "movie"
    known_years = type(original_year) is int and type(matched_year) is int
    if movie_years and known_years and abs(original_year - matched_year) > 1:
        reasons.append("identity:year_mismatch")
    original_media, matched_media = item.get("media_type"), resolved.get("media_type")
    if original_media in ("movie", "tv") and matched_media in ("movie", "tv") and original_media != matched_media:
        reasons.append("identity:media_type_mismatch")
    return reasons


def _classify(sub, item, states):
    filters = sub.get("filters")
    if not isinstance(filters, dict) or not sub.get("chat_id") or not sub.get("list_key"):
        return "未知", ["missing:subscription_context"]
    if "auto_rules" in filters and not isinstance(filters["auto_rules"], dict):
        return "未知", ["missing:rules_context"]
    pref = auto_state_pref(sub["list_key"], read_auto_rules(filters))
    exact = [row for row in states if str(row.get("prefer_media_type") or "").strip().lower() == pref]
    for index, row in enumerate(exact):
        evidence = decode_permits(row.get("last_reason"))
        if evidence and "instances" in evidence:
            instance = row.get("instance_key")
            if not instance:
                return "未知", ["missing:mediahelp_instance"]
            exact[index] = {**row, "last_ok": shared_success(row, instance)}
    mismatches = sorted({reason for row in exact for reason in _identity_mismatches(item, row)})
    if mismatches:
        return "疑似错配", mismatches
    if any(row.get("last_ok") is True or (type(row.get("last_ok")) is int and row["last_ok"] == 1) for row in exact):
        return "已成功", ["shared_success"]
    if item is None:
        return "未知", ["missing:item_context"]
    fields = {key: item.get(key) for key in HotlistItem.__dataclass_fields__}
    fields.update(subject_id=str(item.get("subject_id") or ""), title=str(item.get("title") or ""), url=str(item.get("url") or ""))
    decision = evaluate_rules(HotlistItem(**fields), rules=read_auto_rules(filters), fallback_top_n=read_top_n(filters))
    if decision.status == "match" and decision.missing_fields:
        return "未知", list(decision.reasons)
    category = {"match": "可重评", "reject": "明确拒绝", "defer": "未知"}[decision.status]
    return category, list(decision.reasons)


def build_recovery_preview(subscriptions, snapshots, states) -> list[dict[str, Any]]:
    """订阅数组、按list_key的快照对象、共享状态数组 → 只含审查所需字段。"""
    snapshots_by_key = _snapshots_by_key(snapshots)
    rows = []
    for sub in subscriptions:
        key = str(sub.get("list_key") or "")
        items = _item_evidence(sub, snapshots_by_key.get(key, []))
        list_states = [state for state in states if state.get("list_key") == key and state.get("subject_id")]
        identities = set(items) | {str(state["subject_id"]) for state in list_states}
        for sid in sorted(identities):
            relevant = [state for state in list_states if str(state["subject_id"]) == sid]
            category, reasons = _classify(sub, items.get(sid), relevant)
            rows.append({"subject_id": sid, "list_key": key, "chat_id": sub.get("chat_id"), "category": category, "reasons": reasons})
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="从本地JSON导出生成热榜恢复预览；不读取业务数据库。")
    parser.add_argument("--input", type=Path, required=True, help="含 subscriptions/snapshots/states 的本地JSON")
    parser.add_argument("--output", type=Path, required=True, help="预览JSON输出路径，不能覆盖输入")
    args = parser.parse_args(argv)
    try:
        if args.input.resolve() == args.output.resolve() or (args.output.exists() and args.input.samefile(args.output)):
            parser.error("--output 不能覆盖 --input（包括符号链接和硬链接）")
        data = json.loads(args.input.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("subscriptions"), list):
            parser.error("输入必须包含 subscriptions 数组")
        if not isinstance(data.get("snapshots"), (dict, list)) or not isinstance(data.get("states"), list):
            parser.error("输入必须包含 snapshots 对象/数组和 states 数组")
        rows = build_recovery_preview(data["subscriptions"], data["snapshots"], data["states"])
        args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        parser.error(f"无法生成预览：{type(exc).__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger
from crawler import config as crawler_config
from crawler.db.sqlite import SQLitePool
from crawler.scheduler.cron import next_run_after
from crawler.subscriptions.store import (
    enqueue_delivery_for_article,
    find_items_for_rule,
    list_enabled_rule_subscriptions,
    update_last_seen,
)
from services.dedup.core.quality_scorer import QualityScorer
from services.dedup.models import MediaFile
from services.dedup.models.scoring import AdultScoringWeights, ScoringConfig

biz = get_biz_logger(__name__)


@dataclass(slots=True)
class SubscriptionScanContext:
    scan_id: str
    trigger: str
    subscription_id: str | None = None
    trace_id: str | None = None
    cron_expr: str | None = None
    summary: dict[str, Any] = field(default_factory=dict)
    subscriptions: list[dict[str, Any]] = field(default_factory=list)


_ID_STD = re.compile(r"\b([a-z]{2,6})[-_ ]?(\d{2,5})\b", re.I)
_ID_FC2 = re.compile(r"\bfc2[-_ ]?ppv[-_ ]?(\d{5,8})\b", re.I)


def _extract_group_key(title: str) -> str:
    t = (title or "").strip()
    if not t:
        return "t:empty"
    m = _ID_FC2.search(t)
    if m:
        return f"fc2ppv{m.group(1)}"
    m = _ID_STD.search(t)
    if m:
        return f"{m.group(1).lower()}{m.group(2)}"
    norm = re.sub(r"\[[^\]]*\]|\([^\)]*\)|\{[^\}]*\}", " ", t.lower())
    norm = re.sub(
        r"(2160p|4k|1080p|720p|480p|x265|x264|hevc|h\.265|h\.264|中字|中文字幕|双语|bilingual|无码|有码|uncensored|censored)",
        " ",
        norm,
    )
    norm = re.sub(r"[^a-z0-9]+", " ", norm)
    norm = re.sub(r"\s+", " ", norm).strip()
    return "t:" + (norm[:64] if norm else "unknown")


def _build_scorer_from_overrides() -> QualityScorer:
    ov = crawler_config._read_overrides()
    muls = ov.get("ranking_policy_overrides") or {}

    def _as_float(x, d):
        try:
            return float(x)
        except Exception:
            biz.warn_once(
                "⚠️ 已忽略异常并继续执行：_as_float 内部发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
                key="ignored:_as_float",
                site="_as_float",
                exc_info=True,
            )
            return float(d)

    mul_sub = _as_float(muls.get("mul_subtitle", 1.2), 1.2)
    mul_unc = _as_float(muls.get("mul_uncensored", 1.2), 1.2)
    mul_res = _as_float(muls.get("mul_resolution", 1.0), 1.0)

    base = AdultScoringWeights()
    w = AdultScoringWeights(
        subtitle=int(round(base.subtitle * mul_sub)),
        mosaic=int(round(base.mosaic * mul_unc)),
        resolution=int(round(base.resolution * mul_res)),
        source=base.source,
        studio=base.studio,
        special_tags=base.special_tags,
    )
    cfg = ScoringConfig(adult_weights=w)
    return QualityScorer(cfg)


def _score_item(scorer: QualityScorer, item: dict[str, Any]) -> float:
    title = str(item.get("title") or "")
    mf = MediaFile(
        file_id=str(item.get("id") or ""),
        path=title or "unknown",
        name=title or "unknown",
        size=0,
        is_adult=True,
        data_source="115",
    )
    score, _details = scorer.score(mf)
    return float(score or 0.0)


def _build_scan_summary(*, scan_id: str, trigger: str, subscription_id: str | None, cron_expr: str | None) -> dict[str, Any]:
    return {
        "scan_id": scan_id,
        "trigger": trigger,
        "subscription_id": subscription_id,
        "cron_expr": cron_expr,
        "subs_total": 0,
        "subs_processed": 0,
        "items_found": 0,
        "groups_matched": 0,
        "tasks_created": 0,
        "tasks_duplicated": 0,
        "errors": 0,
    }


def _result_payload(*, ok: bool, ctx: SubscriptionScanContext, status: str) -> dict[str, Any]:
    return {"ok": ok, "scan_id": ctx.scan_id, "status": status, "summary": ctx.summary}


async def load_scan_targets(pool: SQLitePool, *, ctx: SubscriptionScanContext) -> dict[str, Any] | None:
    from crawler.subscriptions.store import get_subscription

    if ctx.subscription_id:
        sub = await get_subscription(pool, sub_id=str(ctx.subscription_id))
        if not sub:
            ctx.summary["error_code"] = "subscription_not_found"
            biz.fail(
                "❌ 订阅扫描失败：订阅不存在，无法运行本条规则。建议：刷新订阅列表确认订阅ID是否仍存在。",
                订阅ID=str(ctx.subscription_id),
                scan_id=ctx.scan_id,
            )
            return _result_payload(ok=False, ctx=ctx, status="failed")
        ctx.subscriptions = [sub]
    else:
        ctx.subscriptions = await list_enabled_rule_subscriptions(pool)

    ctx.summary["subs_total"] = len(ctx.subscriptions)
    if ctx.subscriptions:
        return None
    biz.info(
        "ℹ️ 订阅扫描完成：当前没有启用的订阅规则，无需生成投递任务。",
        scan_id=ctx.scan_id,
        trigger=ctx.trigger,
    )
    return _result_payload(ok=True, ctx=ctx, status="success")


def _load_global_notify_switch() -> bool:
    cfg = crawler_config.load_crawler_config()
    return parse_bool_flag(getattr(cfg, "deliver_notify_enabled", True), default=True)


def _load_rule_dict(subscription: dict[str, Any]) -> dict[str, Any]:
    raw_rule = subscription.get("rule")
    if isinstance(raw_rule, str):
        try:
            raw_rule = json.loads(raw_rule)
        except Exception:
            raw_rule = {}
    return raw_rule if isinstance(raw_rule, dict) else {}


def _ensure_rule_subscription(subscription: dict[str, Any], *, scan_id: str) -> bool:
    if str(subscription.get("sub_type") or "rule").strip().lower() == "rule":
        return True
    biz.warn(
        "⚠️ 跳过非规则订阅：当前扫描器仅支持 sub_type=rule。建议：将该订阅改为 rule 规则订阅，或在 UI 中禁用/删除该订阅。",
        订阅ID=str(subscription.get("id") or ""),
        sub_type=str(subscription.get("sub_type") or ""),
        scan_id=scan_id,
    )
    return False


def _decode_json_like(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except Exception:
        return None


def _resolve_targets(subscription: dict[str, Any]) -> list[str]:
    raw_targets = _decode_json_like(subscription.get("deliver_targets"))
    targets = [str(subscription.get("deliver_to") or "115").strip().lower()]
    if isinstance(raw_targets, list) and raw_targets:
        targets = [str(x).strip().lower() for x in raw_targets if str(x).strip()]
    return [target for target in ("115", "cd2") if target in set(targets)] or ["115"]


def _resolve_save_paths(subscription: dict[str, Any]) -> dict[str, Any]:
    raw_paths = _decode_json_like(subscription.get("save_paths"))
    if not isinstance(raw_paths, dict):
        return {}
    return {str(key).strip().lower(): value for key, value in raw_paths.items() if str(key).strip()}


def apply_rule_filters(subscription: dict[str, Any], *, scan_id: str) -> dict[str, Any] | None:
    from crawler.config import normalize_subscription_rule

    if not _ensure_rule_subscription(subscription, scan_id=scan_id):
        return None
    rule = normalize_subscription_rule(_load_rule_dict(subscription))
    sources = list(rule["sources"])
    if not sources:
        return None
    last_seen = subscription.get("last_seen_updated_at") or (datetime.now() - timedelta(days=2))
    return {
        "sub_id": str(subscription.get("id") or ""),
        "sources": sources,
        "sections_by_source": dict(rule["sections_by_source"]),
        "keywords": list(rule["keywords"]),
        "last_seen": last_seen,
        "targets": _resolve_targets(subscription),
        "save_path": str(subscription.get("save_path") or "").strip(),
        "save_paths": _resolve_save_paths(subscription),
        "notify_enabled": parse_bool_flag(subscription.get("notify_enabled", True), default=True),
    }


async def _find_rule_items(pool: SQLitePool, prepared_rule: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for source in prepared_rule["sources"]:
        sections = prepared_rule["sections_by_source"].get(source)
        if isinstance(sections, str):
            sections = [sections]
        sections = [str(x).strip() for x in (sections or []) if str(x).strip()] or [None]
        for section in sections:
            found = await find_items_for_rule(
                pool,
                source=str(source),
                section=str(section).strip() if section else None,
                keywords=list(prepared_rule["keywords"]),
                updated_after=prepared_rule["last_seen"],
                limit=300,
            )
            if found:
                items.extend(found)
    return items


def score_candidates(items: list[dict[str, Any]], scorer: QualityScorer) -> dict[str, list[tuple[dict[str, Any], float]]]:
    groups: dict[str, list[tuple[dict[str, Any], float]]] = {}
    for item in items:
        group_key = _extract_group_key(str(item.get("title") or ""))
        try:
            score = _score_item(scorer, item)
        except Exception:
            score = 0.0
        groups.setdefault(group_key, []).append((item, score))
    for group_items in groups.values():
        group_items.sort(key=lambda x: x[1], reverse=True)
    return groups


async def emit_delivery_tasks(
    pool: SQLitePool,
    *,
    scan_id: str,
    prepared_rule: dict[str, Any],
    grouped_items: dict[str, list[tuple[dict[str, Any], float]]],
    deliver_notify_enabled_global: bool,
) -> tuple[int, int, Any]:
    created = 0
    duplicated = 0
    max_seen = prepared_rule["last_seen"]
    for group_key, grouped in grouped_items.items():
        top = grouped[:3]
        if not top:
            continue
        best_item, _best_score = top[0]
        meta = {
            "group_key": group_key,
            "candidates": [
                {
                    "article_id": str(item.get("id")),
                    "item_id": str(item.get("id")),
                    "magnet": str(item.get("magnet") or ""),
                    "score": float(score),
                    "title": str(item.get("title") or ""),
                }
                for item, score in top
            ],
            "candidate_index": 0,
            "candidate_attempt": 0,
            "candidate_max_attempt": 2,
        }
        for target in prepared_rule["targets"]:
            save_path = str(prepared_rule["save_paths"].get(target) or prepared_rule["save_path"] or "").strip()
            inserted = await enqueue_delivery_for_article(
                pool,
                article_id=str(best_item.get("id")),
                subscription_id=prepared_rule["sub_id"],
                scan_id=scan_id,
                deliver_to=target,
                magnet=str(best_item.get("magnet") or ""),
                save_path=save_path,
                meta=meta,
                notify_enabled=(deliver_notify_enabled_global and prepared_rule["notify_enabled"]),
            )
            if inserted:
                created += 1
            else:
                duplicated += 1
        for item, _score in grouped:
            updated_at = item.get("updated_at")
            if updated_at and updated_at > max_seen:
                max_seen = updated_at
    return created, duplicated, max_seen


async def persist_scan_state(pool: SQLitePool, *, prepared_rule: dict[str, Any], max_seen: Any) -> None:
    if max_seen and max_seen != prepared_rule["last_seen"]:
        await update_last_seen(pool, prepared_rule["sub_id"], last_seen=max_seen)


async def run_subscription_scan(
    pool: SQLitePool,
    *,
    trigger: str,
    subscription_id: str | None = None,
    trace_id: str | None = None,
    cron_expr: str | None = None,
) -> dict[str, Any]:
    """Run a subscription scan once and persist scan history.

    This function is used by:
    - the background cron loop (subscription_loop)
    - the admin API (scan_now / run_now)

    It MUST be:
    - idempotent at the delivery-task level (handled by DB unique index)
    - transparent: any error must be visible in business logs
    """
    from crawler.subscriptions.scans import create_scan, finish_scan

    ctx = SubscriptionScanContext(
        scan_id=await create_scan(
            pool,
            trigger=(trigger or "cron").strip() or "cron",
            subscription_id=subscription_id,
            trace_id=trace_id,
        ),
        trigger=(trigger or "cron").strip() or "cron",
        subscription_id=subscription_id,
        trace_id=trace_id,
        cron_expr=cron_expr,
    )
    ctx.summary = _build_scan_summary(
        scan_id=ctx.scan_id,
        trigger=ctx.trigger,
        subscription_id=subscription_id,
        cron_expr=cron_expr,
    )
    status = "success"
    try:
        early_result = await load_scan_targets(pool, ctx=ctx)
        if early_result is not None:
            await finish_scan(pool, scan_id=ctx.scan_id, status=early_result["status"], summary=ctx.summary)
            return early_result
        with biz.entry(
            domain="NSFW",
            action=("订阅扫描/单条" if subscription_id else "订阅扫描"),
            group_title="crawler_subscription_scan",
            scan_id=ctx.scan_id,
            trigger=ctx.trigger,
            订阅ID=str(subscription_id or ""),
            cron表达式=str(cron_expr or ""),
            规则数=len(ctx.subscriptions),
        ):
            biz.step("开始按订阅规则匹配已入库条目，并生成投递任务。")
            deliver_notify_enabled_global = _load_global_notify_switch()
            scorer = _build_scorer_from_overrides()
            total_items = 0
            total_groups = 0
            total_new = 0
            total_dup = 0
            for subscription in ctx.subscriptions:
                try:
                    prepared_rule = apply_rule_filters(subscription, scan_id=ctx.scan_id)
                    if not prepared_rule:
                        continue
                    items = await _find_rule_items(pool, prepared_rule)
                    ctx.summary["subs_processed"] += 1
                    if not items:
                        continue
                    grouped_items = score_candidates(items, scorer)
                    created, duplicated, max_seen = await emit_delivery_tasks(
                        pool,
                        scan_id=ctx.scan_id,
                        prepared_rule=prepared_rule,
                        grouped_items=grouped_items,
                        deliver_notify_enabled_global=deliver_notify_enabled_global,
                    )
                    await persist_scan_state(pool, prepared_rule=prepared_rule, max_seen=max_seen)
                    total_items += len(items)
                    total_groups += len(grouped_items)
                    total_new += created
                    total_dup += duplicated
                except Exception as e:
                    ctx.summary["errors"] += 1
                    status = "partial"
                    biz.warn(
                        "⚠️ 处理单条订阅规则失败：该规则已跳过，其余规则继续处理。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        订阅ID=str(subscription.get("id") or ""),
                        scan_id=ctx.scan_id,
                        建议="检查该订阅的 source/keywords/section 是否合法；必要时在 UI 中禁用后重新创建。",
                        exc=e,
                    )
            ctx.summary["items_found"] = int(total_items)
            ctx.summary["groups_matched"] = int(total_groups)
            ctx.summary["tasks_created"] = int(total_new)
            ctx.summary["tasks_duplicated"] = int(total_dup)
            biz.ok(
                "✅ 订阅扫描完成：已根据订阅规则生成投递任务。",
                scan_id=ctx.scan_id,
                规则数=len(ctx.subscriptions),
                命中条目数=total_items,
                分组数=total_groups,
                新增投递任务数=total_new,
                重复投递任务数=total_dup,
                trigger=ctx.trigger,
            )
    except Exception as e:
        status = "failed"
        ctx.summary["error"] = str(e)
        biz.fail(
            "❌ 订阅扫描失败：本轮扫描发生未捕获错误，已记录为失败。建议：请检查 DB/配置/网络并查看堆栈。",
            scan_id=ctx.scan_id,
            trigger=ctx.trigger,
            exc=e,
        )
    try:
        await finish_scan(pool, scan_id=ctx.scan_id, status=status, summary=ctx.summary)
    except Exception as e:
        biz.warn(
            "⚠️ 写入订阅扫描历史失败：不影响本轮投递任务创建，但会影响扫描历史展示。建议：检查 crawler_subscription_scans 表结构与权限。",
            scan_id=ctx.scan_id,
            exc=e,
        )
    return _result_payload(ok=status != "failed", ctx=ctx, status=status)


async def subscription_loop(
    pool: SQLitePool,
    *,
    cron_expr: str,
    stop_event: asyncio.Event,
) -> None:
    """Periodic subscription scan loop (cron).

    PR3:
    - Uses run_subscription_scan() so that cron scans and admin-triggered scans
      share the same logic.
    - Always writes scan history (crawler_subscription_scans) for later debugging.
    """

    # Run once quickly at start so user doesn't need to wait for the next cron slot.
    try:
        await run_subscription_scan(pool, trigger="startup", cron_expr=cron_expr)
    except Exception as e:
        biz.warn(
            "⚠️ 订阅扫描启动时执行失败：已忽略，将进入 cron 轮询。建议：检查 DB/权限/配置，并查看堆栈。",
            cron表达式=str(cron_expr or ""),
            exc=e,
        )

    while not stop_event.is_set():
        now = datetime.now()
        try:
            nxt = next_run_after(cron_expr, after=now)
        except Exception as e:
            biz.warn(
                "⚠️ 解析订阅扫描 cron 表达式失败：将按 2 分钟后重试。建议：检查 CRAWLER_SUBS_CRON 是否为标准 5 段 cron。",
                cron表达式=str(cron_expr or ""),
                exc=e,
            )
            nxt = now + timedelta(minutes=2)

        delay = max(1.0, (nxt - now).total_seconds())
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except asyncio.TimeoutError:
            try:
                await run_subscription_scan(pool, trigger="cron", cron_expr=cron_expr)
            except Exception as e:
                biz.warn(
                    "⚠️ 订阅扫描执行失败：已忽略，本轮跳过，将继续下一轮。建议：检查 DB/网络/订阅规则，并查看堆栈。",
                    cron表达式=str(cron_expr or ""),
                    exc=e,
                )
            continue

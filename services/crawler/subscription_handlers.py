from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.env_utils import env_str
from core.logging import get_biz_logger, get_trace_id
from services.crawler.handler_context import CrawlerHandlerContext

biz = get_biz_logger(__name__)


@dataclass(slots=True)
class CrawlerSubscriptionService:
    context: CrawlerHandlerContext

    async def subscribe(self, *, user: str, body: dict[str, Any]) -> dict[str, Any]:
        from crawler.config import normalize_subscription_rule
        from crawler.subscriptions.store import create_subscription

        with biz.entry(domain="NSFW", action="用户触发/创建订阅", group_title="crawler_subscribe", user=user):
            pool = await self.context.get_pool(self.context.request)
            biz.step("解析订阅规则参数")

            rule = normalize_subscription_rule(body, default_source="sehuatang")
            sources = list(rule["sources"])

            biz.step("解析投递目标参数")
            raw_targets = body.get("deliver_targets")
            targets: list[str] = []
            if isinstance(raw_targets, list):
                targets = [str(x).strip() for x in raw_targets if str(x).strip()]
            if not targets:
                targets = [str(body.get("deliver_to") or "115").strip()]
            targets = [t for t in ["115", "cd2"] if t in set(targets)] or ["115"]

            raw_paths = body.get("save_paths")
            save_paths: dict[str, str] = {}
            if isinstance(raw_paths, dict):
                for k, v in raw_paths.items():
                    kk = str(k).strip()
                    vv = str(v or "").strip()
                    if kk and vv:
                        save_paths[kk] = vv

            deliver_to = str(body.get("deliver_to") or targets[0] or "115").strip() or "115"
            save_path = str(body.get("save_path") or save_paths.get(deliver_to) or "").strip()
            if not save_path:
                biz.fail(
                    "❌ 创建订阅失败：未填写保存路径(save_path)。建议：在订阅表单中填写保存路径（例如 /AV/xxx）；如不确定请先在“投递配置”中确认默认路径。",
                    deliver_to=deliver_to,
                    sources=sources,
                    建议="在订阅表单填写 save_path，或先在页面配置里设置 115/CD2 默认路径。",
                )
                return self.context.resp_err(
                    "MISSING_SAVE_PATH",
                    "save_path_required",
                    meta={"hint": "请填写保存路径：订阅里填 save_path / save_paths，或在页面配置里设置 115/CD2 默认路径。当前版本不再提供 /AV 默认值。"},
                )

            biz.step("写入订阅记录（后续由订阅扫描/采集 worker 处理）")
            sub_id = await create_subscription(
                pool,
                user_key=body.get("user_key") or user,
                name=body.get("name") or "",
                sub_type="rule",
                deliver_to=deliver_to,
                save_path=save_path,
                deliver_targets=targets,
                save_paths=save_paths,
                notify_enabled=bool(body.get("notify_enabled", True)),
                rule=rule,
            )
            biz.ok(
                "✅ 订阅已创建：已写入订阅记录（subscription_id）",
                subscription_id=sub_id,
                deliver_targets=targets,
                save_paths=save_paths,
                sources=sources,
            )
            return self.context.resp_ok({"subscription_id": sub_id})

    async def list_subscriptions(self) -> dict[str, Any]:
        from crawler.subscriptions.store import list_subscriptions

        pool = await self.context.get_pool(self.context.request)
        subs = await list_subscriptions(pool)
        for sub in subs or []:
            if not isinstance(sub, dict):
                continue
            rule = sub.get("rule")
            if isinstance(rule, dict) and "mode" in rule:
                sub["rule"] = {k: v for k, v in rule.items() if k != "mode"}
        return self.context.resp_ok(subs)

    async def delete_subscription(self, *, sub_id: str) -> dict[str, Any]:
        from crawler.subscriptions.store import delete_subscription

        pool = await self.context.get_pool(self.context.request)
        await delete_subscription(pool, sub_id=sub_id)
        return self.context.resp_ok()

    async def update_subscription(
        self,
        *,
        sub_id: str,
        name: str | None = None,
        deliver_to: str | None = None,
        save_path: str | None = None,
        deliver_targets: list[str] | None = None,
        save_paths: dict[str, str] | None = None,
        notify_enabled: bool | None = None,
        rule: dict[str, Any] | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        from crawler.subscriptions.store import update_subscription

        pool = await self.context.get_pool(self.context.request)
        await update_subscription(
            pool,
            sub_id=sub_id,
            name=name,
            deliver_to=deliver_to,
            save_path=save_path,
            deliver_targets=deliver_targets,
            save_paths=save_paths,
            notify_enabled=notify_enabled,
            rule=rule,
            enabled=enabled,
        )
        return self.context.resp_ok()

    async def subscription_scan_status(self) -> dict[str, Any]:
        from crawler.subscriptions.scans import list_scans

        cron_expr = env_str("CRAWLER_SUBS_CRON", "*/2 * * * *").strip() or "*/2 * * * *"
        pool = await self.context.get_pool(self.context.request)

        last_scan = None
        try:
            scans = await list_scans(pool, limit=1, offset=0)
            last_scan = scans[0] if scans else None
        except Exception as e:
            biz.warn(
                "⚠️ 获取订阅扫描状态失败：无法读取扫描历史（将返回空历史）。建议：检查 crawler_subscription_scans 表结构与权限。",
                cron表达式=cron_expr,
                exc=e,
            )
            last_scan = None

        return self.context.resp_ok({"cron_expr": cron_expr, "last_scan": last_scan})

    async def subscription_scan_now(self) -> dict[str, Any]:
        from crawler.subscriptions.loop import run_subscription_scan

        pool = await self.context.get_pool(self.context.request)
        trace_id = get_trace_id()
        res = await run_subscription_scan(
            pool,
            trigger="manual",
            trace_id=trace_id,
            cron_expr=env_str("CRAWLER_SUBS_CRON", "*/2 * * * *"),
        )
        return self.context.resp_ok(res)

    async def subscription_run_now(self, *, sub_id: str) -> dict[str, Any]:
        from crawler.subscriptions.loop import run_subscription_scan

        pool = await self.context.get_pool(self.context.request)
        trace_id = get_trace_id()
        res = await run_subscription_scan(
            pool,
            trigger="manual_sub",
            subscription_id=str(sub_id),
            trace_id=trace_id,
            cron_expr=env_str("CRAWLER_SUBS_CRON", "*/2 * * * *"),
        )
        return self.context.resp_ok(res)

    async def list_subscription_scans(
        self,
        *,
        subscription_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        from crawler.subscriptions.scans import list_scans

        pool = await self.context.get_pool(self.context.request)
        scans = await list_scans(pool, subscription_id=subscription_id, limit=limit, offset=offset)
        return self.context.resp_ok(scans)

    async def get_subscription_scan(self, *, scan_id: str) -> dict[str, Any]:
        from crawler.subscriptions.scans import get_scan

        pool = await self.context.get_pool(self.context.request)
        scan = await get_scan(pool, scan_id=scan_id)
        if not scan:
            return self.context.resp_err("NOT_FOUND", "scan_not_found")
        return self.context.resp_ok(scan)

    async def list_subscription_scan_tasks(
        self,
        *,
        scan_id: str,
        limit: int = 200,
        offset: int = 0,
    ) -> dict[str, Any]:
        from crawler.subscriptions.scans import list_scan_tasks

        pool = await self.context.get_pool(self.context.request)
        tasks = await list_scan_tasks(pool, scan_id=scan_id, limit=limit, offset=offset)
        return self.context.resp_ok(tasks)


async def subscribe(
    *,
    subscription_service: CrawlerSubscriptionService,
    user: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    return await subscription_service.subscribe(user=user, body=body)


async def list_subscriptions(*, subscription_service: CrawlerSubscriptionService) -> dict[str, Any]:
    return await subscription_service.list_subscriptions()


async def delete_subscription(*, subscription_service: CrawlerSubscriptionService, sub_id: str) -> dict[str, Any]:
    return await subscription_service.delete_subscription(sub_id=sub_id)


async def update_subscription(
    *,
    subscription_service: CrawlerSubscriptionService,
    sub_id: str,
    name: str | None = None,
    deliver_to: str | None = None,
    save_path: str | None = None,
    deliver_targets: list[str] | None = None,
    save_paths: dict[str, str] | None = None,
    notify_enabled: bool | None = None,
    rule: dict[str, Any] | None = None,
    enabled: bool | None = None,
) -> dict[str, Any]:
    return await subscription_service.update_subscription(
        sub_id=sub_id,
        name=name,
        deliver_to=deliver_to,
        save_path=save_path,
        deliver_targets=deliver_targets,
        save_paths=save_paths,
        notify_enabled=notify_enabled,
        rule=rule,
        enabled=enabled,
    )


async def subscription_scan_status(*, subscription_service: CrawlerSubscriptionService) -> dict[str, Any]:
    return await subscription_service.subscription_scan_status()


async def subscription_scan_now(*, subscription_service: CrawlerSubscriptionService) -> dict[str, Any]:
    return await subscription_service.subscription_scan_now()


async def subscription_run_now(*, subscription_service: CrawlerSubscriptionService, sub_id: str) -> dict[str, Any]:
    return await subscription_service.subscription_run_now(sub_id=sub_id)


async def list_subscription_scans(
    *,
    subscription_service: CrawlerSubscriptionService,
    subscription_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    return await subscription_service.list_subscription_scans(subscription_id=subscription_id, limit=limit, offset=offset)


async def get_subscription_scan(*, subscription_service: CrawlerSubscriptionService, scan_id: str) -> dict[str, Any]:
    return await subscription_service.get_subscription_scan(scan_id=scan_id)


async def list_subscription_scan_tasks(
    *,
    subscription_service: CrawlerSubscriptionService,
    scan_id: str,
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    return await subscription_service.list_subscription_scan_tasks(scan_id=scan_id, limit=limit, offset=offset)

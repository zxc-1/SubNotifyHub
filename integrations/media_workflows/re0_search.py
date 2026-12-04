"""Map HDHive OpenAPI discover, inspect and single authorized unlock calls."""

import asyncio
from dataclasses import replace
from datetime import datetime
from hashlib import sha256

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceHit, ResourceProvenance, SearchQuery, SourceOutcome
from integrations.hdhive.openapi import valid_slug
from services.media_workflows.config import SearchConfig
from services.media_workflows.search.coordinator import SourceHits, source_status
from services.media_workflows.search.normalizer import ResourceNormalizer, build_media_evidence
from services.media_workflows.search.re0_account import Re0AccountService
from services.media_workflows.stores.events import wall_time_ms

_PANS = {
    "115": "pan115",
    "pan115": "pan115",
    "115网盘": "pan115",
    "115云盘": "pan115",
    "quark": "quark",
    "夸克": "quark",
    "aliyun": "aliyun",
    "阿里云盘": "aliyun",
    "baidu": "baidu",
    "百度网盘": "baidu",
    "uc": "uc",
    "189": "cloud189",
}


def _published(row: dict) -> int | None:
    value = row.get("created_at")
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return int(parsed.timestamp() * 1000) if parsed.tzinfo else None
    except ValueError:
        return None


class Re0Source:
    def __init__(self, config: SearchConfig, account: Re0AccountService, normalizer: ResourceNormalizer, *, generation: int | None) -> None:
        self.config, self.account, self.normalizer, self.generation = config, account, normalizer, generation

    async def _credentials(self):
        if self.generation is None:
            raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "Search has no frozen HDHive user authorization")
        return await self.account.credentials(config=self.config.re0, generation=self.generation)

    async def account_key(self) -> str:
        return (await self._credentials()).account_key

    async def unlock_ready(self) -> bool:
        account = await self.account.status()
        return account["state"] == "ready" and account["account_generation"] == self.generation and "unlock" in account["scopes"]

    async def _direct(self, row: dict, query: SearchQuery, provenance: ResourceProvenance) -> ResourceHit | None:
        url = row.get("full_url") or row.get("url")
        if not isinstance(url, str) or not url:
            return None
        code = row.get("access_code")
        return await self.normalizer.normalize(
            url,
            row.get("title") or query.title,
            code if isinstance(code, str) else None,
            query,
            provenance,
            reported_tmdb_id=query.tmdb_id,
            reported_media_type=query.media_type,
        )

    def _locked(self, row: dict, query: SearchQuery, provenance: ResourceProvenance, account_key: str) -> ResourceHit:
        provider = _PANS.get(str(row.get("pan_type") or "").strip().casefold())
        resource_kind = "share" if provider else "unknown"
        evidence = build_media_evidence(row.get("title") or query.title, query, query.tmdb_id, query.media_type)
        if not evidence.quality.get("resolution") and isinstance(resolutions := row.get("video_resolution"), list):
            if len(resolutions) == 1 and isinstance(resolutions[0], str):
                evidence = replace(evidence, quality={**evidence.quality, "resolution": resolutions[0]})
        points = row.get("unlock_points")
        reference = {
            "resource_id": row["slug"],
            "estimated_unlock_cost": points if type(points) is int and points >= 0 else None,
            "source_account_key": account_key,
            "tmdb_id": query.tmdb_id,
            "media_type": query.media_type,
        }
        return ResourceHit(
            "re0_" + sha256(row["slug"].encode()).hexdigest()[:32],
            resource_kind,
            "locked",
            provider,
            reference,
            None,
            evidence,
            query.tmdb_id,
            query.media_type,
            (provenance,),
        )

    async def _add_rows(self, rows, query: SearchQuery, cred, hits: SourceHits) -> tuple[str | None, bool]:
        """Add the listed resources; return the last skip reason and whether the hit budget stopped the list."""
        reason = None
        for row in rows:
            provenance = ResourceProvenance("re0", None, None, row["slug"], 1, _published(row))
            if not isinstance(row.get("title"), str) or type(row.get("is_unlocked")) is not bool:
                reason = "SEARCH_SCHEMA_UNSUPPORTED"
                continue
            # /resources has media_url but no guaranteed direct share URL.
            # Unlocked rows are resolved read-only during candidate access.
            try:
                hit = await self._direct(row, query, provenance) if row["is_unlocked"] else None
            except MediaWorkflowError as exc:
                reason = exc.code
                hit = None
            if hit is None:
                hit = self._locked(row, query, provenance, cred.account_key)
            if not hits.add(hit):
                return "SEARCH_HIT_BUDGET_EXCEEDED", True
        return reason, False

    async def discover(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int) -> SourceOutcome:
        try:
            cred = await self._credentials()
        except MediaWorkflowError as exc:
            status = "unsupported" if exc.code == "SEARCH_PROTOCOL_UNVERIFIED" else "failed" if exc.code == "SESSION_IDENTITY_CHANGED" else "not_configured"
            return source_status("re0", status, exc.code)
        remaining = (deadline_ms - wall_time_ms()) / 1000
        if remaining <= 0:
            return SourceOutcome("re0", "partial", (), 0, 0, True, "SEARCH_BUDGET_EXCEEDED", None, {})
        try:
            async with asyncio.timeout(min(remaining, self.config.request_timeout_seconds)):
                rows, complete = await self.account.api.resources(cred.app, cred.access_token, query.media_type, query.tmdb_id)
        except TimeoutError:
            return SourceOutcome("re0", "failed", (), 1, 0, True, "SEARCH_SOURCE_TIMEOUT", None, {})
        except MediaWorkflowError as exc:
            if exc.code == "SEARCH_AUTH_REQUIRED":
                await self.account.reauthentication_required(cred.generation)
            return SourceOutcome("re0", "failed", (), 1, 0, False, exc.code, (exc.details or {}).get("retry_at_ms"), {})
        hits = SourceHits(query, self.config.max_hits)
        reason, exceeded = await self._add_rows(rows, query, cred, hits)
        if exceeded:
            complete = False
        if await self.account.generation() != self.generation:
            return SourceOutcome("re0", "failed", (), 1, 0, False, "SESSION_IDENTITY_CHANGED", None, {})
        if not complete and reason is None:
            reason = "SEARCH_PAGINATION_UNVERIFIED"
        status = "partial" if reason or not complete else "success"
        return SourceOutcome("re0", status, hits.values(), 1, 1, not complete, reason, None, {})

    async def _bound(self, hit: ResourceHit):
        credentials = await self._credentials()
        if credentials.account_key != hit.source_ref.get("source_account_key"):
            raise MediaWorkflowError("SOURCE_ACCOUNT_IDENTITY_CHANGED", "HDHive source account identity changed")
        slug = hit.source_ref.get("resource_id")
        if not isinstance(slug, str) or not valid_slug(slug):
            raise MediaWorkflowError("RESOURCE_ID_INVALID", "HDHive resource reference is invalid")
        return credentials, slug

    @staticmethod
    def _query(hit: ResourceHit) -> SearchQuery:
        return SearchQuery(
            hit.reported_media_type or "resource",
            hit.reported_tmdb_id,
            hit.evidence.title,
            None,
            hit.evidence.year,
            (),
            (),
            (),
            (),
            (),
            ("share", "magnet"),
            False,
        )

    async def lookup(self, hit: ResourceHit) -> ResourceHit | None:
        cred, slug = await self._bound(hit)
        detail = await self.account.api.detail(cred.app, cred.access_token, slug)
        if detail.get("is_unlocked") is not True:
            return None
        return await self._direct(detail, self._query(hit), hit.provenance[0])

    async def resolve(self, hit: ResourceHit, operation_key: str, max_points: int) -> ResourceHit:
        cred, slug = await self._bound(hit)
        cost = hit.source_ref.get("estimated_unlock_cost")
        if "unlock" not in cred.scopes:
            raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "HDHive user authorization has no unlock scope")
        if type(cost) is not int or not 0 <= cost <= max_points:
            raise MediaWorkflowError("UNLOCK_BUDGET_EXCEEDED", "HDHive resource cost is unknown or exceeds authorization")
        # The authorized quote is revalidated by a read before dispatch if the
        # live price differs. An unknown price cannot become a zero-cost unlock.
        detail = await self.account.api.detail(cred.app, cred.access_token, slug)
        if detail.get("is_unlocked") is True:
            if existing := await self._direct(detail, self._query(hit), hit.provenance[0]):
                return existing
        if detail.get("is_unlocked") is not False:
            raise MediaWorkflowError("SEARCH_ACCESS_LOOKUP_UNVERIFIED", "HDHive ownership could not be established before unlock")
        current_cost = detail.get("unlock_points")
        if type(current_cost) is not int or not 0 <= current_cost <= cost:
            raise MediaWorkflowError("UNLOCK_PRICE_CHANGED", "HDHive resource cost changed")
        payload = await self.account.api.unlock(cred.app, cred.access_token, slug)
        ready = await self._direct(payload, self._query(hit), hit.provenance[0])
        if ready is None:
            raise MediaWorkflowError("UPSTREAM_OUTCOME_UNKNOWN", "HDHive unlock returned no verified access link")
        return ready

    async def inspect_manual(self, link, *, media_identity: dict | None = None) -> tuple[ResourceHit, ...]:
        """Read a first-party resource slug or an independently established media identity."""
        if link.kind != "resource":
            identity = media_identity or {}
            if identity.get("slug") != link.slug or identity.get("media_type") != link.kind or type(identity.get("tmdb_id")) is not int:
                raise MediaWorkflowError("HDHIVE_MEDIA_ID_REQUIRED", "该影片网页不能证明 TMDB 身份，请选择具体资源链接")
            query = SearchQuery(
                link.kind,
                identity["tmdb_id"],
                identity.get("title", ""),
                None,
                identity.get("year"),
                (),
                (),
                (),
                (),
                (),
                ("share", "magnet"),
                False,
            )
            outcome = await self.discover(query, (), wall_time_ms() + self.config.request_timeout_seconds * 1000)
            if not outcome.hits and outcome.error_code:
                raise MediaWorkflowError(outcome.error_code, "HDHive 当前不能读取该影片资源")
            account_key = await self.account_key()
            return tuple(replace(hit, source_ref={**hit.source_ref, "source_account_key": account_key}) for hit in outcome.hits)

        cred = await self._credentials()
        row = await self.account.api.detail(cred.app, cred.access_token, link.slug)
        owned = row.get("is_unlocked")
        if type(owned) is not bool or not isinstance(row.get("title"), str):
            raise MediaWorkflowError("SEARCH_ACCESS_LOOKUP_UNVERIFIED", "HDHive 详情不含可确认的归属状态")
        media_type = row.get("media_type")
        tmdb_id = row.get("tmdb_id")
        has_identity = media_type in {"movie", "tv"} and type(tmdb_id) is int and tmdb_id > 0
        query = SearchQuery(
            media_type if has_identity else "resource",
            tmdb_id if has_identity else None,
            row["title"],
            None,
            None,
            (),
            (),
            (),
            (),
            (),
            ("share", "magnet"),
            False,
        )
        provenance = ResourceProvenance("re0", None, None, link.slug, 1, _published(row))
        if owned:
            hit = await self._direct(row, query, provenance)
            if hit is None:
                raise MediaWorkflowError("SEARCH_ACCESS_LOOKUP_UNVERIFIED", "HDHive 资源已解锁但未返回可核验的链接")
            hit = replace(hit, source_ref={**hit.source_ref, "resource_id": link.slug, "source_account_key": cred.account_key})
        else:
            if "unlock" not in cred.scopes:
                raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "HDHive 用户授权缺少解锁范围")
            hit = self._locked(row, query, provenance, cred.account_key)
        if not has_identity:
            hit = replace(hit, reported_media_type=None, reported_tmdb_id=None)
        return (hit,)

    async def check_manual_quote(self, hit: ResourceHit, maximum: int) -> None:
        cred, slug = await self._bound(hit)
        detail = await self.account.api.detail(cred.app, cred.access_token, slug)
        if detail.get("is_unlocked") is True:
            return
        current = detail.get("unlock_points")
        if detail.get("is_unlocked") is not False or type(current) is not int or not 0 <= current <= maximum:
            raise MediaWorkflowError("UNLOCK_PRICE_CHANGED", "HDHive 当前价格高于报价或无法核验")

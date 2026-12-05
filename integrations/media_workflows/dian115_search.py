"""Point115 discovery through an explicitly approved developer SDK binding."""

import asyncio
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Protocol

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceHit, ResourceProvenance, SearchQuery, SourceOutcome
from ports.media_workflows.search import PagedSearchSource, PageProgress, SearchPosition, resume_stream
from services.media_workflows.config import SearchConfig
from services.media_workflows.search.coordinator import SourceHits, source_status
from services.media_workflows.search.normalizer import ResourceNormalizer, build_media_evidence
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.secrets import SecretsStore

_OWNER = "search:dian115"
_LIST = "/api/portal/openapi/list-shares"
_UNLOCK = "/api/portal/openapi/unlock"
_PAGE_SIZE = 50


@dataclass(frozen=True, slots=True)
class Dian115Application:
    base_url: str
    api_key: str = field(repr=False)


class Dian115SdkBinding(Protocol):
    """Decode v2 response envelopes and project decoded values at the SDK boundary."""

    async def request(self, application: Dian115Application, path: str, params: dict) -> dict: ...
    async def account_identity(self, application: Dian115Application) -> str | None: ...


@dataclass(frozen=True, slots=True)
class _Share:
    share_id: str
    kind: str
    title: str
    links: tuple[str, ...] = field(repr=False)
    password: str | None = field(repr=False)
    access_state: str
    estimated_cost: int | None
    owned: bool


def _schema_error() -> MediaWorkflowError:
    return MediaWorkflowError("SEARCH_SCHEMA_UNSUPPORTED", "Point115 SDK returned unexpected decoded fields")


def _links(value: object) -> tuple[str, ...]:
    if not isinstance(value, str):
        return ()
    return tuple(dict.fromkeys(line.strip() for line in value.splitlines() if line.strip()))


def parse_dian115_page(payload: dict) -> tuple[list[_Share], int]:
    if not isinstance(payload, dict) or type(payload.get("total")) is not int or payload["total"] < 0 or not isinstance(payload.get("items"), list):
        raise _schema_error()
    rows = []
    for item in payload["items"]:
        if not isinstance(item, dict):
            raise _schema_error()
        raw_id = item.get("share_id")
        if type(raw_id) not in {int, str} or not str(raw_id) or type(item.get("is_unlocked")) is not bool:
            raise _schema_error()
        kind = (
            "share"
            if item.get("share_kind") == "115"
            else "magnet"
            if item.get("share_kind") == "offline" and item.get("offline_type") == "magnet"
            else "unknown"
        )
        cost = item.get("unlock_points")
        if type(cost) is not int or cost < 0:
            cost = None
        password = item.get("password")
        if password is not None and not isinstance(password, str):
            raise _schema_error()
        links = _links(item.get("share_url"))
        rows.append(
            _Share(
                str(raw_id),
                kind,
                str(item.get("title") or item.get("filename") or ""),
                links,
                password,
                "unsupported" if kind == "unknown" else "ready" if item["is_unlocked"] and links else "locked",
                cost,
                item["is_unlocked"],
            )
        )
    if len(rows) > payload["total"]:
        raise _schema_error()
    return rows, payload["total"]


def _list_params(query: SearchQuery) -> dict:
    params = {"tmdb_id": query.tmdb_id, "media_type": query.media_type, "size": _PAGE_SIZE}
    seasons = query.source_seasons()
    if len(seasons) == 1:
        params["season"] = seasons[0]
    if query.resource_kinds == ("magnet",):
        params["share_kind"] = "offline"
    elif query.resource_kinds == ("share",):
        params["share_kind"] = "115"
    return params


def binding_for(config, bindings: dict[str, Dian115SdkBinding]):
    return bindings.get(config.sdk_binding_ref) if config.sdk_binding_ref else None


class Dian115Source(PagedSearchSource):
    def __init__(self, config: SearchConfig, secrets: SecretsStore, normalizer: ResourceNormalizer, bindings: dict[str, Dian115SdkBinding]) -> None:
        self.config, self.secrets, self.normalizer, self.bindings = config, secrets, normalizer, bindings

    async def _connection(self) -> tuple[Dian115Application, Dian115SdkBinding]:
        config = self.config.dian115
        if not config.credential_ref:
            raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "Point115 API credential is unavailable")
        sdk = binding_for(config, self.bindings)
        if config.base_url.rstrip("/") != "https://m.dian115.com":
            raise MediaWorkflowError("SEARCH_PROTOCOL_UNVERIFIED", "Point115 SDK origin has not been verified")
        if sdk is None:
            raise MediaWorkflowError("SEARCH_SDK_REQUIRED", "An approved Point115 developer SDK binding is required")
        secret = await self.secrets.get(config.credential_ref, purpose="search_credential", owner_ref=_OWNER, now_ms=wall_time_ms())
        if not isinstance(api_key := secret.get("api_key"), str) or not api_key:
            raise MediaWorkflowError("SEARCH_AUTH_REQUIRED", "Point115 API credential is unavailable")
        return Dian115Application(config.base_url, api_key), sdk

    async def _identity(self, application: Dian115Application, sdk: Dian115SdkBinding) -> str | None:
        try:
            async with asyncio.timeout(self.config.request_timeout_seconds):
                stable_id = await sdk.account_identity(application)
        except (MediaWorkflowError, TimeoutError, OSError):
            return None
        if not isinstance(stable_id, str) or not stable_id or len(stable_id) > 256:
            return None
        return "dian115:" + sha256(stable_id.encode()).hexdigest()

    async def account_key(self) -> str:
        application, sdk = await self._connection()
        key = await self._identity(application, sdk)
        if not key:
            raise MediaWorkflowError("SEARCH_ACCOUNT_UNVERIFIED", "Point115 has no verified stable account identity")
        return key

    async def unlock_ready(self) -> bool:
        try:
            await self.account_key()
        except MediaWorkflowError:
            return False
        return True

    async def _ready(self, item: _Share, query: SearchQuery, provenance: ResourceProvenance) -> tuple[ResourceHit, ...]:
        return tuple(
            [
                await self.normalizer.normalize(
                    link,
                    item.title or query.title,
                    item.password,
                    query,
                    provenance,
                    reported_tmdb_id=query.tmdb_id,
                    reported_media_type=query.media_type,
                )
                for link in item.links
            ]
        )

    def _unavailable(self, row: _Share, query: SearchQuery, provenance: ResourceProvenance, account: str | None) -> ResourceHit:
        reference = {
            "resource_id": row.share_id,
            "estimated_unlock_cost": row.estimated_cost,
            "source_account_key": account,
            "tmdb_id": query.tmdb_id,
            "media_type": query.media_type,
        }
        identity = "dian115_" + sha256(row.share_id.encode()).hexdigest()[:32]
        return ResourceHit(
            identity,
            row.kind,
            row.access_state,
            "pan115" if row.kind == "share" else None,
            reference,
            None,
            build_media_evidence(row.title or query.title, query, query.tmdb_id, query.media_type),
            query.tmdb_id,
            query.media_type,
            (provenance,),
        )

    async def _add_rows(
        self, rows: list[_Share], page: int, query: SearchQuery, account: str | None, hits: SourceHits, error: str | None
    ) -> tuple[str | None, bool]:
        """Add one listing page; report whether the hit budget stopped the page."""
        for row in rows:
            p = ResourceProvenance("dian115", None, None, row.share_id, page, None)
            try:
                found = await self._ready(row, query, p) if row.access_state == "ready" else (self._unavailable(row, query, p, account),)
            except MediaWorkflowError as exc:
                error = exc.code
                continue
            for hit in found:
                if hit.resource_kind == row.kind and not hits.add(hit):
                    return error, True
        return error, False

    async def discover_pages(self, query: SearchQuery, keywords: tuple[str, ...], deadline_ms: int, progress: PageProgress | None) -> SourceOutcome:
        try:
            app, sdk = await self._connection()
        except MediaWorkflowError as exc:
            return source_status("dian115", "not_configured", exc.code)
        account = await self._identity(app, sdk)
        saved = resume_stream(progress, "dian115")
        if saved.outcome.pages and (not account or account != saved.position.account_key):
            return source_status("dian115", "failed", "SOURCE_ACCOUNT_IDENTITY_CHANGED")
        params = _list_params(query)
        hits = SourceHits(query, self.config.max_hits, saved.outcome.hits)
        requests, pages, observed = saved.outcome.requests, saved.outcome.pages, saved.position.observed
        error, total = saved.outcome.error_code, saved.position.total
        for page in range(saved.position.page, self.config.max_pages + 1):
            remaining = (deadline_ms - wall_time_ms()) / 1000
            if remaining <= 0:
                error = "SEARCH_BUDGET_EXCEEDED"
                break
            if progress:
                await progress.attempt()
            try:
                requests += 1
                async with asyncio.timeout(min(remaining, self.config.request_timeout_seconds)):
                    response = await sdk.request(app, _LIST, params | {"page": page})
                rows, row_count = parse_dian115_page(response)
            except TimeoutError:
                error = "SEARCH_SOURCE_TIMEOUT"
                break
            except (OSError, MediaWorkflowError) as exc:
                error = getattr(exc, "code", "SEARCH_SOURCE_FAILED")
                break
            if (total is not None and total != row_count) or (not rows and observed < row_count):
                error = "SEARCH_PAGINATION_INCOMPLETE"
                break
            total = row_count
            observed += len(rows)
            pages += 1
            error, exceeded = await self._add_rows(rows, page, query, account, hits, error)
            if exceeded:
                return SourceOutcome("dian115", "partial", hits.values(), requests, pages, True, "SEARCH_HIT_BUDGET_EXCEEDED", None, {})
            if progress:
                next_page = self.config.max_pages + 1 if observed >= total else page + 1
                next_position = SearchPosition(page=next_page, observed=observed, total=total, account_key=account)
                await progress.save(
                    next_position, SourceOutcome("dian115", "partial" if error else "success", hits.values(), requests, pages, False, error, None, {})
                )
            if observed >= total:
                break
        truncated = total is not None and observed < total
        status = ("partial" if pages else "failed") if error else "partial" if truncated else "success"
        return SourceOutcome("dian115", status, hits.values(), requests, pages, truncated, error, None, {})

    async def _bound(self, hit: ResourceHit) -> tuple[Dian115Application, Dian115SdkBinding, str]:
        application, sdk = await self._connection()
        account = await self._identity(application, sdk)
        if not account or account != hit.source_ref.get("source_account_key"):
            raise MediaWorkflowError("SOURCE_ACCOUNT_IDENTITY_CHANGED", "Point115 source account identity is unavailable or changed")
        share_id = hit.source_ref.get("resource_id")
        if not isinstance(share_id, str) or not share_id:
            raise MediaWorkflowError("RESOURCE_ID_INVALID", "Point115 resource identifier is invalid")
        return application, sdk, share_id

    @staticmethod
    def _query(hit: ResourceHit) -> SearchQuery:
        return SearchQuery(
            hit.reported_media_type,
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

    async def _current(
        self,
        hit: ResourceHit,
        app: Dian115Application,
        sdk: Dian115SdkBinding,
        share_id: str,
    ) -> _Share | None:
        # list-shares is read-only. Its resource_id refers to the enclosing
        # media, so match the actual share ID within the known TMDB result.
        payload = {"tmdb_id": hit.reported_tmdb_id, "media_type": hit.reported_media_type, "size": _PAGE_SIZE}
        observed = 0
        async with asyncio.timeout(self.config.request_timeout_seconds):
            for page in range(1, self.config.max_pages + 1):
                result = await sdk.request(app, _LIST, payload | {"page": page})
                rows, total = parse_dian115_page(result)
                for row in rows:
                    if row.share_id == share_id and row.kind == hit.resource_kind:
                        return row
                observed += len(rows)
                if not rows or observed >= total:
                    break
        return None

    async def lookup(self, hit: ResourceHit) -> ResourceHit | None:
        app, sdk, share_id = await self._bound(hit)
        row = await self._current(hit, app, sdk, share_id)
        if row is not None and row.access_state == "ready":
            return next(iter(await self._ready(row, self._query(hit), hit.provenance[0])), None)
        return None

    async def resolve(self, hit: ResourceHit, operation_key: str, max_points: int) -> ResourceHit:
        cost = hit.source_ref.get("estimated_unlock_cost")
        if type(cost) is not int or not 0 <= cost <= max_points:
            raise MediaWorkflowError("UNLOCK_BUDGET_EXCEEDED", "Point115 cost is unknown or exceeds authorization")
        app, sdk, share_id = await self._bound(hit)
        current = await self._current(hit, app, sdk, share_id)
        if current is None or current.owned and current.access_state != "ready":
            raise MediaWorkflowError("SEARCH_ACCESS_LOOKUP_UNVERIFIED", "Point115 ownership could not be established before unlock")
        if current.access_state == "ready":
            return (await self._ready(current, self._query(hit), hit.provenance[0]))[0]
        if current.estimated_cost is None or current.estimated_cost > cost:
            raise MediaWorkflowError("UNLOCK_PRICE_CHANGED", "Point115 resource price changed before unlock")
        async with asyncio.timeout(self.config.request_timeout_seconds):
            result = await sdk.request(app, _UNLOCK, {"share_id": share_id})
        if not isinstance(result, dict) or str(result.get("share_id")) != share_id:
            raise _schema_error()
        row = _Share(
            share_id,
            hit.resource_kind,
            hit.evidence.title,
            _links(result.get("share_url")),
            result.get("password"),
            "ready",
            cost,
            True,
        )
        if not row.links:
            raise _schema_error()
        return (await self._ready(row, self._query(hit), hit.provenance[0]))[0]

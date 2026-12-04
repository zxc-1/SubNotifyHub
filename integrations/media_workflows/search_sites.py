"""Choose each site's discovery adapter from its frozen configuration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.dian115_search import Dian115SdkBinding, Dian115Source, binding_for
from integrations.media_workflows.dian115_web_search import Dian115WebSource, PageFactory
from integrations.media_workflows.re0_search import Re0Source
from integrations.media_workflows.re0_web_search import Re0WebSource
from integrations.media_workflows.site_bot_search import SiteBotSource
from integrations.media_workflows.site_web_search import FetchPage, SiteWebSource
from services.media_workflows.config import Dian115Config, SearchConfig
from services.media_workflows.db import SqlTransaction
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.search.re0_account import Re0AccountService
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.secrets import SecretsStore

if TYPE_CHECKING:
    from services.media_workflows.search.telegram_sessions import TelegramSessionService

_SITES = ("re0", "dian115")


class SearchSites:
    def __init__(
        self,
        secrets: SecretsStore,
        re0: Re0AccountService,
        *,
        dian115_bindings: Mapping[str, Dian115SdkBinding] | None = None,
        telegram: TelegramSessionService | None = None,
        web_fetch: FetchPage | None = None,
        dian115_page_factory: PageFactory | None = None,
    ) -> None:
        self.secrets, self.re0 = secrets, re0
        self.dian115_bindings = dict(dian115_bindings or {})
        self.telegram, self.web_fetch = telegram, web_fetch
        self.dian115_page_factory = dian115_page_factory

    async def sources(
        self,
        config: SearchConfig,
        normalizer: ResourceNormalizer,
        *,
        re0_generation: int | None = None,
        telegram_generation: int | None = None,
    ):
        sources = {}
        for source_id in _SITES:
            mode = config.site_access_mode(source_id)
            if mode == "web":
                if source_id == "dian115" and self.web_fetch is None:
                    sources[source_id] = Dian115WebSource(config, normalizer, page_factory=self.dian115_page_factory)
                elif source_id == "re0":
                    sources[source_id] = Re0WebSource(config, normalizer, fetch=self.web_fetch)
                else:
                    sources[source_id] = SiteWebSource(source_id, config, normalizer, fetch=self.web_fetch)
            elif mode == "telegram_bot":
                sources[source_id] = SiteBotSource(source_id, config.site_bot_username(source_id), self.telegram, telegram_generation, config, normalizer)
            elif source_id == "re0":
                sources[source_id] = Re0Source(config, self.re0, normalizer, generation=re0_generation)
            else:
                sources[source_id] = Dian115Source(config, self.secrets, normalizer, self.dian115_bindings)
        return sources

    async def reasons(self, config: SearchConfig) -> dict[str, str | None]:
        return (await self._status(config))["readiness"]

    async def status_in(self, tx: SqlTransaction, config: SearchConfig) -> dict:
        return await self._status(config, tx=tx)

    async def _status(self, config: SearchConfig, *, tx: SqlTransaction | None = None) -> dict:
        telegram_reason = "SEARCH_AUTH_REQUIRED"
        if self.telegram is not None and any(config.site_bot_username(site) for site in _SITES):
            session = await self.telegram.status_in(tx, config.tg_private) if tx is not None else await self.telegram.status()
            if session.get("retry_at_ms") is not None:
                telegram_reason = "TELEGRAM_FLOOD_WAIT"
            else:
                telegram_reason = None if session["state"] == "ready" else session.get("reason") or "SEARCH_AUTH_REQUIRED"

        readiness = {}
        re0_generation = None
        for source_id in _SITES:
            mode = config.site_access_mode(source_id)
            if mode == "telegram_bot":
                reason = telegram_reason if config.site_bot_username(source_id) else "SEARCH_BOT_NOT_CONFIGURED"
            elif mode == "web":
                reason = None
            elif source_id == "re0":
                account = await self.re0.status_in(tx, config.re0) if tx is not None else await self.re0.status()
                reason = None if account["state"] == "ready" else account.get("reason") or "SEARCH_AUTH_REQUIRED"
                re0_generation = account["account_generation"]
            else:
                reason = await self._dian115_api_reason(config.dian115, tx)
            readiness[source_id] = reason
        return {"readiness": readiness, "re0_generation": re0_generation}

    async def _dian115_api_reason(self, dian: Dian115Config, tx: SqlTransaction | None) -> str | None:
        if not dian.credential_ref:
            return "SEARCH_AUTH_REQUIRED"
        if dian.base_url.rstrip("/") != "https://m.dian115.com":
            return "SEARCH_PROTOCOL_UNVERIFIED"
        if binding_for(dian, self.dian115_bindings) is None:
            return "SEARCH_SDK_REQUIRED"
        try:
            await self.secrets.get(dian.credential_ref, purpose="search_credential", owner_ref="search:dian115", now_ms=wall_time_ms(), tx=tx)
        except MediaWorkflowError as exc:
            return exc.code
        return None

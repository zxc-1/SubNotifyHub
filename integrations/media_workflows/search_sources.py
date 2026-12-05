"""Built-in discovery adapters that the native runtime hands to the search use case."""

from collections.abc import Awaitable, Callable, Sequence

from integrations.media_workflows.crawler_search import CrawlerSearchSource
from integrations.media_workflows.manual_search import ManualSource
from integrations.media_workflows.pansou import PansouSource
from integrations.media_workflows.telegram_http import telegram_http_get
from integrations.media_workflows.tg_public_search import TelegramPublicSource
from ports.media_workflows.search import SearchSourcePort
from services.media_workflows.config import SearchConfig
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.search.telegram_sessions import load_telegram_proxy
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.secrets import SecretsStore


class BuiltinSearchSources:
    """Pansou, manual links, public Telegram pages and the crawler pool, built per frozen search configuration."""

    def __init__(self, secrets: SecretsStore) -> None:
        self.secrets = secrets

    def manual(self, sources: Sequence[dict], normalizer: ResourceNormalizer, max_attempted: int, *, owner_ref: str) -> SearchSourcePort:
        return ManualSource(tuple(sources), self.secrets, normalizer, max_attempted, manual_owner_ref=owner_ref)

    def discovery(
        self,
        search: SearchConfig,
        normalizer: ResourceNormalizer,
        *,
        manual_sources: Sequence[dict],
        manual_owner_ref: str,
        crawler_pool: Callable[[], Awaitable[object]] | None,
    ) -> dict[str, SearchSourcePort]:
        async def public_fetch(url, timeout):
            # Public pages go through the saved Telegram proxy, read again for every page.
            proxy, auth = await load_telegram_proxy(search.tg_private, self.secrets, wall_time_ms())
            return await telegram_http_get(url, proxy=proxy, proxy_auth=auth, timeout=timeout)

        adapters = {
            "pansou": PansouSource(search, normalizer),
            "manual": self.manual(manual_sources, normalizer, search.validation.max_attempted, owner_ref=manual_owner_ref),
            "tg_public": TelegramPublicSource(search, normalizer, public_fetch),
        }
        if crawler_pool:
            adapters["crawler"] = CrawlerSearchSource(crawler_pool, search, normalizer)
        return adapters

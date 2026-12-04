import pytest
from pydantic import ValidationError

from domain.media_workflows.search import SearchQuery
from integrations.media_workflows.dian115_search import Dian115Source
from integrations.media_workflows.re0_search import Re0Source
from integrations.media_workflows.search_sites import SearchSites
from integrations.media_workflows.site_bot_search import SiteBotSource
from integrations.media_workflows.site_web_search import SiteWebSource
from services.media_workflows.config import SearchConfig
from services.media_workflows.stores.events import wall_time_ms


@pytest.mark.parametrize(
    ("source_id", "settings", "mode"),
    [
        ("dian115", {}, "web"),
        ("re0", {}, "web"),
        ("dian115", {"credential_ref": "old-ref"}, "api"),
        ("dian115", {"sdk_binding_ref": "old-sdk"}, "api"),
        ("re0", {"credential_ref": "old-ref"}, "api"),
        ("re0", {"client_id": "old-id"}, "api"),
        ("re0", {"redirect_uri": "https://app.invalid/callback"}, "api"),
        ("dian115", {"bot_username": "@FixtureBot", "sdk_binding_ref": "old-sdk"}, "telegram_bot"),
        ("re0", {"bot_username": "FixtureBot", "client_id": "old-id"}, "telegram_bot"),
        ("re0", {"access_mode": "web", "credential_ref": "old-ref", "bot_username": "FixtureBot"}, "web"),
        ("dian115", {"access_mode": "api", "bot_username": "FixtureBot"}, "api"),
        ("re0", {"access_mode": "telegram_bot"}, "telegram_bot"),
    ],
)
def test_effective_route_follows_stored_config_on_reload(source_id, settings, mode):
    snapshot = SearchConfig.model_validate({source_id: settings}).model_dump(mode="json")
    assert SearchConfig.model_validate(snapshot).site_access_mode(source_id) == mode


def test_bot_identity_uses_explicit_handle_or_public_re0_bot():
    search = SearchConfig.model_validate({"dian115": {"bot_username": "@PointFixtureBot"}, "re0": {"access_mode": "telegram_bot"}})
    assert search.site_bot_username("dian115") == "PointFixtureBot"
    assert search.site_bot_username("re0") == "HDHiveBot"
    empty = SearchConfig.model_validate({"dian115": {"access_mode": "telegram_bot"}})
    assert empty.site_bot_username("dian115") is None
    assert empty.site_bot_username("re0") is None


@pytest.mark.parametrize("value", ["", "@abc", "@@FixtureBot", "https://t.me/FixtureBot", "FixtureBot?start=payload", "9FixtureBot", "F" * 33, "Fixture Bot"])
@pytest.mark.parametrize("source_id", ["dian115", "re0"])
def test_only_a_telegram_handle_is_accepted(source_id, value):
    with pytest.raises(ValidationError) as error:
        SearchConfig.model_validate({source_id: {"bot_username": value}})
    assert error.value.errors()[0]["type"] == "string_pattern_mismatch"


@pytest.mark.asyncio
async def test_web_does_not_read_any_account_for_status_or_discovery_setup():
    sites = SearchSites(object(), object())
    config = SearchConfig()
    assert await sites.reasons(config) == {"dian115": None, "re0": None}
    assert await sites.status_in(object(), config) == {"readiness": {"dian115": None, "re0": None}, "re0_generation": None}
    adapters = await sites.sources(config, object())
    for adapter in adapters.values():
        assert isinstance(adapter, SiteWebSource)
        assert not await adapter.unlock_ready()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "reason"),
    [
        ({"state": "ready"}, None),
        ({"state": "disconnected", "reason": None}, "SEARCH_AUTH_REQUIRED"),
        ({"state": "revoked", "reason": "TELEGRAM_SESSION_REVOKED"}, "TELEGRAM_SESSION_REVOKED"),
        ({"state": "ready", "retry_at_ms": 123_000}, "TELEGRAM_FLOOD_WAIT"),
    ],
)
async def test_bot_readiness_uses_account_in_the_callers_transaction_without_channels(status, reason):
    config = SearchConfig.model_validate({"dian115": {"bot_username": "PointFixtureBot"}, "re0": {"access_mode": "telegram_bot"}})
    transaction = object()
    status_calls = []

    class Telegram:
        async def status(self):
            status_calls.append("current")
            return status

        async def status_in(self, tx, settings):
            assert tx is transaction and settings is config.tg_private
            status_calls.append("transaction")
            return status

    sites = SearchSites(object(), object(), telegram=Telegram())
    expected = {"dian115": reason, "re0": reason}
    assert await sites.reasons(config) == expected
    assert await sites.status_in(transaction, config) == {"readiness": expected, "re0_generation": None}
    assert status_calls == ["current", "transaction"]


@pytest.mark.asyncio
async def test_missing_bot_identity_or_frozen_telegram_account_stops_before_contact():
    config = SearchConfig.model_validate({"dian115": {"access_mode": "telegram_bot"}, "re0": {"access_mode": "telegram_bot"}})
    sites = SearchSites(object(), object())
    assert await sites.reasons(config) == {"dian115": "SEARCH_BOT_NOT_CONFIGURED", "re0": "SEARCH_AUTH_REQUIRED"}
    query = SearchQuery("movie", 9, "Film", None, None, (), (), (), (), ("pan115",), ("share", "magnet"), False)
    adapters = await sites.sources(config, object())
    for source_id, code in (("dian115", "SEARCH_BOT_NOT_CONFIGURED"), ("re0", "SEARCH_AUTH_REQUIRED")):
        assert isinstance(adapters[source_id], SiteBotSource)
        assert not await adapters[source_id].unlock_ready()
        result = await adapters[source_id].discover(query, ("Film",), wall_time_ms() + 1000)
        assert (result.status, result.error_code, result.requests) == ("not_configured", code, 0)

    class ReplacedAccount:
        async def generation(self):
            return 4

    sites = SearchSites(object(), object(), telegram=ReplacedAccount())
    for frozen, expected in ((None, "SEARCH_AUTH_REQUIRED"), (3, "SESSION_IDENTITY_CHANGED")):
        adapters = await sites.sources(config, object(), telegram_generation=frozen)
        result = await adapters["re0"].discover(query, ("Film",), wall_time_ms() + 1000)
        assert (result.error_code, result.requests) == (expected, 0)


@pytest.mark.asyncio
async def test_legacy_api_snapshots_keep_their_credential_requirements_and_bound_adapter():
    config = SearchConfig.model_validate({"dian115": {"credential_ref": "old"}, "re0": {"client_id": "old"}})
    tx = object()

    class Account:
        async def status_in(self, handle, settings):
            assert handle is tx and settings is config.re0
            return {"state": "ready", "account_generation": 12}

    sites = SearchSites(object(), Account())
    assert await sites.status_in(tx, config) == {"readiness": {"dian115": "SEARCH_SDK_REQUIRED", "re0": None}, "re0_generation": 12}
    adapters = await sites.sources(config, object(), re0_generation=8)
    assert isinstance(adapters["dian115"], Dian115Source)
    assert isinstance(adapters["re0"], Re0Source) and adapters["re0"].generation == 8


@pytest.mark.asyncio
async def test_re0_api_execution_without_frozen_identity_does_not_adopt_the_active_account():
    class Account:
        calls = []

        async def generation(self):
            self.calls.append("current generation")
            return 9

        async def credentials(self, *, generation, config):
            self.calls.append("credentials")
            raise AssertionError("queued discovery cannot use the current login")

    account = Account()
    config = SearchConfig.model_validate({"re0": {"client_id": "historical-app"}})
    adapters = await SearchSites(object(), account).sources(config, object(), re0_generation=None)
    query = SearchQuery("movie", 9, "Film", None, None, (), (), (), (), ("pan115",), ("share",), False)
    outcome = await adapters["re0"].discover(query, (), wall_time_ms() + 1_000)
    assert (outcome.status, outcome.error_code, outcome.requests) == ("not_configured", "SEARCH_AUTH_REQUIRED", 0)
    assert account.calls == []

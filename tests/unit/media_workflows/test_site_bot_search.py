from dataclasses import dataclass

import pytest
import pytest_asyncio

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import SearchQuery
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.config import SearchConfig
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.search.normalizer import ResourceNormalizer
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.secrets import SecretsStore

pytestmark = pytest.mark.asyncio
_SHARE = "https://115.com/s/publicfixture"
_MAGNET = f"magnet:?xt=urn:btih:{'a' * 40}&tr=https://tracker.invalid/private-passkey"


@dataclass
class BotReply:
    result_id: str
    text: str
    links: tuple[str, ...] = ()


class Telegram:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []
        self.current = 7

    async def generation(self):
        return self.current

    async def search_bot(self, generation, bot_username, term, limit):
        self.calls.append((generation, bot_username, term, limit))
        response = next(self.responses)
        if isinstance(response, MediaWorkflowError):
            raise response
        return response


def _query(*, rapid=False):
    return SearchQuery("tv", 42, "Fixture", None, 2024, (1,), (), (), (), ("pan115", "quark") if rapid else ("pan115",), ("share", "magnet"), rapid)


@pytest_asyncio.fixture
async def vault(tmp_path):
    path = tmp_path / "search.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        yield SecretsStore(db, MediaSecretVault.initialize(path))
    finally:
        await db.close()


@pytest.mark.parametrize("source_id", ("dian115", "re0"))
async def test_normalizes_displayed_share_and_magnet_without_using_requested_title(vault, source_id):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    response = (
        BotReply("private-result-id", f"Fixture (2024) S01E03\n115：{_SHARE}\n提取码：pq45"),
        BotReply("2", "Other Show (2023) S02E04", (_MAGNET,)),
    )
    session = Telegram(response)
    source = SiteBotSource(source_id, "fixture_bot", session, 7, SearchConfig(max_keywords=1), ResourceNormalizer(vault, owner_ref="library:default"))
    result = await source.discover(_query(), ("Fixture S01", "second query"), wall_time_ms() + 5_000)
    assert result.source_id == source_id and result.status == "success"
    assert (result.requests, result.pages, result.truncated) == (1, 1, False)
    assert [call[:3] for call in session.calls] == [(7, "fixture_bot", "Fixture S01")]
    share, magnet = result.hits
    assert (share.provider_id, share.evidence.title, share.evidence.year) == ("pan115", "Fixture", 2024)
    assert [(item.season, item.episode) for item in share.evidence.episodes] == [(1, 3)]
    assert (magnet.resource_kind, magnet.evidence.title, magnet.evidence.year, magnet.evidence.episodes) == ("magnet", "Other Show", 2023, ())
    assert all(hit.provenance[0].source_id == source_id for hit in result.hits)
    assert all(hit.provenance[0].channel_id == "fixture_bot" for hit in result.hits)
    access = await vault.get(share.secret_ref, purpose="share_access", owner_ref="library:default", now_ms=wall_time_ms())
    assert (access["share_code"], access["receive_code"]) == ("publicfixture", "pq45")
    for value in (_SHARE, _MAGNET, "pq45", "private-result-id"):
        assert value not in repr(result)
    assert await source.unlock_ready() is False


@pytest.mark.parametrize(
    ("notice", "code", "status"),
    (
        ("请先登录后搜索", "SITE_BOT_LOGIN_REQUIRED", "not_configured"),
        ("此资源仅高级会员可查看", "SITE_BOT_TIER_REQUIRED", "unsupported"),
        ("请先完成人机验证后继续", "SITE_BOT_VERIFICATION_REQUIRED", "unsupported"),
        ("请在官方界面确认解锁", "SITE_BOT_UNLOCK_REQUIRED", "unsupported"),
        ("未知命令", "SITE_BOT_SEARCH_COMMAND_UNAVAILABLE", "unsupported"),
    ),
)
async def test_reports_explicit_gate_instead_of_normalizing_its_links(notice, code, status):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    session = Telegram((BotReply("1", f"{notice}\n{_SHARE}"),))
    source = SiteBotSource("dian115", "fixture_bot", session, 7, SearchConfig(), object())
    result = await source.discover(_query(), ("Fixture",), wall_time_ms() + 5_000)
    assert (result.status, result.error_code, result.hits) == (status, code, ())


async def test_visible_resources_and_access_notices_are_independent(vault):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    session = Telegram((BotReply("1", "请在官方界面确认解锁", (_SHARE,)), BotReply("2", "Fixture (2024) S01E01", (_MAGNET,))))
    source = SiteBotSource("re0", "fixture_bot", session, 7, SearchConfig(), ResourceNormalizer(vault, owner_ref="library:default"))
    result = await source.discover(_query(), ("Fixture",), wall_time_ms() + 5_000)
    assert (result.status, result.error_code) == ("partial", "SITE_BOT_UNLOCK_REQUIRED")
    (hit,) = result.hits
    assert hit.resource_kind == "magnet" and hit.access_state == "ready"


async def test_detached_url_uses_explicit_reply_fields_and_preserves_the_share_code(vault):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    reply = BotReply("1", "片名：Fixture\n年份：2024\n季集：S01E02\n提取码：ax34", (_SHARE, "https://re0.me/"))
    session = Telegram((reply,))
    source = SiteBotSource("re0", "fixture_bot", session, 7, SearchConfig(), ResourceNormalizer(vault, owner_ref="library:default"))
    result = await source.discover(_query(), ("Fixture",), wall_time_ms() + 5_000)
    (hit,) = result.hits
    assert result.status == "success"
    assert (hit.evidence.title, hit.evidence.year) == ("Fixture", 2024)
    assert [(item.season, item.episode) for item in hit.evidence.episodes] == [(1, 2)]
    access = await vault.get(hit.secret_ref, purpose="share_access", owner_ref="library:default", now_ms=wall_time_ms())
    assert access["receive_code"] == "ax34"


@pytest.mark.parametrize("responses", ((), (BotReply("1", "未找到相关资源。"),)))
async def test_verified_bot_search_can_report_no_results(responses):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    source = SiteBotSource("re0", "fixture_bot", Telegram(responses), 7, SearchConfig(), object())
    result = await source.discover(_query(), ("Fixture",), wall_time_ms() + 5_000)
    assert (result.status, result.error_code, result.hits) == ("success", None, ())


async def test_keeps_visible_rapid_provider_and_never_guesses_ambiguous_titles(vault):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    links = ("https://pan.quark.cn/s/example", _MAGNET)
    reply = BotReply("3", "Fixture S01E01\nUnrelated S01E02", links)
    source = SiteBotSource("re0", "@fixture_bot", Telegram((reply,)), 7, SearchConfig(), ResourceNormalizer(vault, owner_ref="library:default"))
    result = await source.discover(_query(rapid=True), ("Fixture",), wall_time_ms() + 5_000)
    assert result.status == "success" and result.user_entry_url == "https://t.me/fixture_bot"
    assert [(hit.resource_kind, hit.provider_id, hit.evidence.episodes) for hit in result.hits] == [("share", "quark", ()), ("magnet", None, ())]


@pytest.mark.parametrize(
    ("bot", "generation", "error"),
    ((None, 7, "SEARCH_BOT_NOT_CONFIGURED"), ("xx_bot?start=secret", 7, "SEARCH_BOT_NOT_CONFIGURED"), ("fixture_bot", None, "SEARCH_AUTH_REQUIRED")),
)
async def test_missing_bot_or_session_does_not_make_a_request(bot, generation, error):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    session = Telegram()
    source = SiteBotSource("re0", bot, session, generation, SearchConfig(), object())
    result = await source.discover(_query(), (), wall_time_ms() + 5_000)
    assert (result.status, result.error_code, session.calls) == ("not_configured", error, [])
    assert result.user_entry_url == ("https://t.me/fixture_bot" if generation is None else None)


async def test_preserves_wait_time_and_safe_diagnostic_after_success(vault):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    retry_at = wall_time_ms() + 45_000
    first = (BotReply("1", "Fixture (2024) S01E01", (_MAGNET,)),)
    limit = MediaWorkflowError("TELEGRAM_FLOOD_WAIT", "private reply body", details={"retry_at_ms": retry_at, "raw": "private captcha"})
    session = Telegram(first, limit)
    source = SiteBotSource("re0", "fixture_bot", session, 7, SearchConfig(), ResourceNormalizer(vault, owner_ref="library:default"))
    result = await source.discover(_query(), ("first", "second", "third"), wall_time_ms() + 5_000)
    assert (result.status, result.requests, result.pages, result.retry_at_ms) == ("partial", 2, 1, retry_at)
    assert result.error_code == "TELEGRAM_FLOOD_WAIT" and len(result.hits) == 1
    assert "private reply body" not in repr(result) and "private captcha" not in repr(result)


@pytest.mark.parametrize("late", (False, True))
async def test_generation_change_discards_hits_and_prevents_further_queries(vault, late):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    first = (BotReply("1", "Fixture (2024) S01E01", (_MAGNET,)),)

    class Switched(Telegram):
        async def search_bot(self, generation, bot_username, term, limit):
            response = await super().search_bot(generation, bot_username, term, limit)
            self.current = 8
            return response

    session = Switched(first) if late else Telegram()
    if not late:
        session.current = 8
    source = SiteBotSource("re0", "fixture_bot", session, 7, SearchConfig(), ResourceNormalizer(vault, owner_ref="library:default"))
    result = await source.discover(_query(), ("first", "second"), wall_time_ms() + 5_000)
    assert (result.status, result.error_code, result.hits) == ("failed", "SESSION_IDENTITY_CHANGED", ())
    assert len(session.calls) == int(late)


async def test_source_budget_filters_before_limit_and_does_not_invent_empty_results(vault):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    first = (
        BotReply("1", "Fixture S01E01", ("https://pan.quark.cn/s/example",)),
        BotReply("2", "Fixture S01E01", (_MAGNET,)),
    )
    second = (BotReply("3", "Fixture S01E01", ("https://re0.me/resource/page",)),)
    session = Telegram(first, second)
    config = SearchConfig(max_hits=1, max_keywords=1)
    source = SiteBotSource("re0", "fixture_bot", session, 7, config, ResourceNormalizer(vault, owner_ref="library:default"))
    result = await source.discover(_query(), (), wall_time_ms() + 5_000)
    assert len(session.calls) == 1
    assert len(result.hits) == 1 and result.hits[0].resource_kind == "magnet"
    result = await source.discover(_query(), ("Fixture",), wall_time_ms() + 5_000)
    assert (result.status, result.error_code, result.hits) == ("unsupported", "SITE_BOT_RESOURCE_LINK_UNAVAILABLE", ())
    expired = await source.discover(_query(), ("Fixture",), wall_time_ms() - 1)
    assert expired.truncated and expired.error_code == "SEARCH_BUDGET_EXCEEDED" and len(session.calls) == 2


async def _one_reply(vault, reply):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    source = SiteBotSource("re0", "fixture_bot", Telegram((reply,)), 7, SearchConfig(), ResourceNormalizer(vault, owner_ref="library:default"))
    result = await source.discover(_query(), ("Fixture",), wall_time_ms() + 5_000)
    access = {}
    for hit in result.hits:
        secret = await vault.get(hit.secret_ref, purpose="share_access", owner_ref="library:default", now_ms=wall_time_ms())
        access[secret["share_code"]] = (hit.evidence.title, secret["receive_code"])
    return result, access


@pytest.mark.parametrize("separator", ("\n\n", "\n"))
async def test_separate_result_headings_own_only_their_own_access_code(vault, separator):
    reply = BotReply("1", f"First (2024)\nhttps://115.com/s/first{separator}Second (2024)\n提取码：test42\nhttps://115.com/s/second")
    result, access = await _one_reply(vault, reply)
    assert result.status == "success"
    assert access == {"first": ("First", None), "second": ("Second", "test42")}


@pytest.mark.parametrize("hint", ("\n提取码：wrong", " 提取码：wrong"))
async def test_share_url_access_code_wins_over_a_separate_displayed_hint(vault, hint):
    _, access = await _one_reply(vault, BotReply("1", f"Fixture (2024)\n{_SHARE}?code=right{hint}"))
    assert access["publicfixture"] == ("Fixture", "right")


async def test_one_ambiguous_code_for_two_links_is_unassigned(vault):
    result, access = await _one_reply(vault, BotReply("1", f"Fixture (2024)\n{_SHARE}\nhttps://115.com/s/alternate\n提取码：maybe"))
    assert access == {"publicfixture": ("Fixture", None), "alternate": ("Fixture", None)}
    assert (result.status, result.error_code) == ("partial", "SITE_BOT_ACCESS_CODE_AMBIGUOUS")
    assert all(hit.access_state == "unsupported" for hit in result.hits)


async def test_conflicting_codes_for_one_link_are_held_for_manual_review(vault):
    result, access = await _one_reply(vault, BotReply("1", f"Fixture (2024)\n{_SHARE}\n提取码：abc3\n提取码：xyz4"))
    assert access["publicfixture"] == ("Fixture", None)
    assert result.error_code == "SITE_BOT_ACCESS_CODE_AMBIGUOUS" and result.hits[0].access_state == "unsupported"


async def test_two_unscoped_headings_cannot_assign_episode_evidence_to_a_direct_link(vault):
    result, _ = await _one_reply(vault, BotReply("1", f"Other (2024) S01E02\nFixture (2024) S01E03\n{_SHARE}"))
    (hit,) = result.hits
    assert not hit.evidence.episodes


@pytest.mark.parametrize("detached", (False, True))
async def test_one_malformed_url_does_not_drop_another_resource_in_the_same_reply(vault, detached):
    urls = ("https://[broken", _SHARE)
    reply = BotReply("1", "Fixture (2024)", urls) if detached else BotReply("1", "Fixture (2024)\n" + " ".join(urls))
    _, access = await _one_reply(vault, reply)
    assert access == {"publicfixture": ("Fixture", None)}


async def test_public_card_and_restricted_card_inside_the_same_reply(vault):
    text = f"Fixture (2024)\n{_SHARE}\n\n片名：Paid same reply\n此资源仅高级会员可查看\nhttps://115.com/s/restricted"
    result, access = await _one_reply(vault, BotReply("1", text, ("https://115.com/s/unscoped",)))
    assert (result.status, result.error_code) == ("partial", "SITE_BOT_TIER_REQUIRED")
    assert access == {"publicfixture": ("Fixture", None)}


async def test_a_reply_wide_challenge_stops_queries_and_withholds_unscoped_links(vault):
    from integrations.media_workflows.site_bot_search import SiteBotSource

    session = Telegram((BotReply("1", f"请先完成人机验证\n\n{_SHARE}"),), (BotReply("2", "未找到相关资源。"),))
    source = SiteBotSource("re0", "fixture_bot", session, 7, SearchConfig(), ResourceNormalizer(vault, owner_ref="library:default"))
    result = await source.discover(_query(), ("Fixture", "another title"), wall_time_ms() + 5_000)
    assert (result.status, result.error_code, result.hits) == ("unsupported", "SITE_BOT_VERIFICATION_REQUIRED", ())
    assert len(session.calls) == 1


async def test_bot_interaction_required_points_to_the_ordinary_bot_entry():
    from integrations.media_workflows.site_bot_search import SiteBotSource

    session = Telegram(MediaWorkflowError("TELEGRAM_BOT_INTERACTION_REQUIRED", "opaque switch content"))
    source = SiteBotSource("re0", "fixture_bot", session, 7, SearchConfig(), object())
    result = await source.discover(_query(), ("Fixture",), wall_time_ms() + 5_000)
    assert (result.status, result.error_code, result.user_entry_url) == ("unsupported", "TELEGRAM_BOT_INTERACTION_REQUIRED", "https://t.me/fixture_bot")
    assert not result.hits and "opaque switch content" not in repr(result)


async def test_bot_queries_exclude_credentials_and_commands():
    from integrations.media_workflows.site_bot_search import SiteBotSource

    session = Telegram((), (), ())
    source = SiteBotSource("re0", "fixture_bot", session, 7, SearchConfig(), object())
    result = await source.discover(_query(), ("Film token=opaque", "/start private", f"Fixture {_SHARE} 提取码：secret"), wall_time_ms() + 5_000)
    assert result.status == "success"
    assert [term for _, _, term, _ in session.calls] == ["Fixture"]

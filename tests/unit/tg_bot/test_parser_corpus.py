from __future__ import annotations

from dataclasses import dataclass

import pytest

from tg_bot.common.parser import parse_incoming_text


@dataclass(frozen=True, slots=True)
class ParserCorpusCase:
    name: str
    text: str
    expected_kind: str
    expected_share_urls: tuple[str, ...] = ()
    expected_telegra_urls: tuple[str, ...] = ()
    expected_offline_urls: tuple[str, ...] = ()
    expected_hdhive_urls: tuple[str, ...] = ()
    expected_http_other_urls: tuple[str, ...] = ()
    expected_tmdb_id: int | None = None
    expected_season: int | None = None
    expected_text: str | None = None
    require_hint_text_raw: bool = False


CASES = [
    ParserCorpusCase(
        name="slash-command",
        text="/start",
        expected_kind="cmd",
    ),
    ParserCorpusCase(
        name="bind-share-and-explicit-tmdb",
        text="/bind 24680 https://115.com/s/abcd?password=y909",
        expected_kind="url_sets",
        expected_share_urls=("https://115.com/s/abcd?password=y909",),
        expected_tmdb_id=24680,
    ),
    ParserCorpusCase(
        name="forwarded-card-share-keeps-raw-hint",
        text=("https://115cdn.com/s/swfdibe3wrb?password=l9c6\n🎥 斗牛 (2009)\n⭐ 评分：7.1\n📢 频道：@Lsp115\n🔖 标签: #斗牛 #电影\n"),
        expected_kind="url_sets",
        expected_share_urls=("https://115.com/s/swfdibe3wrb?password=l9c6",),
        require_hint_text_raw=True,
    ),
    ParserCorpusCase(
        name="share-with-separate-password-and-season-hint",
        text="https://115.com/s/abcd 提取码：y909 The.Show.S02E01",
        expected_kind="url_sets",
        expected_share_urls=("https://115.com/s/abcd?password=y909",),
        expected_season=2,
    ),
    ParserCorpusCase(
        name="telegra-container",
        text="https://telegra.ph/example-live",
        expected_kind="url_sets",
        expected_telegra_urls=("https://telegra.ph/example-live",),
    ),
    ParserCorpusCase(
        name="offline-magnet",
        text="magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678",
        expected_kind="url_sets",
        expected_offline_urls=("magnet:?xt=urn:btih:1234567890ABCDEF1234567890ABCDEF12345678",),
    ),
    ParserCorpusCase(
        name="hdhive-plus-http-other",
        text="https://re0.me/movie/abc-123 https://example.com/a",
        expected_kind="url_sets",
        expected_hdhive_urls=("https://re0.me/movie/abc-123",),
        expected_http_other_urls=("https://example.com/a",),
    ),
    ParserCorpusCase(
        # hdhive.com 已停放：旧链接照样认成 HDHive，但换成现在的域名，不当普通网页链接
        name="hdhive-legacy-domain-rewritten",
        text="https://hdhive.com/movie/abc-123 https://example.com/a",
        expected_kind="url_sets",
        expected_hdhive_urls=("https://re0.me/movie/abc-123",),
        expected_http_other_urls=("https://example.com/a",),
    ),
    ParserCorpusCase(
        name="plain-text-fallback",
        text="只是普通文本，没有链接",
        expected_kind="text",
        expected_text="只是普通文本，没有链接",
    ),
    ParserCorpusCase(
        name="explicit-tmdb-marker-and-share",
        text="https://115.com/s/abcd?password=y909 tmdb:2468",
        expected_kind="url_sets",
        expected_share_urls=("https://115.com/s/abcd?password=y909",),
        expected_tmdb_id=2468,
    ),
    ParserCorpusCase(
        name="evil115-is-not-share",
        text="https://evil115.com/s/abcd?password=1234",
        expected_kind="url_sets",
        expected_http_other_urls=("https://evil115.com/s/abcd?password=1234",),
    ),
    ParserCorpusCase(
        name="rapid-quark-share-stays-http-other",
        text="https://pan.quark.cn/s/qid dir=12345",
        expected_kind="url_sets",
        expected_http_other_urls=("https://pan.quark.cn/s/qid",),
    ),
    ParserCorpusCase(
        name="rapid-uc-share-stays-http-other",
        text="https://drive.uc.cn/s/uid",
        expected_kind="url_sets",
        expected_http_other_urls=("https://drive.uc.cn/s/uid",),
    ),
    ParserCorpusCase(
        name="rapid-baidu-share-stays-http-other",
        text="https://pan.baidu.com/s/1abc",
        expected_kind="url_sets",
        expected_http_other_urls=("https://pan.baidu.com/s/1abc",),
    ),
]

EXPECTED_URL_SETS_KEYS = {
    "kind",
    "share_urls",
    "telegra_urls",
    "offline_urls",
    "hdhive_urls",
    "http_other_urls",
    "http_other_ctx",
    "hint_text",
    "hint_text_raw",
    "tmdb_id",
    "wp_path_id",
    "season",
}


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_parse_incoming_message_corpus_contract(case: ParserCorpusCase) -> None:
    from tg_bot.common.parse_models import ParsedInboundMessage
    from tg_bot.common.parser import parse_incoming_message

    result = parse_incoming_message(case.text)

    assert isinstance(result, ParsedInboundMessage)
    assert result.kind == case.expected_kind
    assert tuple(result.share_urls) == case.expected_share_urls
    assert tuple(result.telegra_urls) == case.expected_telegra_urls
    assert tuple(result.offline_urls) == case.expected_offline_urls
    assert tuple(result.hdhive_urls) == case.expected_hdhive_urls
    assert tuple(result.http_other_urls) == case.expected_http_other_urls
    assert result.tmdb_id == case.expected_tmdb_id
    assert result.season == case.expected_season
    assert result.text == case.expected_text
    if case.require_hint_text_raw:
        assert result.hint_text_raw
        assert "\n" in result.hint_text_raw


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_parse_incoming_text_stays_in_sync_with_explicit_contract(case: ParserCorpusCase) -> None:
    from tg_bot.common.parser import parse_incoming_message

    parsed = parse_incoming_message(case.text)
    legacy = parse_incoming_text(case.text)

    assert legacy == parsed.to_legacy_dict()
    if parsed.kind == "url_sets":
        assert set(legacy) == EXPECTED_URL_SETS_KEYS


def test_parsed_inbound_message_to_legacy_dict_keeps_legacy_field_contract() -> None:
    from tg_bot.common.parse_models import ParsedInboundMessage

    parsed = ParsedInboundMessage.from_legacy_dict(
        {
            "kind": "cmd",
            "cmd": "bind",
            "args": [" 1 ", "", "2"],
            "arg_text": "",
            "share_url": "https://115.com/s/demo?password=abcd",
        }
    )

    assert parsed.to_legacy_dict() == {
        "kind": "cmd",
        "cmd": "bind",
        "args": ["1", "2"],
        "arg_text": "",
        "share_url": "https://115.com/s/demo?password=abcd",
    }


def test_parsed_inbound_message_to_legacy_dict_keeps_url_sets_keys_even_when_empty() -> None:
    from tg_bot.common.parse_models import ParsedInboundMessage

    parsed = ParsedInboundMessage.url_sets(
        share_urls=[],
        telegra_urls=[],
        offline_urls=[],
        hdhive_urls=[],
        http_other_urls=[],
        http_other_ctx=None,
        wp_path_id=None,
        hint_text=None,
        hint_text_raw=None,
        tmdb_id=None,
        season=None,
    )

    assert parsed.to_legacy_dict() == {
        "kind": "url_sets",
        "share_urls": [],
        "telegra_urls": [],
        "offline_urls": [],
        "hdhive_urls": [],
        "http_other_urls": [],
        "http_other_ctx": {},
        "wp_path_id": None,
        "hint_text": None,
        "hint_text_raw": None,
        "tmdb_id": None,
        "season": None,
    }

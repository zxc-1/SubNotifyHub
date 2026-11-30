from __future__ import annotations

import pytest

from douban_hotlist.models import HotlistItem


@pytest.mark.parametrize(
    ("year", "media_type", "rules", "meta", "expected"),
    [
        (2012, None, {"year_min": 2020, "tag_black": ["综艺"]}, {}, "reject"),
        (2012, None, {"year_min": 2020, "tag_black": ["综艺"], "strict_meta": False}, {}, "reject"),
        (2026, "movie", {"year_min": 2020, "media": "movie"}, {}, "match"),
        (2026, "tv", {"year_min": 2020, "media": "movie", "tag_white": ["动作"]}, {}, "reject"),
        (2026, "movie", {"tag_black": ["综艺"]}, {}, "defer"),
        (2026, "movie", {"tag_black": ["综艺"], "strict_meta": False}, {}, "match"),
        (2026, "movie", {"tag_black": ["综艺"]}, {"tags": [], "known_fields": ["tags"]}, "match"),
        (2026, "movie", {"tag_white": ["动作"]}, {"tags": [], "known_fields": ["tags"]}, "reject"),
        (None, None, {"block_unrated": True}, {}, "match"),
    ],
)
def test_combined_rule_decision(year, media_type, rules, meta, expected):
    from douban_hotlist.evaluation import evaluate_rules

    item = HotlistItem("1", "Example", "", year=year, media_type=media_type)
    decision = evaluate_rules(item, rules=rules, meta=meta)
    assert decision.status == expected
    if expected == "defer":
        assert decision.missing_fields == {"tags"}
    if year == 2012:
        assert "year_min" in decision.reasons


def test_legacy_meta_wrapper_accepts_confirmed_empty_blacklist_tags():
    from douban_hotlist.rules import should_auto_create_meta

    assert should_auto_create_meta({"tags": [], "known_fields": ["tags"]}, rules={"tag_black": ["综艺"]}) is True


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize(
    ("field", "rule", "passing", "failing", "failure"),
    [
        ("year", {"year_min": 2020}, 2026, 2012, "year_min"),
        ("year", {"year_max": 2026}, 2026, 2027, "year_max"),
        ("media_type_hint", {"media": "movie"}, "movie", "tv", "media"),
        ("tags", {"tag_white": ["剧情"]}, ["剧情"], ["综艺"], "tag_white"),
        ("tags", {"tag_black": ["综艺"]}, ["剧情"], ["综艺"], "tag_black"),
    ],
)
def test_independent_metadata_rules_keep_known_failures_and_unknown_fields(strict, field, rule, passing, failing, failure):
    from douban_hotlist.evaluation import evaluate_rules

    item = HotlistItem("1", "Example", "")
    rules = {**rule, "strict_meta": strict}
    assert evaluate_rules(item, rules=rules, meta={field: passing}).status == "match"
    rejected = evaluate_rules(item, rules=rules, meta={field: failing})
    assert rejected.status == "reject"
    assert failure in rejected.reasons
    unknown = evaluate_rules(item, rules=rules)
    assert unknown.status == ("defer" if strict else "match")
    assert unknown.missing_fields == {field}


def test_list_hints_take_priority_without_mutating_metadata():
    from douban_hotlist.evaluation import evaluate_rules

    item = HotlistItem("1", "Example", "", year=2026, media_type="movie")
    meta = {"year": 2012, "media_type_hint": "tv"}
    assert evaluate_rules(item, rules={"year_min": 2020, "media": "movie"}, meta=meta).status == "match"
    assert meta == {"year": 2012, "media_type_hint": "tv"}


@pytest.mark.parametrize("strict", [True, False])
@pytest.mark.parametrize("rules", [{"kw_black": ["Example"]}, {"kw_white": ["Other"]}, {"auto_top_n": 1}, {"min_rating": 8}])
def test_item_failure_wins_over_unknown_metadata(strict, rules):
    from douban_hotlist.evaluation import evaluate_rules

    item = HotlistItem("1", "Example", "", rank=2, rating=7)
    decision = evaluate_rules(item, rules={**rules, "tag_white": ["剧情"], "strict_meta": strict})
    assert decision.status == "reject"
    assert decision.missing_fields == {"tags"}


@pytest.mark.parametrize("rating,block,expected", [(0, False, "reject"), (None, False, "match"), (None, True, "reject"), (8, True, "match")])
def test_min_rating_preserves_unrated_policy(rating, block, expected):
    from douban_hotlist.evaluation import evaluate_rules

    assert evaluate_rules(HotlistItem("1", "Example", "", rating=rating), rules={"min_rating": 8, "block_unrated": block}).status == expected


@pytest.mark.parametrize("rating", [{"value": 0}, {"score": 7.5}])
def test_nested_list_rating_reaches_the_rating_gate(rating):
    from douban_hotlist.evaluation import evaluate_rules
    from douban_hotlist.parser import parse_hotlist_api_items

    result = parse_hotlist_api_items(list_key="movie_hot", list_url="", data={"items": [{"id": "1", "title": "Example", "rating": rating}]})
    assert result.items[0].rating == next(iter(rating.values()))
    assert evaluate_rules(result.items[0], rules={"min_rating": 8}).status == "reject"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "year,media,rules,expected",
    [(2012, None, {"year_min": 2020, "tag_white": ["剧情"]}, "reject"), (2026, "movie", {"year_min": 2020, "media": "movie"}, "match")],
)
async def test_item_evaluation_uses_available_list_fields_without_detail(monkeypatch, year, media, rules, expected):
    from douban_hotlist import evaluation, resolver_context_ops

    async def forbidden(subject_id):
        raise AssertionError("unnecessary subject request")

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", forbidden)
    decision, meta = await evaluation.evaluate_item(HotlistItem("1", "Example", "", year=year, media_type=media), rules=rules)
    assert decision.status == expected
    assert meta == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("strict", [True, False])
async def test_item_evaluation_fetches_only_missing_fields_and_rejects_known_mismatch(monkeypatch, strict):
    from douban_hotlist import evaluation, resolver_context_ops
    from tests.unit.test_hotlist_matching_reliability import MemoryStore

    store = MemoryStore()
    store.values["hotlist:meta:1"] = {"year": 2026, "known_fields": ["year"]}
    requests = []

    async def html(subject_id):
        requests.append(subject_id)
        return '<div id="info"><span property="v:genre">综艺</span></div>'

    monkeypatch.setattr(resolver_context_ops, "get_kv_store_async", lambda: store)
    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    decision, meta = await evaluation.evaluate_item(
        HotlistItem("1", "Example", "", year=2026, media_type="movie"),
        rules={"year_min": 2020, "tag_black": ["综艺"], "strict_meta": strict},
    )
    assert decision.status == "reject"
    assert "tag_black" in decision.reasons
    assert meta["tags"] == ["综艺"]
    assert requests == ["1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("strict", [True, False])
async def test_fetch_failure_keeps_missing_fields_and_explicit_leniency(monkeypatch, strict):
    from douban_hotlist import evaluation, resolver_context_ops
    from douban_hotlist.request_control import DoubanFetchError
    from tests.unit.test_hotlist_matching_reliability import MemoryStore

    async def html(subject_id):
        raise DoubanFetchError("challenge")

    monkeypatch.setattr(resolver_context_ops, "get_kv_store_async", lambda: MemoryStore())
    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    decision, meta = await evaluation.evaluate_item(HotlistItem("1", "Example", ""), rules={"tag_black": ["综艺"], "strict_meta": strict})
    assert decision.status == ("defer" if strict else "match")
    assert decision.missing_fields == {"tags"}
    assert any("challenge" in reason for reason in decision.reasons)
    assert meta == {}


@pytest.mark.asyncio
async def test_item_evaluation_propagates_cancellation(monkeypatch):
    import asyncio

    from douban_hotlist import evaluation, resolver_context_ops
    from tests.unit.test_hotlist_matching_reliability import MemoryStore

    async def html(subject_id):
        raise asyncio.CancelledError()

    monkeypatch.setattr(resolver_context_ops, "get_kv_store_async", lambda: MemoryStore())
    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    with pytest.raises(asyncio.CancelledError):
        await evaluation.evaluate_item(HotlistItem("1", "Example", ""), rules={"year_min": 2020})

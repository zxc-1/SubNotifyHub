from __future__ import annotations

from pathlib import Path

import pytest

from crawler import config as crawler_config

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SUBSCRIPTION_LOOP_PATH = PROJECT_ROOT / "crawler" / "subscriptions" / "loop.py"


def test_normalize_subscription_rule_converts_legacy_fields_to_canonical_shape() -> None:
    normalized = crawler_config.normalize_subscription_rule(
        {
            "source": "x1080",
            "section": "精品",
            "keywords": "字幕组",
        },
        default_source="sehuatang",
    )

    assert normalized == {
        "sources": ["x1080x"],
        "sections_by_source": {"x1080x": ["精品"]},
        "keywords": ["字幕组"],
    }


def test_subscription_rule_call_sites_delegate_to_canonical_helper() -> None:
    loop_source = SUBSCRIPTION_LOOP_PATH.read_text(encoding="utf-8")

    assert "normalize_subscription_rule(" in loop_source


def test_subscription_scan_loop_no_longer_reimplements_legacy_source_section_fallback() -> None:
    loop_source = SUBSCRIPTION_LOOP_PATH.read_text(encoding="utf-8")

    assert 'legacy_source = str(_rule_get(rule, "source") or "").strip()' not in loop_source
    assert 'legacy_section = str(_rule_get(rule, "section") or "").strip() or None' not in loop_source


def test_apply_rule_filters_accepts_uppercase_rule_sub_type() -> None:
    from crawler.subscriptions.loop import apply_rule_filters

    prepared = apply_rule_filters(
        {
            "id": "sub-1",
            "sub_type": "RULE",
            "rule": {"source": "x1080", "section": "精品", "keywords": "字幕组"},
            "deliver_to": "115",
            "save_path": "/downloads",
        },
        scan_id="scan-1",
    )

    assert prepared is not None
    assert prepared["sub_id"] == "sub-1"


@pytest.mark.asyncio
async def test_list_enabled_rule_subscriptions_uses_trimmed_case_insensitive_rule_filter() -> None:
    from crawler.subscriptions.store import list_enabled_rule_subscriptions

    captured: dict[str, str] = {}

    class Pool:
        async def fetchall(self, sql: str):
            captured["sql"] = sql
            if "lower(trim(s.sub_type))='rule'" in sql.replace(" ", "").lower():
                return [{"id": "sub-1", "sub_type": " Rule "}]
            return []

    rows = await list_enabled_rule_subscriptions(Pool())

    assert rows == [{"id": "sub-1", "sub_type": " Rule "}]
    assert "lower(trim(s.sub_type))" in captured["sql"].lower()


@pytest.mark.asyncio
async def test_scheduler_subscription_sections_uses_trimmed_case_insensitive_rule_filter() -> None:
    from crawler.scheduler.planner import _subscription_sections

    captured: dict[str, str] = {}

    class Pool:
        async def fetchall(self, sql: str, source: str):
            captured["sql"] = sql
            assert source == "x1080x"
            if "lower(trim(sub_type))='rule'" in sql.replace(" ", "").lower():
                return [{"section": "精品"}]
            return []

    sections = await _subscription_sections(Pool(), source="x1080x")

    assert sections == ["精品"]
    assert "lower(trim(sub_type))" in captured["sql"].lower()


@pytest.mark.asyncio
async def test_scheduler_subscription_sections_supports_canonical_rule_shape() -> None:
    from crawler.scheduler.planner import _subscription_sections

    captured: dict[str, str] = {}

    class Pool:
        async def fetchall(self, sql: str, source: str):
            captured["sql"] = sql
            assert source == "x1080x"
            if "sections_by_source" in sql and "sources" in sql:
                return [{"section": "精品"}]
            return []

    sections = await _subscription_sections(Pool(), source="x1080x")

    assert sections == ["精品"]
    assert "sections_by_source" in captured["sql"]
    assert "sources" in captured["sql"]


@pytest.mark.asyncio
async def test_create_subscription_normalizes_rule_sub_type_before_insert() -> None:
    from crawler.subscriptions.store import create_subscription

    captured: dict[str, object] = {}

    class Pool:
        async def fetchone(self, sql: str, *args: object):
            captured["sub_type"] = args[3]
            return {"id": "sub-1"}

        async def execute(self, sql: str, *args: object):
            captured["state_subscription_id"] = args[0]

    sub_id = await create_subscription(
        Pool(),
        user_key="u1",
        name="n1",
        sub_type=" Rule ",
        deliver_to="115",
        save_path="/downloads",
    )

    assert sub_id == "sub-1"
    assert captured["sub_type"] == "rule"


@pytest.mark.asyncio
async def test_create_subscription_parses_string_false_notify_enabled() -> None:
    from crawler.subscriptions.store import create_subscription

    captured: dict[str, object] = {}

    class Pool:
        async def fetchone(self, sql: str, *args: object):
            captured["notify_enabled"] = args[8]
            return {"id": "sub-1"}

        async def execute(self, sql: str, *args: object):
            return None

    await create_subscription(
        Pool(),
        user_key="u1",
        name="n1",
        sub_type="rule",
        deliver_to="115",
        save_path="/downloads",
        notify_enabled="false",  # type: ignore[arg-type]
    )

    assert captured["notify_enabled"] is False


@pytest.mark.asyncio
async def test_update_subscription_parses_string_false_bool_fields() -> None:
    from crawler.subscriptions.store import update_subscription

    captured: dict[str, object] = {}

    class Pool:
        async def execute(self, sql: str, *args: object):
            captured["sql"] = sql
            captured["args"] = args

    await update_subscription(
        Pool(),
        sub_id="sub-1",
        notify_enabled="false",  # type: ignore[arg-type]
        enabled="false",  # type: ignore[arg-type]
    )

    assert "notify_enabled" in str(captured["sql"])
    assert "is_enabled" in str(captured["sql"])
    assert captured["args"] == ("sub-1", False, False)


def test_apply_rule_filters_normalizes_delivery_targets_and_save_path_keys() -> None:
    from crawler.subscriptions.loop import apply_rule_filters

    prepared = apply_rule_filters(
        {
            "id": "sub-1",
            "sub_type": "rule",
            "rule": {"source": "x1080", "section": "精品", "keywords": "字幕组"},
            "deliver_to": "CD2",
            "deliver_targets": '["CD2"]',
            "save_path": "",
            "save_paths": '{"CD2":"/UP"}',
        },
        scan_id="scan-1",
    )

    assert prepared is not None
    assert prepared["targets"] == ["cd2"]
    assert prepared["save_paths"] == {"cd2": "/UP"}


def test_apply_rule_filters_parses_string_false_notify_enabled() -> None:
    from crawler.subscriptions.loop import apply_rule_filters

    prepared = apply_rule_filters(
        {
            "id": "sub-1",
            "sub_type": "rule",
            "rule": {"source": "x1080", "section": "精品", "keywords": "字幕组"},
            "deliver_to": "115",
            "save_path": "/downloads",
            "notify_enabled": "false",
        },
        scan_id="scan-1",
    )

    assert prepared is not None
    assert prepared["notify_enabled"] is False

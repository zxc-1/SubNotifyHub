from __future__ import annotations

from pathlib import Path

from crawler import config as crawler_config

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SUBSCRIPTION_HANDLER_PATH = PROJECT_ROOT / "services" / "crawler" / "subscription_handlers.py"
ADMIN_ROUTE_PATH = PROJECT_ROOT / "admin" / "routes_crawler.py"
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
    handler_source = SUBSCRIPTION_HANDLER_PATH.read_text(encoding="utf-8")
    route_source = ADMIN_ROUTE_PATH.read_text(encoding="utf-8")
    loop_source = SUBSCRIPTION_LOOP_PATH.read_text(encoding="utf-8")

    assert "normalize_subscription_rule(" in handler_source
    assert "normalize_subscription_rule(" in route_source
    assert "normalize_subscription_rule(" in loop_source


def test_subscription_scan_loop_no_longer_reimplements_legacy_source_section_fallback() -> None:
    loop_source = SUBSCRIPTION_LOOP_PATH.read_text(encoding="utf-8")

    assert 'legacy_source = str(_rule_get(rule, "source") or "").strip()' not in loop_source
    assert 'legacy_section = str(_rule_get(rule, "section") or "").strip() or None' not in loop_source

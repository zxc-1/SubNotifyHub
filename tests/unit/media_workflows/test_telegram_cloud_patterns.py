import pytest
from pydantic import ValidationError

from integrations.media_workflows.tg_message_parser import parse_tg_messages, parse_tg_resources
from services.media_workflows.config import MediaConfig


def test_custom_cloud_pattern_overrides_one_provider_without_losing_other_links():
    patterns = {"pan115": r"https://115\.com/s/allowed[a-z]+"}
    lines = (
        ("Film 2024", ()),
        ("https://115.com/s/denied 提取码: zzzz", ()),
        ("https://115.com/s/allowedone 提取码: abcd", ()),
        ("https://pan.quark.cn/s/other", ()),
    )
    rows = parse_tg_resources(lines, cloud_patterns=patterns)
    assert [(row["url"], row["password"]) for row in rows] == [("https://115.com/s/allowedone", "abcd"), ("https://pan.quark.cn/s/other", None)]
    assert all(row["title"] == "Film 2024" for row in rows)


def test_public_html_consumes_patterns_and_preserves_hidden_titles():
    html = (
        '<div class="tgme_widget_message" data-post="sample/1"><div class="tgme_widget_message_text">'
        '<a href="https://115.com/s/blocked">Film A</a><br><a href="https://115.com/s/yes">Film B</a> 提取码: code</div></div>'
    )
    rows = parse_tg_messages(html, "sample", cloud_patterns={"pan115": r"https://115\.com/s/yes"})
    assert rows[0]["resources"] == [{"url": "https://115.com/s/yes", "title": "Film B", "password": "code"}]


def test_cloud_pattern_config_roundtrip_and_invalid_regex():
    cfg = MediaConfig.model_validate({"search": {"tg": {"cloud_patterns": {"pan115": r"https://115\.com/s/yes"}}}})
    assert MediaConfig.model_validate_json(cfg.model_dump_json()).search.tg.cloud_patterns == cfg.search.tg.cloud_patterns
    with pytest.raises(ValidationError):
        MediaConfig.model_validate({"search": {"tg": {"cloud_patterns": {"pan115": "["}}}})

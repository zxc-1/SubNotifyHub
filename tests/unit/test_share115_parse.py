from integrations.cloud115.extract import extract_cloud115_offline_urls
from integrations.share115 import parse_share_url
from tg_bot.common.parser import parse_incoming_text


def test_parse_share_url_rejects_path_substring_false_positive() -> None:
    # 115.com appears in *path* of another host -> must be rejected
    sc, rc = parse_share_url("https://example.com/115.com/s/abcd?password=1234")
    assert sc is None
    assert rc is None


def test_parse_share_url_rejects_evil115_domain_suffix() -> None:
    # "evil115.com" endswith "115.com" but is NOT a valid 115 host.
    sc, rc = parse_share_url("https://evil115.com/s/abcd?password=1234")
    assert sc is None
    assert rc is None


def test_parser_does_not_treat_evil115_as_share_link() -> None:
    parsed = parse_incoming_text("https://evil115.com/s/abcd?password=1234")
    assert parsed.get("kind") == "url_sets"
    assert (parsed.get("share_urls") or []) == []


def test_parse_share_url_ignores_title_fragments() -> None:
    # Fragments are often used to carry a title, not password.
    sc, rc = parse_share_url("https://115.com/s/abcd#%20Title.2025.S01")
    assert sc == "abcd"
    assert rc in (None, "")


def test_parse_share_url_accepts_fragment_password() -> None:
    sc, rc = parse_share_url("https://115.com/s/abcd#y909")
    assert sc == "abcd"
    assert rc == "y909"


def test_parser_can_attach_code_when_fragment_is_title() -> None:
    # Previously, a title fragment could be mis-parsed as password and block the auto-attach heuristic.
    parsed = parse_incoming_text("https://115.com/s/abcd#%20Title 提取码：y909")
    assert parsed.get("kind") == "url_sets"
    share_urls = parsed.get("share_urls") or []
    assert any("https://115.com/s/abcd?password=y909" in u for u in share_urls)


def test_parser_can_attach_longer_passwords_up_to_16() -> None:
    parsed = parse_incoming_text("https://115.com/s/abcd 提取码：abc123def456gh78")
    share_urls = parsed.get("share_urls") or []
    assert any("password=abc123def456gh78" in u for u in share_urls)


def test_parser_does_not_treat_plain_code_word_as_password_hint() -> None:
    samples = [
        "https://115.com/s/abcd Code Geass S01",
        "https://115.com/s/abcd source code abc123",
    ]

    for text in samples:
        parsed = parse_incoming_text(text)
        assert (parsed.get("share_urls") or []) == ["https://115.com/s/abcd"], text


def test_parser_strips_fullwidth_colon_from_share_url() -> None:
    parsed = parse_incoming_text("https://115.com/s/abcd?password=y909：")
    share_urls = parsed.get("share_urls") or []
    assert any(u.endswith("?password=y909") for u in share_urls)


def test_share_locator_does_not_match_inside_other_url_with_dash() -> None:
    # Ensure scheme-less locator does not start matching from inside another URL path.
    parsed = parse_incoming_text("https://example.com/a-115.com/s/abcd?password=1234")
    assert (parsed.get("share_urls") or []) == []


def test_token_share_does_not_trigger_on_app_substring_noise() -> None:
    # "happiness" contains "app" as substring; should NOT unlock token parsing.
    parsed = parse_incoming_text("happiness swabcdefg-8888")
    assert (parsed.get("share_urls") or []) == []


def test_offline_extractor_excludes_anxia_share_links() -> None:
    # anxia.com share links should NOT be treated as offline URLs
    off = extract_cloud115_offline_urls("https://anxia.com/s/abcd?password=y909")
    assert off == []


def test_parse_share_url_ignores_trailing_bracketed_title() -> None:
    sc, rc = parse_share_url("https://115.com/s/abcd?password=y909 [字幕组]")

    assert sc == "abcd"
    assert rc == "y909"


def test_parse_share_url_accepts_bare_domain_links() -> None:
    # Users often paste without scheme: "115.com/s/<code>?password=..."
    sc, rc = parse_share_url("115.com/s/abcd?password=y909")
    assert sc == "abcd"
    assert rc == "y909"


def test_offline_extractor_excludes_bare_domain_share_links() -> None:
    # Bare-domain share links must be excluded from offline extraction too.
    off = extract_cloud115_offline_urls("115.com/s/abcd?password=y909")
    assert off == []


def test_parse_incoming_text_url_sets_keep_full_phase_b_shape() -> None:
    legacy = parse_incoming_text("/bind 24680 https://115.com/s/demo?password=abcd")

    assert set(legacy) == {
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


def test_resolve_page_share_urls_pairs_multiline_passwords_like_parser_entry() -> None:
    from tg_bot.common import parser_share

    text = "\n".join(
        [
            "https://115.com/s/sw1111111",
            "提取码:a111",
            "https://115.com/s/sw2222222",
            "提取码:b222",
        ]
    )

    assert parser_share.resolve_page_share_urls(html=text, plain_text=text) == [
        "https://115.com/s/sw1111111?password=a111",
        "https://115.com/s/sw2222222?password=b222",
    ]


def test_resolve_page_share_urls_unwraps_115_login_redirect_candidates() -> None:
    from tg_bot.common import parser_share

    inner = "https%3A%2F%2F115.com%2Fs%2Fabcd%3Fpassword%3Dy909"
    wrapped = f"https://hnpassportapi.115.com/app/1.0/web/1.0/login/authToken?goto={inner}"

    assert parser_share.resolve_page_share_urls(html=wrapped, plain_text=wrapped) == ["https://115.com/s/abcd?password=y909"]

from __future__ import annotations

from types import SimpleNamespace

from ports.settings_provider import bind_settings_provider, reset_settings_provider
from tg_bot.features.share import resolve_no_tmdb, share_mh, share_usecase


def test_merge_user_custom_links_dedupes_and_prefers_password_link() -> None:
    links, changed = share_mh._merge_user_custom_links(  # type: ignore[attr-defined]
        [
            "https://115.com/s/abcd",
            "https://115.com/s/abcd?password=old1",
            "https://115.com/s/efgh",
        ],
        "https://115.com/s/abcd?password=new2",
    )

    assert changed is True
    assert "https://115.com/s/efgh" in links
    assert any("abcd" in link and "new2" in link for link in links)
    assert len([link for link in links if "abcd" in link]) == 1


def test_merge_selected_seasons_treats_string_false_season_filter_as_disabled() -> None:
    params = {"media_type": "tv", "selected_seasons": [1]}
    token = bind_settings_provider(lambda: SimpleNamespace(ENABLE_SEASON_FILTER="false"))
    try:
        changed = share_mh._merge_selected_seasons(params, {}, season=2, media_type="tv")  # type: ignore[attr-defined]
    finally:
        reset_settings_provider(token)

    assert changed is False
    assert params == {"media_type": "tv", "selected_seasons": [1]}


def test_build_subscription_action_line_reflects_execute_result() -> None:
    assert share_usecase._build_subscription_action_line("ok_no_change") == "📌 订阅已存在，自选链接已收录（无需更新）"  # type: ignore[attr-defined]
    assert "立即执行失败" in share_usecase._build_subscription_action_line("ok_updated_but_execute_failed:boom")  # type: ignore[attr-defined]


def test_message_for_resolution_reason_formats_known_and_dynamic_cases() -> None:
    bad_code = resolve_no_tmdb._message_for_resolution_reason("share115_bad_code", {})  # type: ignore[attr-defined]
    no_candidates = resolve_no_tmdb._message_for_resolution_reason(  # type: ignore[attr-defined]
        "no_candidates",
        {"filename": "Dune.2024.mkv", "title": "Dune 2", "year": 2024},
    )

    assert "提取码/访问码可能不正确" in bad_code
    assert "Dune.2024.mkv" in no_candidates
    assert "Dune 2 (2024)" in no_candidates

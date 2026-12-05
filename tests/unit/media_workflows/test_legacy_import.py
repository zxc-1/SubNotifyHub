from datetime import UTC, datetime

import pytest


def test_imported_subscription_is_always_paused_and_preserves_explicit_seasons():
    from services.media_workflows.library.legacy_import import normalize_import_subscription

    result = normalize_import_subscription(
        {
            "id": "old-1",
            "media_type": "tv",
            "tmdb_id": 1396,
            "title": "Example",
            "custom_name": "My show",
            "selected_seasons": [1, 0],
            "season_ranges": {"1": {"min_episode": 3, "max_episode": 6, "exclude_episodes": [5]}},
            "cloud_account_id": "old-account",
            "root_id": "100",
            "enabled": True,
            "video_extensions": ["MKV"],
            "min_file_size_gb": "0.1",
            "max_file_size_gb": "0.2",
            "search_keywords": "foo, bar",
            "search_sources": ["tg", "hdhive", "nullbr", "pansou"],
        },
        {"old-account": "binding-1"},
    )
    assert result["lifecycle"] == "paused"
    assert result["selection"]["seasons"] == [0, 1]
    assert result["selection"]["episode_ranges"]["1"]["exclude_episodes"] == [5]
    assert result["display_name"] == "My show" and result["title"] == "Example"
    assert result["policy"]["file_filter"] == {"extensions": [".mkv"], "min_bytes": 107374183, "max_bytes": 214748364}
    assert result["policy"]["search_sources"] == ["tg_public", "tg_private", "re0", "pansou"]
    assert result["policy"]["search_keywords"] == ["foo", "bar"]
    assert any(item["code"] == "SOURCE_REMOVED" for item in result["warnings"])


def test_legacy_cron_reports_actual_utc_instants_and_exhaustion():
    from services.media_workflows.library.legacy_import import compare_legacy_cron

    start = int(datetime(2026, 11, 1, tzinfo=UTC).timestamp() * 1000)
    equivalent = compare_legacy_cron("0 1 1 11 * 15 2026", "America/New_York", start_ms=start)
    assert equivalent["equivalent"] and equivalent["exhausted"]
    assert equivalent["original_utc"] == ["2026-11-01T05:00:15.000Z", "2026-11-01T06:00:15.000Z"]
    assert equivalent["native_utc"] == equivalent["original_utc"]
    assert compare_legacy_cron("0 1 * * *", None, start_ms=start)["reason"] == "LEGACY_TIMEZONE_REQUIRED"


@pytest.mark.parametrize(("expression", "seconds"), [("0 1 * * *", "00"), ("0 1 * * * 15", "15"), ("0 1 * * * 15 2026-2027", "15")])
def test_recurring_legacy_cron_reports_five_matching_utc_instants_across_dst(expression, seconds):
    from services.media_workflows.library.legacy_import import compare_legacy_cron

    start = int(datetime(2026, 10, 30, tzinfo=UTC).timestamp() * 1000)
    report = compare_legacy_cron(expression, "America/New_York", start_ms=start)
    expected = [
        f"2026-10-30T05:00:{seconds}.000Z",
        f"2026-10-31T05:00:{seconds}.000Z",
        f"2026-11-01T05:00:{seconds}.000Z",
        f"2026-11-01T06:00:{seconds}.000Z",
        f"2026-11-02T06:00:{seconds}.000Z",
    ]
    assert report["original_utc"] == report["native_utc"] == expected
    assert report["equivalent"] and not report["exhausted"] and report["reason"] is None


def test_report_recovers_silently_ignored_legacy_source_shapes_and_overridden_specials():
    from services.media_workflows.library.legacy_import import normalize_import_subscription
    from services.media_workflows.library.legacy_import_report import definition_reports

    original = {
        "id": "old",
        "media_type": "tv",
        "tmdb_id": 1,
        "title": "Name",
        "cloud_account_id": "old",
        "root_id": "1",
        "selected_seasons": [1],
        "include_specials": True,
        "search_sources": 1,
    }
    converted = normalize_import_subscription(original, {"old": "local"})
    assert converted["policy"]["search_sources"] == [] and not converted["selection"]["include_specials"]
    row = {"kind": "subscription", "external_id": "old", "data": converted}
    (entry,) = definition_reports({"rows": [row], "warnings": []}, {"subscriptions": [original]})
    report = entry["field_report"]
    assert report["search_sources"]["status"] == "requires_review" and report["search_sources"]["value"] == []
    assert report["include_specials"]["status"] == "not_applicable" and report["include_specials"]["value"] is False


def test_import_reports_unrecognized_technical_exclusions_without_using_them_as_title_keywords():
    from services.media_workflows.library.legacy_import import normalize_import_subscription
    from services.media_workflows.library.legacy_import_report import definition_reports

    original = {
        "id": "old",
        "media_type": "tv",
        "tmdb_id": 1,
        "title": "Name",
        "cloud_account_id": "old",
        "root_id": "1",
        "excluded_keywords": ["Trailer"],
        "exclude_hdr": ["4k", "HDR10+", {"labels": ["DV"]}],
        "exclude_codecs": {"labels": ["AVC"]},
        "quality_priority": {"nested": {"exclude_resolutions": ["720p"]}},
    }
    converted = normalize_import_subscription(original, {"old": "local"})
    assert converted["policy"]["quality"]["excluded_keywords"] == ["Trailer", "HDR10+"]
    (entry,) = definition_reports({"rows": [{"kind": "subscription", "external_id": "old", "data": converted}], "warnings": []}, {"subscriptions": [original]})
    fields = entry["field_report"]
    assert fields["exclude_hdr"] == {
        "status": "requires_review",
        "target": "policy.quality.excluded_keywords",
        "value": ["HDR10+"],
        "code": "LEGACY_QUALITY_EXCLUSION_REQUIRES_REVIEW",
    }
    assert fields["exclude_codecs"]["status"] == "requires_review" and fields["exclude_codecs"]["value"] == []
    assert fields["quality_priority"]["status"] == "requires_review"


@pytest.mark.parametrize("preference", ["auto", "", None])
def test_known_legacy_quality_preferences_preserve_unrestricted_resolution_and_report_language(preference):
    from services.media_workflows.library.legacy_import import normalize_import_subscription
    from services.media_workflows.library.legacy_import_report import definition_reports

    original = {
        "id": "old",
        "media_type": "tv",
        "tmdb_id": 1,
        "title": "Name",
        "cloud_account_id": "old",
        "root_id": "1",
        "quality_preference": preference,
        "language_preference": "zh",
        "exclude_resolutions": ["720p", "480p"],
        "quality_priority": {"hdr": ["DV", "HDR10"], "codec": ["H265", "H264"]},
    }
    converted = normalize_import_subscription(original, {"old": "local"})
    assert converted["policy"]["quality"]["min_resolution"] is None
    assert converted["policy"]["quality"]["excluded_keywords"] == ["720p", "480p"]
    (entry,) = definition_reports({"rows": [{"kind": "subscription", "external_id": "old", "data": converted}], "warnings": []}, {"subscriptions": [original]})
    fields = entry["field_report"]
    assert fields["quality_preference"] == {"status": "converted", "target": "policy.quality.min_resolution", "value": None, "original": preference}
    assert fields["language_preference"] == {
        "status": "not_applicable",
        "target": None,
        "original": "zh",
        "code": "LEGACY_LANGUAGE_PREFERENCE_UNUSED",
    }
    assert fields["quality_priority"]["status"] == "converted"
    assert fields["quality_priority"]["value"]["legacy_scoring"]["hdr_priority"] == ["DV", "HDR10"]
    assert converted["lifecycle"] == "paused"


@pytest.mark.parametrize("preference", ["1080p", "best", 1080, {"quality": "auto"}])
def test_unmapped_legacy_quality_preferences_require_an_explicit_mapping(preference):
    from domain.media_workflows.errors import MediaWorkflowError
    from services.media_workflows.library.legacy_import import normalize_import_subscription

    original = {"id": "old", "media_type": "movie", "tmdb_id": 1, "title": "Name", "cloud_account_id": "old", "root_id": "1", "quality_preference": preference}
    with pytest.raises(MediaWorkflowError) as error:
        normalize_import_subscription(original, {"old": "local"})
    assert error.value.code == "LEGACY_QUALITY_PREFERENCE_REQUIRES_REVIEW"

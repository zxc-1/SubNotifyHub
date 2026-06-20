from __future__ import annotations

from application.usecases.share_resolver.episode_dedup import get_dedup_summary


def test_dedup_summary_treats_invalid_file_size_as_zero() -> None:
    files = [
        {"name": "Show.S01E01.1080p.mkv", "size": "not-a-size"},
        {"name": "Show.S01E02.720p.mkv", "size": 200},
    ]

    summary = get_dedup_summary(files, season_hint=1, expected_episode_count=2)

    assert summary["dedup_result"]["best_files"][1]["size"] == 0
    assert any(item["name"] == "Show.S01E01.1080p.mkv" and item["size"] == 0 for item in summary["quality_analysis"])


def test_dedup_summary_treats_invalid_expected_episode_count_as_missing() -> None:
    files = [
        {"name": "Show.S01E01.1080p.mkv", "size": 100},
        {"name": "Show.S01E01.720p.mkv", "size": 50},
    ]

    summary = get_dedup_summary(files, season_hint=1, expected_episode_count="bad-count")  # type: ignore[arg-type]

    assert summary["coverage_info"] is None
    assert summary["maintain_confidence"] is True

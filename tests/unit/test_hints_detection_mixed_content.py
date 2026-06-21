from application.usecases.share_resolver.hints.hints_detection import _detect_mixed_content


def test_tv_episode_quality_markers_do_not_make_tv_only_share_mixed() -> None:
    result = _detect_mixed_content(
        [
            "Show.S01E01.1080p.WEBRip.mkv",
            "Show.S01E02.1080p.BluRay.mkv",
        ]
    )

    assert result["has_tv_markers"] is True
    assert result["has_movie_markers"] is False
    assert result["is_mixed"] is False

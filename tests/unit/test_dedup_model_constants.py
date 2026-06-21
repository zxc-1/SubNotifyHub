from services.dedup.models.constants import is_video_file


def test_is_video_file_returns_false_for_none() -> None:
    assert is_video_file(None) is False


def test_is_video_file_accepts_bdmv_like_runtime_scanner() -> None:
    assert is_video_file("Movie.BDMV") is True

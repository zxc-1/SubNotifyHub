from core.media_paths import resolve_media_dir


def test_resolve_media_dir_preserves_windows_parent_for_file_path() -> None:
    media_dir = resolve_media_dir(r"C:\Media\AV\HEYZO-3700\HEYZO-3700.strm")

    assert media_dir is not None
    assert str(media_dir).replace("\\", "/") == "C:/Media/AV/HEYZO-3700"

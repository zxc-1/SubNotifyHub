from core.media_identity import build_media_sig, extract_code, normalize_path


def test_normalize_path_slashes():
    assert normalize_path(r"C:\\Media\\TV\\Show\\S01E02.mkv") == "C:/Media/TV/Show/S01E02.mkv"
    assert normalize_path("/a//b///c/") == "/a/b/c"


def test_extract_code_fc2_variants():
    assert extract_code("/data/FC2-PPV-1234567/abc.mkv") == "FC2-1234567"
    assert extract_code("FC2 1234567") == "FC2-1234567"


def test_build_media_sig_episode_series_strategy():
    sig = build_media_sig(
        item_id="e1",
        item_path="/TV/Show/Season 1/S01E02.mkv",
        library_id="lib1",
        item_type="Episode",
        series_id="S123",
        season_number="1",
        episode_number="2",
        episode_strategy="series",
    )
    assert sig == "lib:lib1|series:S123|S01E02"


def test_build_media_sig_episode_path_strategy():
    sig = build_media_sig(
        item_id="e1",
        item_path="/TV/Show/Season 1/S01E02.mkv",
        library_id="lib1",
        item_type="Episode",
        series_id="S123",
        season_number="1",
        episode_number="2",
        episode_strategy="path",
    )
    assert sig == "lib:lib1|path:/TV/Show/Season 1/S01E02.mkv"

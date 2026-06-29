from __future__ import annotations

from services.dedup.services.strm_resolver import StrmResolver


def test_strm_resolver_maps_playback_url_to_strm_path_and_poster(tmp_path) -> None:
    playback_url = "https://mh.dalax.de/shareVideoPlayUrl?fileId=1&fileName=Movie.mp4"
    media_dir = tmp_path / "shareEmby" / "电影" / "Movie (2021) [tmdbid=1]"
    media_dir.mkdir(parents=True)
    strm_path = media_dir / "Movie.2021.mp4.strm"
    strm_path.write_text(playback_url, encoding="utf-8")
    poster_path = media_dir / "Movie-poster.jpg"
    poster_path.write_bytes(b"poster")

    resolver = StrmResolver(roots=[tmp_path], ttl_seconds=60)

    match = resolver.resolve(playback_url)

    assert match is not None
    assert match.strm_path == str(strm_path)
    assert match.poster_path == str(poster_path)


def test_strm_resolver_matches_query_parameters_without_requiring_same_order(tmp_path) -> None:
    strm_url = "https://mh.dalax.de/shareVideoPlayUrl?shareCode=abc&fileId=1&fileName=Movie.mp4"
    lookup_url = "https://mh.dalax.de/shareVideoPlayUrl?fileName=Movie.mp4&fileId=1&shareCode=abc"
    media_dir = tmp_path / "shareEmby" / "电影" / "Movie (2021) [tmdbid=1]"
    media_dir.mkdir(parents=True)
    strm_path = media_dir / "Movie.2021.mp4.strm"
    strm_path.write_text(strm_url, encoding="utf-8")

    resolver = StrmResolver(roots=[tmp_path], ttl_seconds=60)

    match = resolver.resolve(lookup_url)

    assert match is not None
    assert match.strm_path == str(strm_path)


def test_strm_resolver_falls_back_to_title_year_when_quality_tags_differ(tmp_path) -> None:
    playback_url = "https://mh.dalax.de/shareVideoPlayUrl?fileName=%E5%A4%A7%E9%97%B9%E5%A4%A9%E5%AE%AB%20%281961%29%20-%204k.mkv"
    media_dir = tmp_path / "shareEmby" / "动画" / "动画电影" / "大闹天宫 (1961) [tmdbid=47759]"
    media_dir.mkdir(parents=True)
    strm_path = media_dir / "大闹天宫.1961.2160p.mkv.strm"
    strm_path.write_text(playback_url, encoding="utf-8")
    poster_path = media_dir / "poster.jpg"
    poster_path.write_bytes(b"poster")

    resolver = StrmResolver(roots=[tmp_path], ttl_seconds=60)

    match = resolver.resolve(playback_url)

    assert match is not None
    assert match.strm_path == str(strm_path)
    assert match.poster_path == str(poster_path)


def test_strm_resolver_falls_back_to_chinese_title_year_when_release_name_has_english_alias(tmp_path) -> None:
    playback_url = "https://mh.dalax.de/shareVideoPlayUrl?fileName=%E6%B7%B1%E6%B5%B7.Deep.Sea.2023.2160p.60FPS.WEB-DL.H265.AAC-GPTHD.mp4"
    media_dir = tmp_path / "shareEmby" / "动画" / "动画电影" / "深海 (2023) [tmdbid=667717]"
    media_dir.mkdir(parents=True)
    strm_path = media_dir / "深海.2023.2160p.H265.AAC.mp4.strm"
    strm_path.write_text(playback_url, encoding="utf-8")
    poster_path = media_dir / "深海.2023.2160p.H265.AAC.mp4-poster.jpg"
    poster_path.write_bytes(b"poster")

    resolver = StrmResolver(roots=[tmp_path], ttl_seconds=60)

    match = resolver.resolve(playback_url)

    assert match is not None
    assert match.strm_path == str(strm_path)
    assert match.poster_path == str(poster_path)


def test_strm_resolver_handles_year_prefix_before_chinese_title(tmp_path) -> None:
    playback_url = "https://mh.dalax.de/shareVideoPlayUrl?fileName=%E3%80%901999%E3%80%91%E5%AE%9D%E8%8E%B2%E7%81%AF%20Lotus%20Lantern.mkv"
    media_dir = tmp_path / "shareEmby" / "动画" / "动画电影" / "宝莲灯 (1999) [tmdbid=331253]"
    media_dir.mkdir(parents=True)
    strm_path = media_dir / "宝莲灯.1999.mkv.strm"
    strm_path.write_text(playback_url, encoding="utf-8")
    poster_path = media_dir / "poster.jpg"
    poster_path.write_bytes(b"poster")

    resolver = StrmResolver(roots=[tmp_path], ttl_seconds=60)

    match = resolver.resolve(playback_url)

    assert match is not None
    assert match.strm_path == str(strm_path)
    assert match.poster_path == str(poster_path)

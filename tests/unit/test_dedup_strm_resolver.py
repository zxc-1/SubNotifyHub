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


def test_native_resolver_matches_only_the_exact_artifact_without_caching_token(tmp_path):
    file = tmp_path / "Film.strm"
    file.write_text("https://player.test/media/play/artifact_one?grant=private-A&token=private-B")
    resolver = StrmResolver(roots=[tmp_path])
    got = resolver.resolve("https://player.test/media/play/artifact_one?token=private-C")
    assert got and got.strm_path == str(file)
    assert resolver.resolve("https://player.test/media/play/artifact_unknown?fileName=Film.mkv&fileId=1") is None
    assert "private-" not in repr(resolver._resolve_cache)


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


def test_strm_resolver_caches_resolution_per_playback_url(tmp_path) -> None:
    """同一 playback_url 多次 resolve 必须复用缓存、只计算一次。
    /groups 对 1175 组各调一次 resolve（含索引查找/模糊扫描/海报文件探测），
    两次扫描之间输入不变，不缓存会让每次请求同步重算 ~250ms 并叠加进采集超时。"""
    playback_url = "https://mh.dalax.de/shareVideoPlayUrl?fileId=1&fileName=Movie.mp4"
    media_dir = tmp_path / "shareEmby" / "电影" / "Movie (2021) [tmdbid=1]"
    media_dir.mkdir(parents=True)
    strm_path = media_dir / "Movie.2021.mp4.strm"
    strm_path.write_text(playback_url, encoding="utf-8")

    resolver = StrmResolver(roots=[tmp_path], ttl_seconds=60)

    calls = {"n": 0}
    original = resolver._resolve_uncached

    def _counting(url: str):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        return original(url)

    resolver._resolve_uncached = _counting  # type: ignore[assignment]

    first = resolver.resolve(playback_url)
    second = resolver.resolve(playback_url)

    assert first is not None and second is not None
    assert first.strm_path == str(strm_path)
    assert second.strm_path == first.strm_path
    assert calls["n"] == 1  # 第二次命中缓存，不再重算


def test_strm_resolver_cache_clears_when_index_rebuilds(tmp_path) -> None:
    """索引重建（TTL 过期或首建）时必须清空 URL 缓存，避免返回过期的 strm 匹配。"""
    playback_url = "https://mh.dalax.de/shareVideoPlayUrl?fileId=1&fileName=Movie.mp4"
    media_dir = tmp_path / "shareEmby" / "电影" / "Movie (2021) [tmdbid=1]"
    media_dir.mkdir(parents=True)
    strm_path = media_dir / "Movie.2021.mp4.strm"
    strm_path.write_text(playback_url, encoding="utf-8")

    resolver = StrmResolver(roots=[tmp_path], ttl_seconds=0)  # TTL=0 强制每次重建索引

    first = resolver.resolve(playback_url)
    assert first is not None
    # TTL=0 → 下次 resolve 会重建索引并清空缓存；不应抛异常、结果保持一致
    second = resolver.resolve(playback_url)
    assert second is not None
    assert second.strm_path == first.strm_path


def test_strm_resolver_does_not_collapse_different_episodes_to_one_strm(tmp_path) -> None:
    """整部剧不同集号必须各自 resolve 到自己的 .strm，不得塌缩到同一集。

    真实数据触发点：lookup fileName 是 `行尸走肉 (2010) - S09E02 - 第 2 集.mkv`，strm 是
    `行尸走肉.2010.S09E02.mkv.strm` —— 精确 key 因两侧集号写法不同而不命中，于是回退到
    loose key。若 loose key 把集号丢掉（都归约成 `行尸走肉2010`），整部剧所有集会挂到同一
    loose 桶，_prefer_path_match 取最短路径那集，导致 124 集全部 resolve 到同一个 .strm，
    再被 groups coalesce 合并成 124 文件的假重复组（点清理会删掉不同正片）。"""
    from urllib.parse import quote

    season_dir = tmp_path / "shareEmby" / "欧美剧" / "行尸走肉 (2010) [tmdbid=1402]"
    episodes = {
        "S05E05": season_dir / "Season 05" / "行尸走肉.2010.S05E05.mkv.strm",
        "S08E07": season_dir / "Season 08" / "行尸走肉.2010.S08E07.mkv.strm",
        "S09E02": season_dir / "Season 09" / "行尸走肉.2010.S09E02.mkv.strm",
    }
    for strm_path in episodes.values():
        strm_path.parent.mkdir(parents=True, exist_ok=True)
        strm_path.write_text("placeholder", encoding="utf-8")

    resolver = StrmResolver(roots=[tmp_path], ttl_seconds=60)

    for ep, strm_path in episodes.items():
        # lookup fileName 用 Emby 的显示写法（含「第 N 集」），与 strm 文件名的集号写法不同。
        display_ep = f"行尸走肉 (2010) - {ep} - 第 {int(ep[-2:])} 集.mkv"
        url = f"https://mh.dalax.de/shareVideoPlayUrl?shareCode=swf3mis339i&fileId=1&fileName={quote(display_ep)}"
        match = resolver.resolve(url)
        assert match is not None, f"{ep} 应能解析到 strm"
        assert match.strm_path == str(strm_path), f"{ep} 被错误解析到 {match.strm_path}"


def test_strm_resolver_uses_content_identity_to_distinguish_episode_qualities(tmp_path) -> None:
    """Loose key 相同的普通版/1080p 必须按 .strm 内 fileId 各自返回正确路径。"""
    season_dir = tmp_path / "shareEmby" / "欧美剧" / "小谢尔顿 (2017) [tmdbid=71728]" / "Season 03"
    season_dir.mkdir(parents=True)
    regular_url = "https://mh.example/shareVideoPlayUrl?shareCode=series&fileId=regular&fileName=%E5%B0%8F%E8%B0%A2%E5%B0%94%E9%A1%BF%20%282017%29%20-%20S03E19%20-%20%E7%AC%AC%2019%20%E9%9B%86.mkv"
    hd_url = "https://mh.example/shareVideoPlayUrl?shareCode=series&fileId=hd&fileName=%E5%B0%8F%E8%B0%A2%E5%B0%94%E9%A1%BF%20%282017%29%20-%20S03E19%20-%20%E7%AC%AC%2019%20%E9%9B%86-1080p.mkv"
    regular = season_dir / "小谢尔顿.2017.S03E19.mkv.strm"
    hd = season_dir / "小谢尔顿.2017.S03E19.1080p.mkv.strm"
    regular.write_text(regular_url, encoding="utf-8")
    hd.write_text(hd_url, encoding="utf-8")

    resolver = StrmResolver(roots=[tmp_path], ttl_seconds=60)

    assert resolver.resolve(regular_url).strm_path == str(regular)  # type: ignore[union-attr]
    assert resolver.resolve(hd_url).strm_path == str(hd)  # type: ignore[union-attr]


def test_strm_resolver_content_identity_wins_when_playback_episode_metadata_is_wrong(tmp_path) -> None:
    """playback fileName 集号写错时，仍应按 .strm 内的 shareCode+fileId 反查本地路径。"""
    season_dir = tmp_path / "shareEmby" / "欧美剧" / "9号秘事 (2014) [tmdbid=61746]" / "Season 01"
    season_dir.mkdir(parents=True)
    playback_url = "https://mh.example/shareVideoPlayUrl?shareCode=series&fileId=episode-2&fileName=9%E5%8F%B7%E7%A7%98%E4%BA%8B%20%282014%29%20-%20S00E02%20-%20%E7%AC%AC%202%20%E9%9B%86.mkv"
    strm_path = season_dir / "9号秘事.2014.S01E02.mkv.strm"
    strm_path.write_text(playback_url, encoding="utf-8")

    resolver = StrmResolver(roots=[tmp_path], ttl_seconds=60)

    match = resolver.resolve(playback_url)
    assert match is not None
    assert match.strm_path == str(strm_path)


def test_strm_resolver_finds_series_poster_above_season_directory(tmp_path) -> None:
    series_dir = tmp_path / "shareEmby" / "欧美剧" / "小谢尔顿 (2017) [tmdbid=71728]"
    season_dir = series_dir / "Season 03"
    season_dir.mkdir(parents=True)
    playback_url = "https://mh.example/shareVideoPlayUrl?shareCode=series&fileId=poster&fileName=%E5%B0%8F%E8%B0%A2%E5%B0%94%E9%A1%BF.S03E19.mkv"
    strm_path = season_dir / "小谢尔顿.2017.S03E19.mkv.strm"
    strm_path.write_text(playback_url, encoding="utf-8")
    poster = series_dir / "poster.jpg"
    poster.write_bytes(b"poster")

    resolver = StrmResolver(roots=[tmp_path], ttl_seconds=60)

    match = resolver.resolve(playback_url)
    assert match is not None
    assert match.poster_path == str(poster)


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

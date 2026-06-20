from __future__ import annotations

import asyncio
from pathlib import Path

from domain.models import EmbyItem, LocalMeta, MediaInfo, MediaInfoAudio, NfoMeta, NotificationContent, TmdbMeta
from notifier.mediahelp import format as mediahelp_format
from notifier.mediahelp.models import MediaHelpNotifyPayload
from notifier.service import cover_fetch, emby, enrich_region_lang, local_files
from notifier.telegram import telegram_media
from ports.http_client import HttpResponse


def test_collect_region_candidates_keeps_priority_order() -> None:
    local = LocalMeta(
        title="Example",
        country="Canada",
        language="en",
        library_name="日韩混合库",
        path="/media/华语/Example",
    )
    tmdb = TmdbMeta(
        origin_countries=["KR"],
        production_countries=[{"iso_3166_1": "JP", "name": "Japan"}],
        spoken_languages=["ko"],
        raw={"original_language": "ja"},
    )
    nfo = NfoMeta(country="中国")

    candidates = enrich_region_lang._collect_region_candidates(  # type: ignore[attr-defined]
        local,
        tmdb,
        nfo,
        {"ProductionLocations": ["United States"]},
    )

    assert candidates[:6] == ["中国", "KR", "JP", "Japan", "ko", "ja"]
    assert "Canada" in candidates
    assert "日韩混合库" in candidates
    assert "华语" in candidates


def test_collect_language_candidates_includes_all_major_sources() -> None:
    local = LocalMeta(title="Example", language=None, path="/media/movie.[ENG].mkv")
    tmdb = TmdbMeta(spoken_languages=["Japanese"], raw={"original_language": "ko"})
    mediainfo = MediaInfo(audios=[MediaInfoAudio(language="zh")])

    candidates = enrich_region_lang._collect_language_candidates(  # type: ignore[attr-defined]
        local,
        tmdb,
        mediainfo,
        {"Language": "English"},
    )

    assert candidates[:4] == ["zh", "Japanese", "English", "ko"]
    assert "en" in candidates


def test_guess_language_does_not_treat_season_as_english() -> None:
    local = LocalMeta(title="Episode 1", language=None, path="/media/Penguin/Season 01/S01E01.mkv")

    assert enrich_region_lang._guess_language(local, None, None, {}) is None  # type: ignore[attr-defined]


def test_build_emby_image_candidates_prefers_series_assets_for_episode() -> None:
    item = EmbyItem(Id="EP1", Name="Episode 1", Type="Episode")
    local = LocalMeta(title="Episode 1", media_type="episode")

    candidates = emby._build_emby_image_candidates(  # type: ignore[attr-defined]
        {
            "SeriesId": "SERIES1",
            "SeriesPrimaryImageTag": "series-primary",
            "SeriesBackdropImageTags": ["series-backdrop"],
            "ImageTags": {"Primary": "episode-primary"},
            "BackdropImageTags": ["episode-backdrop"],
        },
        item,
        local,
    )

    assert candidates == [
        ("SERIES1", "Primary", "series-primary", None),
        ("SERIES1", "Backdrop", "series-backdrop", 0),
        ("SERIES1", "Primary", None, None),
        ("EP1", "Primary", "episode-primary", None),
        ("EP1", "Backdrop", "episode-backdrop", 0),
        ("EP1", "Primary", None, None),
    ]


def test_find_series_nfo_upwards_only_checks_two_levels(tmp_path: Path) -> None:
    season_dir = tmp_path / "Show" / "Season 01"
    episode_dir = season_dir / "Episode"
    episode_dir.mkdir(parents=True)
    level2 = tmp_path / "Show" / "series.nfo"
    level2.write_text("ok", encoding="utf-8")
    level3 = tmp_path / "series.nfo"
    level3.write_text("too-high", encoding="utf-8")

    found = local_files._find_series_nfo_upwards(episode_dir, max_levels=2)  # type: ignore[attr-defined]

    assert found == str(level2)


def test_find_nfo_for_path_accepts_mixed_case_movie_nfo(tmp_path: Path) -> None:
    media_dir = tmp_path / "Movie"
    media_dir.mkdir()
    nfo = media_dir / "Movie.nfo"
    nfo.write_text("ok", encoding="utf-8")
    video = media_dir / "movie.mkv"
    video.write_bytes(b"video")

    assert local_files._find_nfo_for_path(str(video)) == str(nfo)  # type: ignore[attr-defined]


def test_existing_cover_path_requires_non_empty_file(tmp_path: Path) -> None:
    empty = tmp_path / "poster.jpg"
    empty.write_bytes(b"")
    ready = tmp_path / "ready.jpg"
    ready.write_bytes(b"abc")

    assert cover_fetch._existing_cover_path(empty) is None  # type: ignore[attr-defined]
    assert cover_fetch._existing_cover_path(ready) == str(ready)  # type: ignore[attr-defined]


def test_notifier_exact_name_flow_types_are_importable() -> None:
    from notifier.mediahelp.flow_types import MediaHelpBuildState
    from notifier.telegram.flow_types import TelegramImageFetchState, TelegramSendContext
    from notifier.worker_types import NotifierWorkerState
    from services.tgbot.flow_types import TgBotSettingsSaveState

    assert MediaHelpBuildState(title="Demo").title == "Demo"
    assert TelegramSendContext(content=None, formatted_text=None).fallback_reason == ""
    assert TelegramImageFetchState(url="https://img.example").url == "https://img.example"
    assert NotifierWorkerState(trace_id="trace").trace_id == "trace"
    assert TgBotSettingsSaveState(title="已保存").title == "已保存"


def test_build_mediahelp_notification_delegates_to_new_helper_chain(monkeypatch) -> None:
    calls: list[str] = []

    def fake_normalize(payload: MediaHelpNotifyPayload):  # type: ignore[no-untyped-def]
        calls.append("normalize")
        return "state-1"

    def fake_resolve(state):  # type: ignore[no-untyped-def]
        calls.append("metadata")
        assert state == "state-1"
        return "state-2"

    def fake_select(state):  # type: ignore[no-untyped-def]
        calls.append("template")
        assert state == "state-2"
        return "state-3"

    def fake_build(state):  # type: ignore[no-untyped-def]
        calls.append("content")
        assert state == "state-3"
        return NotificationContent(text="delegated", prefer_text_only=True)

    monkeypatch.setattr(mediahelp_format, "normalize_mediahelp_payload", fake_normalize)
    monkeypatch.setattr(mediahelp_format, "resolve_mediahelp_metadata", fake_resolve)
    monkeypatch.setattr(mediahelp_format, "select_mediahelp_template", fake_select)
    monkeypatch.setattr(mediahelp_format, "build_mediahelp_content", fake_build)

    result = mediahelp_format.build_mediahelp_notification(MediaHelpNotifyPayload(event="mediahelp_debug", data={"title": "demo"}))

    assert calls == ["normalize", "metadata", "template", "content"]
    assert result is not None
    assert result.text == "delegated"


def test_download_remote_image_marks_state_when_http_client_missing(monkeypatch) -> None:
    created: dict[str, object] = {}
    calls: list[str] = []

    class FakeState:
        def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
            self.url = ""
            self.url_norm = ""
            self.kind = ""
            self.status_code = None
            self.photo = None
            self.skip_reason = ""
            self.photo_bytes = None
            self.skipped = False
            self.direct_sent = False
            self.content_type = ""
            self.error = None
            self.__dict__.update(kwargs)
            created["state"] = self

    monkeypatch.setattr(telegram_media, "TelegramImageFetchState", FakeState)
    monkeypatch.setattr(telegram_media, "_get_ctx_http_client", lambda: None)
    monkeypatch.setattr(telegram_media, "_log_http_client_missing", lambda: calls.append("missing"))

    result = asyncio.run(telegram_media.download_remote_image("https://img.example/poster.jpg", kind="poster_url"))

    state = created["state"]
    assert result is None
    assert calls == ["missing"]
    assert state.url == "https://img.example/poster.jpg"
    assert state.url_norm == "https://img.example/poster.jpg"
    assert state.kind == "poster_url"
    assert state.skip_reason == "http_client_missing"


def test_download_remote_image_updates_state_on_success(monkeypatch) -> None:
    created: dict[str, object] = {}

    class FakeState:
        def __init__(self, **kwargs) -> None:  # type: ignore[no-untyped-def]
            self.url = ""
            self.url_norm = ""
            self.kind = ""
            self.status_code = None
            self.photo = None
            self.skip_reason = ""
            self.photo_bytes = None
            self.skipped = False
            self.direct_sent = False
            self.content_type = ""
            self.error = None
            self.__dict__.update(kwargs)
            created["state"] = self

    class FakeHttpClient:
        async def get(self, url: str, *, timeout: float | None = None):  # type: ignore[no-untyped-def]
            assert url == "https://img.example/poster.jpg"
            assert timeout is not None
            return HttpResponse(
                status_code=200,
                headers={"content-type": "image/jpeg"},
                content=b"abc",
            )

    monkeypatch.setattr(telegram_media, "TelegramImageFetchState", FakeState)
    monkeypatch.setattr(telegram_media, "_get_ctx_http_client", lambda: FakeHttpClient())
    monkeypatch.setattr(telegram_media, "_should_skip_fanart_download", lambda kind, url_norm: False)

    result = asyncio.run(telegram_media.download_remote_image("https://img.example/poster.jpg", kind="poster_url"))

    state = created["state"]
    assert result is not None
    assert result.filename == "poster.jpg"
    assert result.content_type == "image/jpeg"
    assert state.url_norm == "https://img.example/poster.jpg"
    assert state.status_code == 200
    assert state.content_type == "image/jpeg"
    assert state.photo_bytes is result
    assert state.photo is result

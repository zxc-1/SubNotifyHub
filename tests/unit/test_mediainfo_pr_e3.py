from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from domain.models import MediaInfo
from notifier.metadata import mediainfo as mediainfo_mod


def _settings(*, wait_enabled: bool) -> SimpleNamespace:
    return SimpleNamespace(
        MEDIAINFO_TIMEOUT=5.0,
        MEDIAINFO_INTERVAL=0.01,
        MEDIAINFO_WAIT_ENABLED=wait_enabled,
    )


def test_load_mediainfo_without_wait_delegates_to_shared_candidate_loader(tmp_path, monkeypatch) -> None:
    video_path = tmp_path / "demo.mkv"
    video_path.write_text("stub", encoding="utf-8")
    candidates = [tmp_path / "demo-1.json", tmp_path / "demo-2.json"]
    sentinel = MediaInfo(duration_ms=1234)
    seen: dict[str, object] = {}

    monkeypatch.setattr(mediainfo_mod, "get_settings", lambda: _settings(wait_enabled=False))
    monkeypatch.setattr(mediainfo_mod, "_iter_candidates", lambda path: candidates if path == video_path else [])

    def fake_loader(items, *, tried_bad=None):  # type: ignore[no-untyped-def]
        seen["candidates"] = list(items)
        seen["tried_bad"] = tried_bad
        return sentinel

    monkeypatch.setattr(mediainfo_mod, "_load_mediainfo_from_candidates", fake_loader)

    result = mediainfo_mod.load_mediainfo_with_wait(video_path)

    assert result is sentinel
    assert seen["candidates"] == candidates
    assert seen["tried_bad"] is None


def test_load_mediainfo_with_wait_delegates_to_shared_candidate_loader(tmp_path, monkeypatch) -> None:
    video_path = tmp_path / "demo.mkv"
    video_path.write_text("stub", encoding="utf-8")
    candidates = [tmp_path / "demo-1.json"]
    sentinel = MediaInfo(duration_ms=5678)
    seen: dict[str, object] = {}
    ticks = iter([100.0, 100.0])

    monkeypatch.setattr(mediainfo_mod, "get_settings", lambda: _settings(wait_enabled=True))
    monkeypatch.setattr(mediainfo_mod, "_iter_candidates", lambda path: candidates if path == video_path else [])
    monkeypatch.setattr(mediainfo_mod.time, "time", lambda: next(ticks))
    monkeypatch.setattr(mediainfo_mod.time, "sleep", lambda _: (_ for _ in ()).throw(AssertionError("unexpected sleep")))

    def fake_loader(items, *, tried_bad=None):  # type: ignore[no-untyped-def]
        seen["candidates"] = list(items)
        seen["tried_bad"] = tried_bad
        return sentinel

    monkeypatch.setattr(mediainfo_mod, "_load_mediainfo_from_candidates", fake_loader)

    result = mediainfo_mod.load_mediainfo_with_wait(video_path)

    assert result is sentinel
    assert seen["candidates"] == candidates
    assert isinstance(seen["tried_bad"], set)
    assert not seen["tried_bad"]


def test_shared_candidate_loader_tracks_bad_candidates_and_skips_them_on_retry(tmp_path, monkeypatch) -> None:
    bad_path = tmp_path / "bad.json"
    ok_path = tmp_path / "ok.json"
    bad_path.write_text("{}", encoding="utf-8")
    ok_path.write_text("{}", encoding="utf-8")
    sentinel = MediaInfo(duration_ms=42)
    calls: list[Path] = []

    def fake_parse(path: Path):  # type: ignore[no-untyped-def]
        calls.append(path)
        if path == bad_path:
            return None
        return sentinel

    monkeypatch.setattr(mediainfo_mod, "_parse_mediainfo_file", fake_parse)

    tried_bad: set[Path] = set()
    result_first = mediainfo_mod._load_mediainfo_from_candidates([bad_path, ok_path], tried_bad=tried_bad)
    result_second = mediainfo_mod._load_mediainfo_from_candidates([bad_path, ok_path], tried_bad=tried_bad)

    assert result_first is sentinel
    assert result_second is sentinel
    assert calls == [bad_path, ok_path, ok_path]
    assert bad_path in tried_bad
    assert ok_path not in tried_bad

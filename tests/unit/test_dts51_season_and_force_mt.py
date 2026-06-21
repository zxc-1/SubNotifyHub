from __future__ import annotations

from application.usecases.share_resolver.hints import hints_core
from application.usecases.share_resolver.season import _has_explicit_season_marker, _infer_season_from_texts, _infer_season_guess_from_texts


class _StubTMDBAlwaysFalse:
    def detect_tv_hint(self, _x: str) -> bool:
        return False


class _StubTMDBDetectSxxEyy:
    def detect_tv_hint(self, x: str) -> bool:
        x = str(x or "").upper()
        return "S01E" in x or "S02E" in x or "S03E" in x


def test_season_infer_must_ignore_dts_channel_tag() -> None:
    # Regression: "DTS5.1" must NOT become "S5".
    filename = "Love.is.Hard.2025.2160p.WEB-DL.HQ.HDR.H.265.DTS5.1-HiveWeb.mp4"
    assert _infer_season_from_texts([filename]) is None
    g = _infer_season_guess_from_texts([filename])
    assert g.season is None
    assert g.level == "none"
    assert "音轨已过滤" in g.source


def test_season_infer_should_still_support_glued_sxx_tokens() -> None:
    # Keep support for glued patterns like LokiS01
    filename = "LokiS01.1080p.WEB-DL.x264.mp4"
    assert _infer_season_from_texts([filename]) == 1


def test_sxxexx_episode_marker_counts_as_explicit_season() -> None:
    filename = "Some.Show.S01E01.1080p.WEB-DL.x264.mp4"

    guess = _infer_season_guess_from_texts([filename])

    assert guess.season == 1
    assert guess.level == "explicit"
    assert _has_explicit_season_marker([filename]) is True


def test_hint_pack_must_not_force_tv_from_dts51(monkeypatch) -> None:
    # build_hint_pack calls ports_access.tmdb(); stub it so the test does not need optional deps.
    monkeypatch.setattr(hints_core, "tmdb", lambda: _StubTMDBAlwaysFalse())

    best = {
        "ok": True,
        "filename": "Love.is.Hard.2025.2160p.WEB-DL.HQ.HDR.H.265.DTS5.1-HiveWeb.mp4",
        "hint_name": "",
        "share_title": "sha1:b7eaeb9e",
        "fallback": False,
        "video_count_scope": "root",
        "video_count": 1,
        "dir_path": [],
        "video_samples": ["Love.is.Hard.2025.2160p.WEB-DL.HQ.HDR.H.265.DTS5.1-HiveWeb.mp4"],
        "video_files": [{"name": "Love.is.Hard.2025.2160p.WEB-DL.HQ.HDR.H.265.DTS5.1-HiveWeb.mp4", "size": 123}],
    }

    pack = hints_core.build_hint_pack(
        share_url="https://115cdn.com/s/6195fbad",
        hint_text=None,
        season_hint=None,
        best=best,
        evidence_temp_unavailable=False,
        evidence_weak=False,
    )

    assert pack["season_infer"] is None
    assert pack["season_level"] == "none"
    assert "音轨已过滤" in str(pack["season_source"])
    assert pack["tvish"] is False
    assert pack["force_mt"] is None


def test_hint_pack_still_forces_tv_when_tvish(monkeypatch) -> None:
    monkeypatch.setattr(hints_core, "tmdb", lambda: _StubTMDBDetectSxxEyy())

    best = {
        "ok": True,
        "filename": "Some.Show.S01E01.1080p.WEB-DL.x264.mp4",
        "hint_name": "",
        "share_title": "Some Show",
        "fallback": False,
        "video_count_scope": "root",
        "video_count": 1,
        "dir_path": [],
        "video_samples": ["Some.Show.S01E01.1080p.WEB-DL.x264.mp4"],
        "video_files": [{"name": "Some.Show.S01E01.1080p.WEB-DL.x264.mp4", "size": 123}],
    }

    pack = hints_core.build_hint_pack(
        share_url="https://115cdn.com/s/xxxx",
        hint_text=None,
        season_hint=None,
        best=best,
        evidence_temp_unavailable=False,
        evidence_weak=False,
    )

    assert pack["tvish"] is True
    assert pack["force_mt"] == "tv"

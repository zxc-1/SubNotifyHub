from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/mediahelp/tmdb_match/__init__.py"


def _load_tmdb_match_facade_with_fake_impl(monkeypatch) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    mediahelp_pkg = ModuleType("tg_bot.features.mediahelp")
    mediahelp_pkg.__path__ = []  # type: ignore[attr-defined]
    tmdb_match_pkg = ModuleType("tg_bot.features.mediahelp.tmdb_match")
    tmdb_match_pkg.__file__ = str(MODULE_PATH)
    tmdb_match_pkg.__package__ = "tg_bot.features.mediahelp.tmdb_match"

    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    impl = ModuleType("integrations.tmdb_match")
    impl.Candidate = object()
    impl.detect_tv_hint = object()
    impl.extract_imdb_id_from_text = object()
    impl.extract_tmdb_id_from_text = object()
    impl.fetch_tmdb_detail = object()
    impl.find_by_external_id = object()
    impl.guess_tmdb_from_filename = object()
    impl.make_series_fingerprints = object()
    impl.make_title_fingerprint = object()
    impl.normalize_title = object()
    impl.parse_title_year_from_filename = object()
    impl.score_candidate = object()
    impl.score_candidate_meta = object()
    impl.search_candidates_via_tmdb = object()
    impl.should_auto_pick = object()

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp", mediahelp_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.tmdb_match", tmdb_match_pkg)
    monkeypatch.setitem(sys_modules, "integrations", integrations_pkg)
    monkeypatch.setitem(sys_modules, "integrations.tmdb_match", impl)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), tmdb_match_pkg.__dict__)
    return tmdb_match_pkg, impl


def test_mediahelp_tmdb_match_facade_uses_live_tmdb_exports(monkeypatch) -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from ....tmdb import (" not in source

    facade, impl = _load_tmdb_match_facade_with_fake_impl(monkeypatch)

    new_detect_tv_hint = object()
    new_fetch_tmdb_detail = object()
    impl.detect_tv_hint = new_detect_tv_hint
    impl.fetch_tmdb_detail = new_fetch_tmdb_detail

    assert facade.detect_tv_hint is new_detect_tv_hint
    assert facade.fetch_tmdb_detail is new_fetch_tmdb_detail

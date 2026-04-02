# -*- coding: utf-8 -*-
from __future__ import annotations

import pytest


class _FakeShare115:
    def parse_share_url(self, url: str):
        # share_code, receive_code
        return ("9512e41a", "abcd")


class _FakeTmdbMatcher:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None]] = []

    def parse_title_year_from_filename(self, name: str):
        return ("斗牛", 2009, None)

    async def guess_tmdb_from_filename(self, name: str, *, force_media_type=None, mode: str = "full"):
        self.calls.append((str(name or ""), str(mode or ""), str(force_media_type) if force_media_type is not None else None))
        # Simulate external-id /find lock hit.
        return {
            "ok": True,
            "locked": True,
            "locked_tmdb_id": 558582,
            "lock_reason": "external_id_find",
            "lock_external_id": "tt9231040",
            "lock_provider": "imdb_suggest",
            "title": "斗牛",
            "year": 2009,
            "media_type": "movie",
            "season": None,
            "candidates": [{"tmdb_id": 558582, "title": "斗牛", "year": 2009, "media_type": "movie", "score": 0.999, "_locked": True}],
            "picked": {"tmdb_id": 558582, "title": "斗牛", "year": 2009, "media_type": "movie", "score": 0.999, "_locked": True},
        }


@pytest.mark.asyncio
async def test_share_resolver_e2e_external_id_lock_flow(monkeypatch) -> None:
    """Quasi-E2E: parser -> usecase -> locked /find -> finalize.

    This regression ensures:
    - parser keeps hint_text_raw with newlines
    - tvish is not accidentally forced by @handles
    - /find lock short-circuits manual selection and persists through finalize
    """

    import application.usecases.share_resolver.usecase as uc
    from settings.urls import get_115_share_url
    from tg_bot.common.parser import parse_incoming_text

    # Build a message that mimics the forwarded card: title/year line + noisy lines.
    share_url = get_115_share_url("9512e41a", "abcd")
    raw_msg = f"{share_url}\n🎥 斗牛 (2009)\n⭐️ 评分：7.1\n📢 频道：@Lsp115\n🔖 标签: #斗牛 #电影\n"

    parsed = parse_incoming_text(raw_msg)
    assert parsed.get("kind") == "url_sets"
    assert parsed.get("share_urls") and parsed["share_urls"][0]
    assert "hint_text_raw" in parsed and "\n" in str(parsed.get("hint_text_raw") or "")

    # Patch external dependencies.
    fake_tmdb = _FakeTmdbMatcher()
    monkeypatch.setattr(uc, "tmdb", lambda: fake_tmdb)
    monkeypatch.setattr(uc, "share115", lambda: _FakeShare115())

    # Avoid DB / persistence side effects.
    monkeypatch.setattr(uc, "init_db", lambda: None)
    monkeypatch.setattr(uc, "cleanup_pending", lambda *_a, **_k: None)
    monkeypatch.setattr(uc, "get_mapping", lambda *_a, **_k: None)
    monkeypatch.setattr(uc, "resolve_from_caches_initial", lambda *_a, **_k: None)

    async def _fake_fetch_share_evidence(*_a, **_k):
        return {
            "ok": True,
            "file_sig": "sig123",
            "best": {
                "ok": True,
                "filename": "Cow.2009.2160p.10bit.DV.WEB-DL.H265.AAC.mp4",
                "hint_name": "",
                "share_title": "",
                "fallback": False,
                "video_count_scope": "unknown",
                "video_files": [],
                "dir_path": [],
            },
        }

    async def _fake_pre_resolve(*_a, **_k):
        return {"picked": None, "cached_fp_tid": None, "seed_candidates": None}

    monkeypatch.setattr(uc, "fetch_share_evidence", _fake_fetch_share_evidence)
    monkeypatch.setattr(uc, "pre_resolve_from_names_and_caches", _fake_pre_resolve)

    captured = {}

    async def _fake_finalize(**kwargs):
        captured.update(kwargs)
        pk = None
        if kwargs.get("cands_all") and isinstance(kwargs["cands_all"][0], dict):
            pk = kwargs["cands_all"][0]
        return {
            "ok": True,
            "from": kwargs.get("from_source"),
            "tmdb_id": int((pk or {}).get("tmdb_id") or 0),
            "media_type": str((pk or {}).get("media_type") or ""),
            "used_title": kwargs.get("used_title"),
            "used_year": kwargs.get("used_year"),
        }

    monkeypatch.setattr(uc, "finalize", _fake_finalize)

    # Run flow.
    res = await uc._resolve_tmdb_for_share(
        chat_id=1,
        user_id=1,
        share_url=parsed["share_urls"][0],
        hint_text=parsed.get("hint_text"),
        hint_text_raw=parsed.get("hint_text_raw"),
        season_hint=None,
        explicit_tmdb_id=None,
    )

    assert res.get("ok") is True
    assert res.get("from") == "external_id_lock"
    assert int(res.get("tmdb_id") or 0) == 558582
    assert res.get("media_type") == "movie"
    assert captured.get("from_source") == "external_id_lock"
    # /find lock short-circuit => only one TMDB call.
    assert len(fake_tmdb.calls) == 1
    assert fake_tmdb.calls[0][1].startswith("full")

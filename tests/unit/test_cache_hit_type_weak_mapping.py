import asyncio
import logging

from application.usecases.share_resolver import usecase as usecase_mod


def test_weak_mapping_does_not_mark_strong_cache_hit(monkeypatch, caplog):
    """B2 回归：弱映射命中时，Step2 日志必须显示 hit=weak（而不是 strong）。"""

    caplog.set_level(logging.INFO)

    # isolate DB / IO
    monkeypatch.setattr(usecase_mod, "init_db", lambda: None)
    monkeypatch.setattr(usecase_mod, "cleanup_pending", lambda *_a, **_k: None)
    monkeypatch.setattr(usecase_mod, "upsert_mapping", lambda **_k: None)

    # Return a weak mapping row from DB
    weak_row = {
        "share_code": "abcd",
        "receive_code": "",
        "tmdb_id": 9,
        "media_type": "movie",
        "title": "",
        "year": 2009,
        "strength": "weak",
        "confidence": 0.8,
    }
    monkeypatch.setattr(usecase_mod, "get_mapping", lambda *_a, **_k: weak_row)

    class _FakeShare115:
        def parse_share_url(self, url: str):
            return "abcd", ""

    monkeypatch.setattr(usecase_mod, "share115", lambda: _FakeShare115())
    monkeypatch.setattr(usecase_mod, "tmdb", lambda: object())

    async def _fake_tmdb_detail(*args, **kwargs):
        return {}

    monkeypatch.setattr(usecase_mod, "tmdb_detail_safe", _fake_tmdb_detail)

    async def _fake_fetch_share_evidence(**kwargs):
        return {
            "ok": True,
            "best": {"ok": True, "share_title": "斗牛 (2009)", "filename": "Cow.2009.mkv", "hint_name": "Cow.2009.mkv"},
            "file_sig": "v2:deadbeef:rename",
            "evidence_weak": False,
        }

    monkeypatch.setattr(usecase_mod, "fetch_share_evidence", _fake_fetch_share_evidence)

    async def run():
        # explicit tmdb id flow: 只跑到 Step2/显式路径即可结束
        return await usecase_mod._resolve_tmdb_for_share(
            chat_id=1,
            user_id=1,
            share_url="https://115cdn.com/s/abcd",
            hint_text=None,
            hint_text_raw=None,
            season_hint=None,
            explicit_tmdb_id=123,
        )

    out = asyncio.run(run())
    assert out["ok"] is True

    # 找到 Step2 日志记录，验证 hit=weak
    step2 = None
    for rec in caplog.records:
        if "解析分享码并加载缓存映射" in rec.getMessage():
            step2 = rec
            break
    assert step2 is not None
    kv = getattr(step2, "kv", {}) or {}
    assert kv.get("命中缓存类型") == "weak"
    assert kv.get("命中强缓存") is False
    assert kv.get("命中弱缓存") is True

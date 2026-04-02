import asyncio
import logging

from application.usecases.share_resolver import usecase as usecase_mod


def test_decision_auto_subscribe_weak_single_has_consistent_log_and_ui_flags(monkeypatch, caplog):
    """B1/B2 回归：单候选弱自动订阅的决策字段与业务日志语义一致。

    - 返回字段：decision=auto_subscribe_weak_single, auto_strength=weak
    - 业务日志：包含“仅1候选，已自动订阅（弱，可纠错）”
    """

    caplog.set_level(logging.INFO)

    # --- isolate IO / DB ---
    monkeypatch.setattr(usecase_mod, "init_db", lambda: None)
    monkeypatch.setattr(usecase_mod, "cleanup_pending", lambda *_a, **_k: None)
    monkeypatch.setattr(usecase_mod, "get_mapping", lambda *_a, **_k: None)
    monkeypatch.setattr(usecase_mod, "resolve_from_caches_initial", lambda **_k: None)

    async def _fake_resolve_sig(**kwargs):
        return None, kwargs.get("cached_strong"), kwargs.get("cached_weak"), False

    monkeypatch.setattr(usecase_mod, "resolve_from_caches_with_sig", _fake_resolve_sig)

    # --- ports ---
    class _FakeShare115:
        def parse_share_url(self, url: str):
            return "abcd", "pppp"

    monkeypatch.setattr(usecase_mod, "share115", lambda: _FakeShare115())
    monkeypatch.setattr(usecase_mod, "tmdb", lambda: object())

    async def _fake_fetch_share_evidence(**kwargs):
        return {
            "ok": True,
            "best": {"ok": True, "share_title": "斗牛 (2009)", "filename": "Cow.2009.mkv", "hint_name": "Cow.2009.mkv"},
            "file_sig": "v2:deadbeef:rename",
            "evidence_weak": False,
        }

    monkeypatch.setattr(usecase_mod, "fetch_share_evidence", _fake_fetch_share_evidence)

    # --- hint pack / candidate generation ---
    def _fake_build_hint_pack(**kwargs):
        return {
            "hints_main": ["斗牛 (2009)", "Cow.2009.mkv"],
            "hints_msg": [],
            "hints_extra": [],
            "hints2": ["斗牛 (2009)"],
            "q_title": "斗牛",
            "q_year": 2009,
            "tvish": False,
            "season_hint_eff": None,
            "force_mt": "movie",
            "clean_title": "斗牛",
            "clean_year": 2009,
            "clean_conf": 0.95,
            "clean_media_hint": "movie",
            "standard_rate": 1.0,
            "episode_set": [],
            "episode_best_files": [],
            "episode_dup_count": 0,
            "count_mismatch": False,
            "share_title": "斗牛 (2009)",
            "filename": "Cow.2009.mkv",
            "hint_name": "Cow.2009.mkv",
            "dir_path": [],
            "video_samples": [],
            "video_count": 1,
            "vc_reliable": True,
            "evidence_temp_unavailable": False,
            "evidence_weak": False,
            "evidence_level": 2,
            "evidence_level_desc": "L2:single_video",
            "season_infer": None,
            "season_level": "none",
            "season_source": "无",
        }

    monkeypatch.setattr(usecase_mod, "build_hint_pack", _fake_build_hint_pack)

    async def _fake_pre_resolve(**kwargs):
        return {"picked": None, "cached_fp_tid": None, "seed_candidates": []}

    monkeypatch.setattr(usecase_mod, "pre_resolve_from_names_and_caches", _fake_pre_resolve)

    async def _fake_build_candidate_sets(**kwargs):
        cand = {"tmdb_id": 101, "media_type": "movie", "title": "Cow", "year": 2009, "score": 0.80, "coverage": 0.80}
        return {
            "cands_all": [cand],
            "cands_show": [cand],
            "used_title": "斗牛",
            "used_year": 2009,
            "used_mt": "movie",
            "used_season": None,
            "selected_hints": ["斗牛 (2009)"],
            "hint_src": {"斗牛 (2009)": "main"},
            "has_main_hint": True,
            "locked": False,
        }

    monkeypatch.setattr(usecase_mod, "build_candidate_sets", _fake_build_candidate_sets)

    # --- decision + persistence ---
    async def _fake_decide(**kwargs):
        pk = {"tmdb_id": 101, "media_type": "movie", "title": "Cow", "year": 2009, "score": 0.80, "coverage": 0.80}
        return {
            "ok_pick": True,
            "picked": pk,
            "auto_strength": "weak",
            "decision": "auto_subscribe_weak_single",
            "decision_code": "AUTO_SUBSCRIBE_WEAK_SINGLE",
            "cands_all": [pk],
            "auto_score": 0.80,
            "auto_cov": 0.80,
            "auto_gap": 0.0,
            "gated": False,
        }

    monkeypatch.setattr(usecase_mod, "decide_best_candidate", _fake_decide)

    async def _fake_finalize(**kwargs):
        # 只回传关键字段，避免触发 DB 写入
        return {
            "ok": True,
            "tmdb_id": int((kwargs.get("picked") or {}).get("tmdb_id") or 0),
            "decision": kwargs.get("decision"),
            "decision_code": kwargs.get("decision_code"),
            "auto_strength": kwargs.get("auto_strength"),
        }

    monkeypatch.setattr(usecase_mod, "finalize", _fake_finalize)

    async def run():
        return await usecase_mod._resolve_tmdb_for_share(
            chat_id=1,
            user_id=1,
            share_url="https://115cdn.com/s/abcd?password=pppp",
            hint_text="斗牛 (2009)",
            hint_text_raw=None,
            season_hint=None,
            explicit_tmdb_id=None,
        )

    out = asyncio.run(run())

    assert out["ok"] is True
    assert out["decision"] == "auto_subscribe_weak_single"
    assert out["auto_strength"] == "weak"
    assert out["decision_code"] == "AUTO_SUBSCRIBE_WEAK_SINGLE"

    # 业务日志语义（INFO），不应出现 WARNING（CI_LOG_STRICT 下会失败）
    msgs = [rec.getMessage() for rec in caplog.records]
    assert any("仅1候选，已自动订阅（弱，可纠错）" in m for m in msgs)

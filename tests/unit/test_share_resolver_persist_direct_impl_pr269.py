from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
PERSIST_PATH = ROOT / "application/usecases/share_resolver/persist.py"


@pytest.mark.asyncio
async def test_persist_finalize_uses_local_finalize_impl(monkeypatch: pytest.MonkeyPatch) -> None:
    from application.usecases.share_resolver import persist, persist_finalize_flow

    seen: dict[str, Any] = {}
    marker = {"ok": True, "decision": "auto_bind"}

    async def _fake_finalize_impl(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    async def _stale_finalize(**_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("persist.finalize 不应再命中 persist_finalize_flow.finalize")

    monkeypatch.setattr(persist, "_finalize_impl", _fake_finalize_impl)
    monkeypatch.setattr(persist_finalize_flow, "finalize", _stale_finalize)

    result = await persist.finalize(
        from_source="auto",
        chat_id=1,
        user_id=2,
        share_url="https://115.com/s/demo",
        share_code="demo",
        receive_code="pw",
        file_sig="sig-demo",
        share_title="分享标题",
        filename="demo.mkv",
        hint_name="hint-demo",
        q_title="Dune",
        q_year=2024,
        used_title="Dune",
        used_year=2024,
        used_mt="movie",
        used_season=None,
        force_mt="movie",
        evidence_temp_unavailable=False,
        evidence_weak=False,
        evidence_level=2,
        evidence_level_desc="L2",
        has_msg_hints=True,
        decision_trace=["start"],
        cands_all=[{"tmdb_id": 1}],
        cands_show=[{"tmdb_id": 1}],
        picked={"tmdb_id": 1},
        ok_pick=True,
        auto_strength="strong",
        decision="auto_bind",
        decision_code="AUTO_BIND_STRONG_EQ",
    )

    assert result is marker
    assert seen["kwargs"]["share_code"] == "demo"
    assert seen["kwargs"]["decision_trace"] == ["start"]
    assert seen["kwargs"]["cands_all"] == [{"tmdb_id": 1}]


@pytest.mark.asyncio
async def test_persist_finalize_delegates_invalid_evidence_level_to_impl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from application.usecases.share_resolver import persist

    seen: dict[str, Any] = {}
    marker = {"ok": False, "reason": "need_pick"}

    async def _fake_finalize_impl(**kwargs: Any) -> dict[str, Any]:
        seen["kwargs"] = kwargs
        return marker

    monkeypatch.setattr(persist, "_finalize_impl", _fake_finalize_impl)

    result = await persist.finalize(
        from_source="auto",
        chat_id=1,
        user_id=2,
        share_url="https://115.com/s/demo",
        share_code="demo",
        receive_code="pw",
        file_sig="sig-demo",
        share_title="分享标题",
        filename="demo.mkv",
        hint_name="hint-demo",
        q_title="Dune",
        q_year=2024,
        used_title="Dune",
        used_year=2024,
        used_mt="movie",
        used_season=None,
        force_mt="movie",
        evidence_temp_unavailable=False,
        evidence_weak=False,
        evidence_level="bad",
        evidence_level_desc="bad-level",
        has_msg_hints=True,
        decision_trace=["start"],
        cands_all=[{"tmdb_id": 1}],
        cands_show=[{"tmdb_id": 1}],
        picked={"tmdb_id": 1},
        ok_pick=True,
        auto_strength="strong",
        decision="auto_bind",
        decision_code="AUTO_BIND_STRONG_EQ",
    )

    assert result is marker
    assert seen["kwargs"]["evidence_level"] == "bad"
    assert seen["kwargs"]["evidence_level_desc"] == "bad-level"


def test_persist_source_uses_local_finalize_impl() -> None:
    source = PERSIST_PATH.read_text(encoding="utf-8")

    assert 'import_module("application.usecases.share_resolver.persist_finalize_flow")' not in source
    assert "return await _finalize_impl(" in source

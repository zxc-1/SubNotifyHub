from __future__ import annotations

import ast
from pathlib import Path

import pytest

from application.usecases.share_resolver import pre_resolve

ROOT = Path(__file__).resolve().parents[2]
PRE_RESOLVE_PATH = ROOT / "application/usecases/share_resolver/pre_resolve.py"


def _get_function_source(function_name: str) -> tuple[str, int]:
    source = PRE_RESOLVE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment, (node.end_lineno or node.lineno) - node.lineno + 1
    raise AssertionError(f"函数不存在: {function_name}")


class _Matcher:
    async def fetch_tmdb_detail(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
        return {"media_type": "movie", "title": "Dune", "year": 2021, "rating": "bad", "vote_count": "bad"}

    def score_candidate(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
        return 0.90


@pytest.mark.asyncio
async def test_resolve_from_weak_cache_keeps_existing_validated_result() -> None:
    trace: list[str] = []

    result = await pre_resolve._resolve_from_weak_cache(
        cached_weak={"tmdb_id": "42", "media_type": "movie"},
        q_title="Dune",
        q_year=2021,
        used_season=None,
        prefer_mt="movie",
        cached_fp_tid=42,
        tmdb_matcher=_Matcher(),
        decision_trace=trace,
    )

    assert result == {
        "picked": {"tmdb_id": 42, "title": "Dune", "year": 2021, "media_type": "movie", "score": 0.9},
        "from_source": "cache_weak_validated",
        "used_mt": "movie",
        "used_title": "Dune",
        "used_year": 2021,
        "used_season": None,
        "cached_fp_tid": 42,
    }
    assert trace == ["pre:cache_weak_validated"]


def test_resolve_from_weak_cache_is_split_into_named_helpers() -> None:
    source = PRE_RESOLVE_PATH.read_text(encoding="utf-8")
    func_source, line_count = _get_function_source("_resolve_from_weak_cache")

    assert "def _append_decision_trace(" in source
    assert "def _weak_cache_tmdb_id(" in source
    assert "def _weak_cache_media_type_mismatch(" in source
    assert "async def _fetch_weak_cache_detail(" in source
    assert "def _filter_weak_cache_detail_media_type(" in source
    assert "def _weak_cache_candidate(" in source
    assert "def _build_weak_cache_result(" in source
    assert "_weak_cache_tmdb_id(" in func_source
    assert "_fetch_weak_cache_detail(" in func_source
    assert "_build_weak_cache_result(" in func_source
    assert "CandidateShim(" not in func_source
    assert "fetch_tmdb_detail(" not in func_source
    assert line_count <= 48, f"_resolve_from_weak_cache 现在还有 {line_count} 行，拆分还没到位"

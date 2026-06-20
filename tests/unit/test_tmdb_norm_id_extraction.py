from __future__ import annotations

from pathlib import Path

from domain.tmdb_match.norm import extract_tmdb_id_from_text

ROOT = Path(__file__).resolve().parents[2]
NORM_SOURCE = ROOT / "domain/tmdb_match/norm.py"


def test_extract_tmdb_id_from_text_keeps_existing_sources() -> None:
    assert extract_tmdb_id_from_text("Movie.Name.tmdb:123456.mkv") == 123456
    assert extract_tmdb_id_from_text("https://example.test/path?tmdb_id=123456") == 123456
    assert extract_tmdb_id_from_text("https://example.test/path#tmdb-123456") == 123456
    assert extract_tmdb_id_from_text("Movie Name tmdb 123456 1080p") == 123456


def test_tmdb_id_extraction_is_split_into_named_helpers() -> None:
    source = NORM_SOURCE.read_text(encoding="utf-8")

    assert "def _tmdb_id_from_explicit_pattern(" in source
    assert "def _candidate_token_tmdb_id(" in source
    assert "def _tmdb_id_from_token_window(" in source
    assert "def _tmdb_id_from_url_query(" in source
    assert "def _tmdb_id_from_url_fragment(" in source
    assert "def _relaxed_tmdb_id_from_text(" in source

    extract_body = source.split("def extract_tmdb_id_from_text", 1)[1].split("\ndef normalize_title", 1)[0]
    tokens_body = source.split("def _extract_tmdb_id_from_tokens", 1)[1].split("\ndef extract_tmdb_id_from_text", 1)[0]
    assert "parse_qs(" not in extract_body
    assert "_DIGITS_RE.search" not in extract_body
    assert "_DIGITS_RE.search" not in tokens_body

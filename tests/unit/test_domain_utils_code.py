from __future__ import annotations

from domain.utils.code import extract_code


def test_extract_code_normalizes_fc2_ppv_variants() -> None:
    assert extract_code("FC2-PPV-1234567") == "FC2-1234567"
    assert extract_code("FC2PPV1234567") == "FC2-1234567"
    assert extract_code("FC2 1234567") == "FC2-1234567"


def test_extract_code_keeps_regular_codes() -> None:
    assert extract_code("ABP-123") == "ABP-123"
    assert extract_code("ABP123") == "ABP-123"

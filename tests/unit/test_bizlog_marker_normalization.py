from __future__ import annotations

import pytest

from core.logging.bizlog import _normalize_bizlog_marker


@pytest.mark.parametrize(
    ("message", "marker", "expected"),
    [
        ("⚠️ 已配置", "⚠️", "⚠️ 已配置"),
        ("▶️ 开始", "▶️", "▶️ 开始"),
        ("ℹ️ 信息", "ℹ️", "ℹ️ 信息"),
    ],
)
def test_normalize_bizlog_marker_preserves_existing_emoji_marker(message: str, marker: str, expected: str) -> None:
    assert _normalize_bizlog_marker(message, marker) == expected

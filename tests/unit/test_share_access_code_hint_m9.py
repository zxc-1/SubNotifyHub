from __future__ import annotations

from tg_bot.features.share import resolve_no_tmdb


def test_bad_code_message_includes_reply_code_hint() -> None:
    """M9: 缺/错提取码的 fallback 文案必须明确告知用户可直接回复提取码自动补全。"""
    msg = resolve_no_tmdb._message_for_resolution_reason("share115_bad_code", {})
    assert msg is not None
    assert "直接回复提取码" in msg
    assert "10 分钟" in msg


def test_no_hints_message_includes_reply_code_hint() -> None:
    """M9: no_hints fallback 同样需要提取码回复引导。"""
    msg = resolve_no_tmdb._message_for_resolution_reason("no_hints", {})
    assert msg is not None
    assert "直接回复提取码" in msg
    assert "10 分钟" in msg

from __future__ import annotations

# Zero-width space used to break auto-forward / trigger keywords
_ZWS = "\u200b"


def break_forward_triggers(text: str) -> str:
    """Insert ZWS into a few common trigger phrases to avoid Forward auto forwarding loops."""
    if not text:
        return text

    # Keep the list minimal & stable; match original behavior.
    patterns = [
        "媒体库",
        "订阅",
        "新建订阅",
        "更新订阅",
        "执行订阅",
        "删除订阅",
        "MediaHelp",
    ]
    out = text
    for p in patterns:
        out = out.replace(p, p[0] + _ZWS + p[1:])
    return out


__all__ = ["break_forward_triggers"]

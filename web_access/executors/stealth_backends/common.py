from __future__ import annotations

ADULT_GATE_SELECTORS = (
    "a:has-text('If you are over 18')",
    "a:has-text('please click here')",
    "a:has-text('满18岁，请点此进入')",
)

_ADULT_GATE_MARKERS = (
    "满18岁，请点此进入",
    "if you are over 18",
    "please click here",
    "static/safe/js/web.js",
    'class="enter-btn"',
    "class='enter-btn'",
    "var safeid=",
)


def looks_like_adult_gate_payload(*, html: str | None, text: str | None, title: str | None) -> bool:
    haystack = " ".join(part for part in (html or "", text or "", title or "") if part).lower()
    return any(marker.lower() in haystack for marker in _ADULT_GATE_MARKERS)

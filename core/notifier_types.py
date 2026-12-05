"""Parse the configured notifier channel list once for every layer that needs it."""

from __future__ import annotations


def parse_notifier_types(settings) -> list[str]:
    raw = getattr(settings, "NOTIFIER_TYPES", "") or ""
    s = str(raw).strip()
    if not s:
        return []
    out: list[str] = []
    for part in s.split(","):
        k = str(part or "").strip().lower()
        if k:
            out.append(k)
    # De-dup while preserving order
    seen = set()
    uniq: list[str] = []
    for k in out:
        if k in seen:
            continue
        seen.add(k)
        uniq.append(k)
    return uniq

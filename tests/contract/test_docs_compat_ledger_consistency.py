from __future__ import annotations

from pathlib import Path

REMOVED_MARKERS = (
    "settings/_legacy_all.py",
    "core/logging_setup.py",
    "notifier/config.py",
)


def _load_active_ledger() -> str:
    return Path("docs/compatibility-debt-ledger.md").read_text(encoding="utf-8")


def test_active_ledger_does_not_re_describe_removed_entries_as_active() -> None:
    active = _load_active_ledger()
    assert "已删除" not in active
    assert "已退场" not in active
    for marker in REMOVED_MARKERS:
        assert marker not in active

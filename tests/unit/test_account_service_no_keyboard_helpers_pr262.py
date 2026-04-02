from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/account/service.py"


def test_account_service_source_no_longer_keeps_compat_keyboard_helpers() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert "def _kb_account" not in source
    assert "def _kb_back" not in source
    assert "def _menu_cb_prefix" not in source

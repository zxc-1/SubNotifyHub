from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/account/callbacks.py"


def test_account_callbacks_source_no_longer_keeps_service_module_helper() -> None:
    source = CALLBACKS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.account.service")' not in source
    assert "def _service_module" not in source

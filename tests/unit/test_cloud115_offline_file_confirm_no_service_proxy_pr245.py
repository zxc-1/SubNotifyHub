from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/offline_file_confirm.py"


def test_offline_file_confirm_source_drops_dead_service_proxy() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from . import service as core" not in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "_Cloud115ServiceProxy" not in source
    assert "core = _Cloud115ServiceProxy()" not in source

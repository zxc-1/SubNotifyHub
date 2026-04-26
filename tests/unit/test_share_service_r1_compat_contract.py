from __future__ import annotations

from pathlib import Path

SERVICE_PATH = Path("tg_bot/features/share/service.py")


def test_share_service_contract_stays_thin_and_does_not_grow_registry_or_owner_logic() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert "_EXPORT_MAP" in source
    assert "register_callbacks" not in source
    assert "register_commands" not in source
    assert "build_share_entry_trace" not in source

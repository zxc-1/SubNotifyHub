from __future__ import annotations

from pathlib import Path

from tests.unit.test_share_command_flow_delegate_pr49 import _load_command_flow_with_fake_modules

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/share/command_flow.py"


def test_share_command_flow_ignores_share_service_facade_for_share_code(monkeypatch) -> None:
    command_flow, modules = _load_command_flow_with_fake_modules(monkeypatch)

    modules.share_url.parse_share_url = lambda raw: (f"live:{raw}", None)
    modules.stale_service.parse_share_url = lambda raw: (f"stale:{raw}", None)

    assert command_flow._resolve_share_code("demo") == "live:demo"


def test_share_command_flow_source_does_not_keep_service_facade_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from . import service" not in source
    assert 'import_module("tg_bot.features.share.service")' not in source
    assert 'import_module("domain.share115.url")' in source

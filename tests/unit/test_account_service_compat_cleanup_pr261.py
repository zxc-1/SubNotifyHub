from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/account/service.py"


def test_account_service_source_is_thin_compat_layer_without_legacy_cloud115_helpers() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert "import re" not in source
    assert "from datetime import datetime" not in source
    assert "from integrations.cloud115.client import Cloud115Client" not in source
    assert "_SIZE_UNITS =" not in source
    assert "def _parse_size_to_bytes" not in source
    assert "def _fmt_bytes" not in source
    assert "def _deep_pick" not in source
    assert "def _extract_used_total" not in source
    assert "def _fmt_used_total" not in source
    assert "def _fmt_quota_packages" not in source
    assert "def _fmt_ts" not in source
    assert "async def _check_cloud115_login" not in source
    assert "return await _handlers_module().send_account_panel(" in source
    assert "return await _handlers_module().send_mediahelp_detail(" in source
    assert "return await _handlers_module().send_cloud115_detail(" in source
    assert "return await _callbacks_module().process_account_callback(cb)" in source

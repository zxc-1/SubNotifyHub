from __future__ import annotations

from pathlib import Path

from tests.unit.test_cloud115_service_live_exports_pr80 import (
    _load_cloud115_service_with_fake_modules,
)

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/cloud115/service.py"


def test_cloud115_service_r2_contract_has_no_dynamic_getattr_proxy() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert "from importlib import import_module" not in source
    assert "import_module(" not in source
    assert "def __getattr__(" not in source
    assert "__import__(" not in source
    assert "ModuleType" not in source
    assert "property(" not in source
    assert "__class__" not in source
    assert "sys.modules[__name__]" not in source


def test_cloud115_service_r2_contract_keeps_runtime_config_and_explicit_exports(monkeypatch) -> None:
    service, modules = _load_cloud115_service_with_fake_modules(monkeypatch)

    runtime_config = modules["integrations.cloud115.runtime_config"]
    assert runtime_config.calls == [
        {
            "qrcode_base_url": "https://example.invalid/cloud115_qrcode",
            "passport_base_url": "https://example.invalid/cloud115_passport",
            "referer_url": "https://example.invalid/cloud115_referer",
            "cloud115_timeout_s": 12.0,
            "http_default_timeout_s": 12.0,
            "retry_max_attempts": 3,
            "retry_backoff": 0.5,
        }
    ]

    assert service.QR_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_QR
    assert service._QR_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_QR
    assert service.tg_send_message is modules["ports.tg_bot_api"].tg_send_message
    assert service._persist_cloud115_cookie is modules["tg_bot.features.cloud115.persistence"]._persist_cloud115_cookie


def test_cloud115_service_r2_contract_keeps_prefix_exports_live(monkeypatch) -> None:
    service, modules = _load_cloud115_service_with_fake_modules(monkeypatch)

    modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_QR = "115qr-r2:"
    modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_COPY = "115copy-r2:"

    assert service.QR_CB_PREFIX == "115qr-r2:"
    assert service._QR_CB_PREFIX.startswith("115qr")
    assert service._QR_CB_PREFIX[:5] == "115qr"
    assert f"{service.COPY_CB_PREFIX}" == "115copy-r2:"
    assert format(service.COPY_CB_PREFIX) == "115copy-r2:"
    assert "{:>14}".format(service.COPY_CB_PREFIX) == format("115copy-r2:", ">14")
    assert list(service.COPY_CB_PREFIX) == list("115copy-r2:")

from __future__ import annotations

from pathlib import Path

from tests.unit.test_cloud115_package_live_exports_pr48 import (
    _load_cloud115_package_with_fake_modules,
)

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/cloud115/__init__.py"


def test_cloud115_package_r2_contract_has_no_dynamic_getattr_proxy() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from importlib import import_module" not in source
    assert "import_module(" not in source
    assert "def __getattr__(" not in source
    assert "__import__(" not in source
    assert "ModuleType" not in source
    assert "property(" not in source
    assert "__class__" not in source
    assert "sys.modules[__name__]" not in source


def test_cloud115_package_r2_contract_uses_explicit_canonical_bindings(monkeypatch) -> None:
    package, modules = _load_cloud115_package_with_fake_modules(monkeypatch)

    assert package._decode_wrapped_link is modules["tg_bot.features.cloud115.extract"]._decode_wrapped_link
    assert package._extract_cloud115_offline_urls is modules["tg_bot.features.cloud115.extract"]._extract_cloud115_offline_urls
    assert package.extract_cloud115_offline_urls is modules["tg_bot.features.cloud115.extract"].extract_cloud115_offline_urls
    assert package._persist_cloud115_cookie is modules["tg_bot.features.cloud115.persistence"]._persist_cloud115_cookie
    assert package._persist_cloud115_dir is modules["tg_bot.features.cloud115.persistence"]._persist_cloud115_dir
    assert package.QR_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_QR
    assert package._QR_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_QR
    assert package._process_115file_callback is modules["tg_bot.features.cloud115.offline_file_confirm"]._process_115file_callback


def test_cloud115_package_r2_contract_keeps_prefix_exports_live(monkeypatch) -> None:
    package, modules = _load_cloud115_package_with_fake_modules(monkeypatch)

    modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_QR = "115qr-r2:"
    modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_COPY = "115copy-r2:"

    assert package.QR_CB_PREFIX == "115qr-r2:"
    assert package._QR_CB_PREFIX.startswith("115qr")
    assert package._QR_CB_PREFIX[:5] == "115qr"
    assert f"{package.COPY_CB_PREFIX}" == "115copy-r2:"
    assert format(package.COPY_CB_PREFIX) == "115copy-r2:"
    assert "{:>14}".format(package.COPY_CB_PREFIX) == format("115copy-r2:", ">14")
    assert list(package.COPY_CB_PREFIX) == list("115copy-r2:")

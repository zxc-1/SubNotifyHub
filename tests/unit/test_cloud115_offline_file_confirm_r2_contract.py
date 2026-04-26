from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from tests.unit.test_cloud115_offline_file_confirm_live_prefix_pr81 import (
    _load_offline_file_confirm_with_fake_modules,
)

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/offline_file_confirm.py"


def test_offline_file_confirm_r2_contract_has_no_dynamic_getattr_proxy() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from importlib import import_module" not in source
    assert "import_module(" not in source
    assert "def __getattr__(" not in source
    assert "__import__(" not in source
    assert "ModuleType" not in source
    assert "property(" not in source
    assert "__class__" not in source
    assert "sys.modules[__name__]" not in source


def test_offline_file_confirm_r2_contract_uses_explicit_file_prefix_and_live_parser(monkeypatch) -> None:
    offline_file_confirm, callbacks_prefixes = _load_offline_file_confirm_with_fake_modules(monkeypatch)

    callbacks_prefixes.CBPrefix = SimpleNamespace(C115_FILE="115file-r2:")

    assert offline_file_confirm.FILE_CB_PREFIX == "115file-r2:"
    assert f"{offline_file_confirm.FILE_CB_PREFIX}" == "115file-r2:"
    assert format(offline_file_confirm.FILE_CB_PREFIX) == "115file-r2:"
    assert "{:>14}".format(offline_file_confirm.FILE_CB_PREFIX) == format("115file-r2:", ">14")
    assert f"{offline_file_confirm.FILE_CB_PREFIX}submit:token" == "115file-r2:submit:token"
    assert offline_file_confirm.FILE_CB_PREFIX.startswith("115file")
    assert offline_file_confirm.FILE_CB_PREFIX.split(":") == ["115file-r2", ""]
    assert offline_file_confirm.FILE_CB_PREFIX[:7] == "115file"
    assert list(offline_file_confirm.FILE_CB_PREFIX) == list("115file-r2:")
    assert offline_file_confirm._parse_cb("115file-r2:submit:token") == ("submit", "token")
    assert offline_file_confirm._parse_cb("115file:submit:token") == (None, None)

from __future__ import annotations

import json
from types import SimpleNamespace

from core.admin_auth import save_admin_credentials


def test_save_admin_credentials_supports_relative_filename(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    settings = SimpleNamespace(ADMIN_PASSWORD_FILE="admin.json")

    save_admin_credentials("admin", "hash-value", settings=settings, must_change_password=True)

    data = json.loads((tmp_path / "admin.json").read_text(encoding="utf-8"))
    assert data["username"] == "admin"
    assert data["password_hash"] == "hash-value"
    assert data["must_change_password"] is True
    assert isinstance(data.get("session_version"), str) and data["session_version"]

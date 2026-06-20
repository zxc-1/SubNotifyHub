from __future__ import annotations

import json
from types import SimpleNamespace

from core.admin_auth import save_admin_credentials


def test_save_admin_credentials_supports_basename_admin_password_file(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    settings = SimpleNamespace(ADMIN_PASSWORD_FILE="admin.json")

    session_version = save_admin_credentials(
        "admin",
        "hashed-password",
        settings=settings,
        must_change_password=True,
    )

    data = json.loads((tmp_path / "admin.json").read_text(encoding="utf-8"))
    assert session_version
    assert data["username"] == "admin"
    assert data["password_hash"] == "hashed-password"
    assert data["must_change_password"] is True

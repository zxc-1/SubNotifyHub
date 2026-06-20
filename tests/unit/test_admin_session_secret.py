from __future__ import annotations

from types import SimpleNamespace

import pytest

from bootstrap import bootstrap_app_factory
from core.exceptions.base import ConfigurationError


def test_admin_session_secret_fails_fast_when_generated_secret_cannot_persist(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(bootstrap_app_factory, "get_settings", lambda: SimpleNamespace(ADMIN_SESSION_SECRET=""))
    monkeypatch.setattr(bootstrap_app_factory, "get_admin_session_secret_path", lambda: tmp_path / ".admin_session_secret")
    monkeypatch.setattr(bootstrap_app_factory, "_read_admin_session_secret", lambda _path: None)
    monkeypatch.setattr(bootstrap_app_factory, "_write_new_admin_session_secret", lambda _path, _secret: None)

    with pytest.raises(ConfigurationError, match="admin session secret"):
        bootstrap_app_factory._get_or_create_admin_session_secret()

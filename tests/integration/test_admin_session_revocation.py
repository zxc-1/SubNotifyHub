from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from core.admin_auth import hash_password
from core.bootstrap import create_app
from settings.runtime import reload_settings
from tests.helpers.testclient_sessions import session_client_pair

pytestmark = pytest.mark.filterwarnings("error::pytest.PytestUnhandledThreadExceptionWarning")


def test_reset_password_revokes_other_admin_sessions(monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_INITIAL_PASSWORD", "initial-admin-password")
    reload_settings()

    app = create_app()

    with session_client_pair(app) as (first, second):
        for client in (first, second):
            login = client.post(
                "/admin/login",
                json={"username": "admin", "password": "initial-admin-password"},
            )
            assert login.status_code == 200, login.text

        before = second.get("/admin/api/config/test/notifier")
        assert before.status_code == 200, before.text

        reset = first.post("/admin/reset-password")
        assert reset.status_code == 200, reset.text

        current = first.get("/admin/api/config/test/notifier")
        assert current.status_code == 200, current.text

        after = second.get("/admin/api/config/test/notifier")
        assert after.status_code == 401, after.text


def test_reset_password_revokes_stale_admin_spa_page_session(monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_INITIAL_PASSWORD", "initial-admin-password")
    reload_settings()

    app = create_app()

    with session_client_pair(app) as (first, second):
        for client in (first, second):
            login = client.post(
                "/admin/login",
                json={"username": "admin", "password": "initial-admin-password"},
            )
            assert login.status_code == 200, login.text

        reset = first.post("/admin/reset-password")
        assert reset.status_code == 200, reset.text

        stale_home = second.get("/admin", follow_redirects=False)
        assert stale_home.status_code == 302, stale_home.text
        assert stale_home.headers["location"] == "/admin/login"


def test_login_fails_closed_when_session_version_backfill_cannot_persist(monkeypatch, tmp_path) -> None:
    password_file = tmp_path / "admin.json"
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(password_file))
    monkeypatch.setenv("ADMIN_INITIAL_PASSWORD", "initial-admin-password")
    reload_settings()

    password_file.write_text(
        json.dumps(
            {
                "username": "admin",
                "password_hash": hash_password("initial-admin-password"),
                "must_change_password": False,
            }
        ),
        encoding="utf-8",
    )

    from services.admin_auth import usecases as admin_auth_usecases

    def _raise_on_backfill(*_args, **_kwargs):
        raise OSError("credentials file is read-only")

    monkeypatch.setattr(admin_auth_usecases, "save_admin_credentials", _raise_on_backfill)

    app = create_app()

    with TestClient(app) as client:
        login = client.post(
            "/admin/login",
            json={"username": "admin", "password": "initial-admin-password"},
        )

        assert login.status_code == 500, login.text
        protected = client.get("/admin/api/config/test/notifier")
        assert protected.status_code == 401, protected.text

"""Unit tests for config export/import HTTP route endpoints.

**Feature: config-secret-migration**

Tests for:
- POST /admin/api/config/export : masked plaintext envelope without secrets;
  passphrase-encrypted envelope with secrets; secrets without passphrase -> 400.
- POST /admin/api/config/import : accepts plaintext envelope directly;
  decrypts encrypted envelope with passphrase before importing.
- Auth dependency present on both endpoints.
"""

from __future__ import annotations

import asyncio
import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def run_async(coro):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _mock_settings():
    return SimpleNamespace(
        EMBY_BASE_URL="http://emby.local:8096",
        EMBY_API_KEY="abcdefghijklmnop",
        TG_BOT_TOKEN="1234567890:secrettoken",
        HDHIVE_ACCOUNTS='[{"username":"alice","password":"p@ssw0rd"}]',
    )


class TestExportEndpoint:
    def test_export_without_secrets_and_passphrase_is_masked_plaintext(self):
        with patch("admin.routes_config.get_settings", return_value=_mock_settings()):
            from admin.routes_config import export_admin_config

            req = MagicMock()
            req.json = AsyncMock(return_value={"include_secrets": False})
            result = run_async(export_admin_config(req, user="admin"))

        assert result["ok"] is True
        assert result["encrypted"] is False
        assert result["payload"]["meta"]["kind"] == "config-export"
        assert result["payload"]["config"]["settings"]["emby_api_key"] == "abcd****mnop"

    @pytest.mark.parametrize("body", [{}, {"passphrase": ""}, {"passphrase": "   "}, {"passphrase": None}])
    def test_export_with_secrets_requires_passphrase(self, body):
        from fastapi import HTTPException

        from admin.routes_config import export_admin_config

        req = MagicMock()
        req.json = AsyncMock(return_value={"include_secrets": True, **body})
        with patch("admin.routes_config._build_admin_config_usecase") as mk:
            mk.return_value.export_config = AsyncMock(return_value={"ok": True, "meta": {}, "config": {}})
            with pytest.raises(HTTPException) as ei:
                run_async(export_admin_config(req, user="admin"))

        assert ei.value.status_code == 400
        assert ei.value.detail == "含密钥导出必须设置口令"
        mk.return_value.export_config.assert_not_awaited()

    def test_export_with_secrets_without_passphrase_returns_error_envelope(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from admin import routes_config
        from admin.routes_base import get_admin_user
        from bootstrap.http_errors import register_exception_handlers
        from settings.runtime import get_settings

        app = FastAPI()
        register_exception_handlers(app=app, settings=get_settings())
        app.include_router(routes_config.router)
        app.dependency_overrides[get_admin_user] = lambda: "admin"

        with TestClient(app) as client:
            response = client.post("/admin/api/config/export", json={"include_secrets": True, "passphrase": " "})

        assert response.status_code == 400
        body = response.json()
        assert body["success"] is False
        assert body["error"]["message"] == "含密钥导出必须设置口令"

    def test_export_encrypted_with_passphrase(self):
        with patch("admin.routes_config.get_settings", return_value=_mock_settings()):
            from admin.routes_config import export_admin_config

            req = MagicMock()
            req.json = AsyncMock(return_value={"include_secrets": True, "passphrase": "my-strong-pass"})
            result = run_async(export_admin_config(req, user="admin"))

        assert result["ok"] is True
        assert result["encrypted"] is True
        env = result["payload"]
        assert env["alg"] == "AES-256-GCM"
        # plaintext secret must NOT leak into the encrypted envelope
        import json as _json

        assert "abcdefghijklmnop" not in _json.dumps(env)

    def test_export_requires_auth(self):
        from admin.routes_config import export_admin_config

        params = list(inspect.signature(export_admin_config).parameters.keys())
        assert "user" in params


class TestImportEndpoint:
    def test_import_plaintext_envelope(self):
        captured = {}

        async def _fake_import(payload, *, app, user):
            captured["payload"] = payload
            return {
                "ok": True,
                "flash": {"title": "已保存", "body": "ok"},
                "ignored_fields": ["cloud115.removed_field"],
            }

        with patch("admin.routes_config._build_admin_config_usecase") as mk:
            mk.return_value.import_config = AsyncMock(side_effect=_fake_import)
            from admin.routes_config import import_admin_config

            req = MagicMock()
            req.json = AsyncMock(
                return_value={
                    "file": {"meta": {"kind": "config-export"}, "config": {"settings": {"emby_api_key": "k"}}},
                }
            )
            result = run_async(import_admin_config(req, user="admin"))

        assert result["ok"] is True
        assert result["ignored_fields"] == ["cloud115.removed_field"]
        assert captured["payload"]["config"]["settings"]["emby_api_key"] == "k"

    def test_import_decrypts_encrypted_envelope(self):
        from services.admin_config.secret_box import encrypt_json

        original = {"meta": {"kind": "config-export"}, "config": {"settings": {"emby_api_key": "secret-key"}}}
        encrypted = encrypt_json(original, "pass123")
        captured = {}

        async def _fake_import(payload, *, app, user):
            captured["payload"] = payload
            return {"ok": True}

        with patch("admin.routes_config._build_admin_config_usecase") as mk:
            mk.return_value.import_config = AsyncMock(side_effect=_fake_import)
            from admin.routes_config import import_admin_config

            req = MagicMock()
            req.json = AsyncMock(return_value={"file": encrypted, "passphrase": "pass123"})
            result = run_async(import_admin_config(req, user="admin"))

        assert result["ok"] is True
        assert captured["payload"]["config"]["settings"]["emby_api_key"] == "secret-key"

    def test_import_wrong_passphrase_returns_400(self):
        from fastapi import HTTPException

        from services.admin_config.secret_box import encrypt_json

        encrypted = encrypt_json({"meta": {"kind": "config-export"}, "config": {}}, "right-pass")

        from admin.routes_config import import_admin_config

        req = MagicMock()
        req.json = AsyncMock(return_value={"file": encrypted, "passphrase": "wrong-pass"})
        with pytest.raises(HTTPException) as ei:
            run_async(import_admin_config(req, user="admin"))
        assert ei.value.status_code == 400

    def test_import_requires_auth(self):
        params = list(inspect.signature(import_admin_config).parameters.keys())
        assert "user" in params


# import at module level for the auth-signature test above
from admin.routes_config import import_admin_config  # noqa: E402

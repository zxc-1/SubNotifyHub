"""Unit tests for config export/import HTTP route endpoints.

**Feature: config-secret-migration**

Tests for:
- POST /admin/api/config/export : plaintext envelope when no passphrase;
  passphrase-encrypted envelope when passphrase given.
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
    def test_export_plaintext_without_passphrase(self):
        with patch("admin.routes_config.get_settings", return_value=_mock_settings()):
            from admin.routes_config import export_admin_config

            req = MagicMock()
            req.json = AsyncMock(return_value={"include_secrets": True})
            result = run_async(export_admin_config(req, user="admin"))

        assert result["ok"] is True
        assert result["encrypted"] is False
        assert result["payload"]["meta"]["kind"] == "config-export"
        assert result["payload"]["config"]["settings"]["emby_api_key"] == "abcdefghijklmnop"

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

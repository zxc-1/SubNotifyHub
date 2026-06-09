"""Unit tests for config secret_box: passphrase-based AES-256-GCM encryption.

**Feature: config-secret-migration**

Tests for:
- encrypt_json / decrypt_json roundtrip
- wrong passphrase rejection (GCM auth)
- tampered ciphertext detection
- fresh salt/nonce per encryption
"""

import pytest

from services.admin_config.secret_box import (
    BadPassphraseError,
    decrypt_json,
    encrypt_json,
)


class TestEncryptDecryptRoundtrip:
    def test_roundtrip_preserves_object(self):
        obj = {"config": {"emby": {"api_key": "real-secret-123"}, "telegram": {"bot_token": "t0ken"}}}
        cipher = encrypt_json(obj, "correct horse battery staple")
        restored = decrypt_json(cipher, "correct horse battery staple")
        assert restored == obj

    def test_cipher_structure(self):
        cipher = encrypt_json({"a": 1}, "pw")
        assert cipher["alg"] == "AES-256-GCM"
        assert cipher["kdf"] == "PBKDF2-HMAC-SHA256"
        assert isinstance(cipher["iters"], int) and cipher["iters"] >= 100_000
        for key in ("salt", "nonce", "ciphertext", "tag"):
            assert isinstance(cipher[key], str) and cipher[key]

    def test_ciphertext_is_not_plaintext(self):
        secret = "super-secret-token-value"
        cipher = encrypt_json({"k": secret}, "pw")
        assert secret not in cipher["ciphertext"]


class TestWrongPassphrase:
    def test_wrong_passphrase_raises(self):
        cipher = encrypt_json({"k": "v"}, "right-pass")
        with pytest.raises(BadPassphraseError):
            decrypt_json(cipher, "wrong-pass")


class TestTamperDetection:
    def test_tampered_ciphertext_raises(self):
        cipher = encrypt_json({"k": "value-here"}, "pw")
        import base64

        raw = bytearray(base64.b64decode(cipher["ciphertext"]))
        raw[0] ^= 0x01
        cipher["ciphertext"] = base64.b64encode(bytes(raw)).decode("ascii")
        with pytest.raises(BadPassphraseError):
            decrypt_json(cipher, "pw")


class TestFreshness:
    def test_salt_and_nonce_differ_each_call(self):
        c1 = encrypt_json({"k": "v"}, "pw")
        c2 = encrypt_json({"k": "v"}, "pw")
        assert c1["salt"] != c2["salt"]
        assert c1["nonce"] != c2["nonce"]
        assert c1["ciphertext"] != c2["ciphertext"]

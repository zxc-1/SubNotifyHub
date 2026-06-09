"""Passphrase-based AES-256-GCM encryption for config export/import.

口令加密配置导出文件：用 PBKDF2-HMAC-SHA256 从口令派生 256-bit 密钥，
再用 AES-256-GCM 认证加密 JSON 对象。GCM 的认证标签让口令错误或密文被
篡改时解密自动失败（抛 BadPassphraseError），无需额外校验。

零新增依赖：复用已有的 pycryptodome（AES-GCM）+ 标准库 hashlib（PBKDF2）。
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from typing import Any

from Crypto.Cipher import AES

_PBKDF2_ITERS = 200_000
_SALT_BYTES = 16
_NONCE_BYTES = 12
_KEY_BYTES = 32  # AES-256

_ALG = "AES-256-GCM"
_KDF = "PBKDF2-HMAC-SHA256"


class BadPassphraseError(Exception):
    """口令错误或密文被篡改：GCM 认证失败时抛出。"""


def _b64e(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.b64decode(text)


def _derive_key(passphrase: str, salt: bytes, iters: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, iters, dklen=_KEY_BYTES)


def encrypt_json(obj: Any, passphrase: str) -> dict[str, Any]:
    """把任意 JSON 可序列化对象用口令加密为信封 dict。

    每次调用使用全新随机 salt 和 nonce，相同明文+口令也产生不同密文。
    """
    plaintext = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    salt = secrets.token_bytes(_SALT_BYTES)
    nonce = secrets.token_bytes(_NONCE_BYTES)
    key = _derive_key(passphrase, salt, _PBKDF2_ITERS)

    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    ciphertext, tag = cipher.encrypt_and_digest(plaintext)

    return {
        "alg": _ALG,
        "kdf": _KDF,
        "iters": _PBKDF2_ITERS,
        "salt": _b64e(salt),
        "nonce": _b64e(nonce),
        "ciphertext": _b64e(ciphertext),
        "tag": _b64e(tag),
    }


def decrypt_json(envelope: dict[str, Any], passphrase: str) -> Any:
    """用口令解密 encrypt_json 产生的信封，还原原始对象。

    口令错误或密文/标签被篡改时抛 BadPassphraseError。
    """
    try:
        salt = _b64d(envelope["salt"])
        nonce = _b64d(envelope["nonce"])
        ciphertext = _b64d(envelope["ciphertext"])
        tag = _b64d(envelope["tag"])
        iters = int(envelope.get("iters") or _PBKDF2_ITERS)
    except (KeyError, TypeError, ValueError, base64.binascii.Error) as e:
        raise BadPassphraseError("加密信封格式无效") from e

    key = _derive_key(passphrase, salt, iters)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    try:
        plaintext = cipher.decrypt_and_verify(ciphertext, tag)
    except ValueError as e:
        raise BadPassphraseError("口令错误或文件已损坏/被篡改") from e

    return json.loads(plaintext.decode("utf-8"))


__all__ = ["BadPassphraseError", "encrypt_json", "decrypt_json"]

"""HDHive signed API helpers.

Current HDHive customer APIs require X-HDH-* request signatures. The browser
implements this in a small WASM module. The algorithm is X25519 + HKDF-SHA256 +
HMAC-SHA256 and is reproduced here with existing pycryptodome runtime deps.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from typing import Any

import httpx
from Crypto.Hash import SHA256
from Crypto.Protocol import DH
from Crypto.Protocol.KDF import HKDF

from .constants import HDHIVE_BASE_URL

HDHIVE_SIGN_INFO = b"hdh/v1"
HDHIVE_SIGN_KID = "1"


@dataclass(frozen=True)
class HDHiveSecureSession:
    cid: str
    signing_key: bytes
    expires_at: int


def generate_x25519_private_key() -> bytes:
    return secrets.token_bytes(32)


def x25519_public_key(private_key: bytes) -> bytes:
    return DH.import_x25519_private_key(private_key).public_key().export_key(format="raw")


def derive_hdhive_signing_key(*, private_key: bytes, server_pub: bytes, cid: str) -> bytes:
    """Return the request-signing HMAC key derived by HDHive WASM.

    WASM-compatible derivation:
      shared = X25519(client_private, server_public)
      okm = HKDF-SHA256(shared, length=64, salt=cid, info=b"hdh/v1")
      request signing key = okm[32:64]
    """

    client_key = DH.import_x25519_private_key(private_key)
    server_key = DH.import_x25519_public_key(server_pub)
    shared = DH.key_agreement(static_priv=client_key, static_pub=server_key, kdf=lambda z: z)
    okm = HKDF(shared, 64, cid.encode("utf-8"), SHA256, context=HDHIVE_SIGN_INFO)
    return bytes(okm[32:64])


def build_hdhive_signing_message(*, method: str, path: str, ts: str, nonce: str, body: bytes, cid: str, user_id: str) -> bytes:
    body_hash = hashlib.sha256(body).hexdigest()
    parts = [method.upper(), path, ts, nonce, body_hash, cid, str(user_id or "0"), HDHIVE_SIGN_KID]
    return "\n".join(parts).encode("utf-8")


def sign_hdhive_request(*, signing_key: bytes, method: str, path: str, ts: str, nonce: str, body: bytes, cid: str, user_id: str) -> str:
    message = build_hdhive_signing_message(method=method, path=path, ts=ts, nonce=nonce, body=body, cid=cid, user_id=user_id)
    return hmac.new(signing_key, message, hashlib.sha256).hexdigest()


def _ua_fingerprint(*, user_agent: str, accept_language: str) -> str:
    return hashlib.sha256(f"{user_agent}|{accept_language}".encode("utf-8")).hexdigest()


def handshake_secure_session(
    *,
    client: httpx.Client,
    user_agent: str,
    accept_language: str,
    bind_token: str = "",
) -> HDHiveSecureSession:
    private_key = generate_x25519_private_key()
    payload = {
        "client_pub": __import__("base64").b64encode(x25519_public_key(private_key)).decode("ascii"),
        "ua_fingerprint": _ua_fingerprint(user_agent=user_agent, accept_language=accept_language),
        "ts": int(time.time() * 1000),
        "bind_token": bind_token,
    }
    response = client.post(f"{HDHIVE_BASE_URL}/api/public/security/session/handshake", json=payload)
    data: Any = response.json()
    if response.status_code >= 400 or not isinstance(data, dict) or data.get("success") is not True:
        raise RuntimeError(f"hdhive_secure_handshake_failed:{response.status_code}:{data}")
    session_data = data.get("data") if isinstance(data.get("data"), dict) else {}
    cid = str(session_data.get("cid") or "")
    server_pub_raw = str(session_data.get("server_pub") or "")
    expires_at = int(session_data.get("expires_at") or 0)
    if not cid or not server_pub_raw:
        raise RuntimeError("hdhive_secure_handshake_invalid_response")
    server_pub = __import__("base64").b64decode(server_pub_raw)
    return HDHiveSecureSession(cid=cid, signing_key=derive_hdhive_signing_key(private_key=private_key, server_pub=server_pub, cid=cid), expires_at=expires_at)


def signed_request_headers(*, session: HDHiveSecureSession, method: str, path: str, body: bytes, user_id: str) -> dict[str, str]:
    ts = str(int(time.time() * 1000))
    nonce = secrets.token_hex(16)
    sig = sign_hdhive_request(signing_key=session.signing_key, method=method, path=path, ts=ts, nonce=nonce, body=body, cid=session.cid, user_id=user_id)
    return {
        "X-HDH-Cid": session.cid,
        "X-HDH-TS": ts,
        "X-HDH-Nonce": nonce,
        "X-HDH-Sig": sig,
        "X-HDH-Kid": HDHIVE_SIGN_KID,
    }

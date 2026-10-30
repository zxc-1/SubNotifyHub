from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import tempfile
from typing import Optional, Tuple

from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from settings.runtime import get_settings

biz = get_biz_logger(__name__)

ADMIN_SESSION_VERSION_RECORD_KEY = "session_version"
ADMIN_SESSION_VERSION_SESSION_KEY = "admin_session_version"


def generate_random_password(length: int = 8) -> str:
    """Generate an admin password (avoid confusing glyphs like O/0, l/1)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def generate_admin_session_version() -> str:
    """Generate an opaque admin-session generation token."""
    return secrets.token_urlsafe(24)


def admin_session_version_from_record(record: Optional[dict]) -> str:
    if not isinstance(record, dict):
        return ""
    return str(record.get(ADMIN_SESSION_VERSION_RECORD_KEY) or "").strip()


def _get_legacy_salt() -> str:
    """Legacy salt source (kept for backward compatibility)."""
    settings = get_settings()
    return settings.ADMIN_SESSION_SECRET or "emby-notifier-admin-default-salt"


_PBKDF2_PREFIX = "pbkdf2_sha256"
_PBKDF2_SALT_BYTES = 16


def _pbkdf2_iters_default() -> int:
    """Read ADMIN_PBKDF2_ITERATIONS safely.

    Value is provided via Settings (ENV > .env > DEFAULT).
    Invalid values fall back to default in settings source; we still clamp here
    for safety.
    """
    settings = get_settings()
    try:
        v = int(getattr(settings, "ADMIN_PBKDF2_ITERATIONS", 210000) or 210000)
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(f"PBKDF2 迭代次数读取失败，使用默认值：原因={type(e).__name__}")
        v = 210000
    v = max(100_000, v)
    return min(2_000_000, v)


def hash_password(plain: str) -> str:
    """Hash password using PBKDF2-HMAC-SHA256.

    Stored format:
        pbkdf2_sha256$<iters>$<salt_hex>$<digest_hex>

    No extra dependencies required (stdlib only).
    """
    salt = secrets.token_bytes(_PBKDF2_SALT_BYTES)
    iters = _pbkdf2_iters_default()
    dk = hashlib.pbkdf2_hmac("sha256", plain.encode("utf-8"), salt, iters)
    return f"{_PBKDF2_PREFIX}${iters}${salt.hex()}${dk.hex()}"


def _hash_password_legacy_sha256(plain: str) -> str:
    """Legacy sha256(salt + password)."""
    salt = _get_legacy_salt()
    data = (salt + plain).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def is_legacy_hash(hashed: str) -> bool:
    if not isinstance(hashed, str) or not hashed:
        return False
    if hashed.startswith(_PBKDF2_PREFIX + "$"):
        return False
    # legacy is a bare sha256 hex
    return len(hashed) == 64 and all(c in "0123456789abcdef" for c in hashed.lower())


def is_supported_hash(hashed: str) -> bool:
    """存下来的密码哈希是不是认得的格式（PBKDF2 或旧版 sha256）；认不出说明凭据文件坏了，不是密码错。"""
    if is_legacy_hash(hashed):
        return True
    if not isinstance(hashed, str) or not hashed.startswith(_PBKDF2_PREFIX + "$"):
        return False
    parts = hashed.split("$")
    if len(parts) != 4:
        return False
    _, iters_s, salt_hex, dk_hex = parts
    try:
        bytes.fromhex(salt_hex)
        bytes.fromhex(dk_hex)
    except ValueError:
        return False
    return iters_s.isascii() and iters_s.isdigit() and int(iters_s) > 0 and bool(salt_hex) and bool(dk_hex)


def dummy_hash_like(hashed: str) -> str:
    """和 hashed 同一种算法、同样代价的假哈希（不会和任何密码匹配）。

    管理后台登录用户名错时拿它跑一遍 verify_password，耗时和密码错一样，区分不出用户名对不对。
    PBKDF2 按 hashed 里存的迭代次数和盐长度造（不按当前设置），旧版 sha256 造同长度的；认不出的格式原样返回，走同一条失败路径。
    """
    if isinstance(hashed, str) and hashed.startswith(_PBKDF2_PREFIX + "$"):
        parts = hashed.split("$")
        if len(parts) == 4:
            _, iters_s, salt_hex, dk_hex = parts
            return f"{_PBKDF2_PREFIX}${iters_s}${'0' * len(salt_hex)}${'0' * len(dk_hex)}"
    if is_legacy_hash(hashed):
        return "0" * 64
    return hashed


def verify_password(plain: str, hashed: str) -> bool:
    """Verify password against stored hash (supports legacy sha256 and new PBKDF2)."""
    try:
        if not hashed:
            return False

        if hashed.startswith(_PBKDF2_PREFIX + "$"):
            # pbkdf2_sha256$iters$salt_hex$dk_hex
            parts = hashed.split("$")
            if len(parts) != 4:
                return False
            _, iters_s, salt_hex, dk_hex = parts
            iters = int(iters_s)
            salt = bytes.fromhex(salt_hex)
            dk_expected = bytes.fromhex(dk_hex)
            dk = hashlib.pbkdf2_hmac("sha256", plain.encode("utf-8"), salt, iters)
            return hmac.compare_digest(dk, dk_expected)

        # legacy
        legacy = _hash_password_legacy_sha256(plain)
        return hmac.compare_digest(legacy, hashed)
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(f"密码验证失败：hashed={hashed[:20] if hashed else None}...，原因={type(e).__name__}")
        return False


def load_admin_record(settings=None) -> Optional[dict]:
    """Load admin record from ADMIN_PASSWORD_FILE.

    Returns dict: {username, password_hash, must_change_password?, session_version?}
    """
    if settings is None:
        settings = get_settings()
    path = settings.ADMIN_PASSWORD_FILE
    if not path:
        return None
    if not os.path.exists(path):
        return None
    try:
        biz.detail("加载管理员凭证文件", stage="admin_auth", 路径=str(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
        biz.warn_once(
            f"管理员凭证文件加载失败：路径={path}。建议：请检查文件是否存在、JSON 格式是否正确以及进程是否有读取权限；必要时重新生成凭证文件。",
            exc=e,
        )
        raise ConfigurationError(f"admin credentials file invalid: {path}") from e
    if not isinstance(data, dict):
        raise ConfigurationError(f"admin credentials file invalid: {path}")
    username = data.get("username")
    password_hash = data.get("password_hash")
    if not username or not password_hash:
        raise ConfigurationError(f"admin credentials file missing required fields: {path}")
    if "must_change_password" not in data:
        data["must_change_password"] = False
    return data


def load_admin_credentials(settings=None) -> Optional[Tuple[str, str]]:
    rec = load_admin_record(settings=settings)
    if not rec:
        return None
    username = str(rec.get("username") or "")
    password_hash = str(rec.get("password_hash") or "")
    if not username or not password_hash:
        return None
    return username, password_hash


def save_admin_credentials(  # noqa: C901  # modularity: ignore
    username: str,
    password_hash: str,
    settings=None,
    must_change_password: Optional[bool] = None,
) -> str:
    """Write admin credentials to ADMIN_PASSWORD_FILE."""
    if settings is None:
        settings = get_settings()
    path = settings.ADMIN_PASSWORD_FILE
    if not path:
        raise ConfigurationError("ADMIN_PASSWORD_FILE 未配置")

    dirn = os.path.dirname(path) or "."
    os.makedirs(dirn, exist_ok=True)

    existing = None
    if os.path.exists(path):
        try:
            biz.detail("读取现有管理员凭证文件", stage="admin_auth", 路径=str(path))
            with open(path, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except (OSError, json.JSONDecodeError, ValueError) as e:
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：管理员凭证文件读取失败（已忽略）：路径={path}，原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
            existing = None

    if must_change_password is None:
        if isinstance(existing, dict) and "must_change_password" in existing:
            must_change_password = bool(existing.get("must_change_password"))
        else:
            must_change_password = False

    session_version = generate_admin_session_version()

    data = {
        "username": username,
        "password_hash": password_hash,
        "must_change_password": bool(must_change_password),
        ADMIN_SESSION_VERSION_RECORD_KEY: session_version,
    }

    # Atomic write: avoids file corruption under concurrent writers (e.g., multi-worker startup).
    biz.ok(f"保存管理员凭证文件：{path}（密码已隐藏）")
    tmp_fd = None
    tmp_path = None
    try:
        tmp_fd, tmp_path = tempfile.mkstemp(prefix=".admin_auth.", suffix=".tmp", dir=dirn)
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            tmp_fd = None
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        try:
            os.chmod(tmp_path, 0o600)
        except (OSError, AttributeError) as e:
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：临时文件权限设置失败（已忽略）：路径={tmp_path}，原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
        os.replace(tmp_path, path)
        tmp_path = None
        try:
            os.chmod(path, 0o600)
        except (OSError, AttributeError) as e:
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：凭证文件权限设置失败（已忽略）：路径={path}，原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
    finally:
        if tmp_fd is not None:
            try:
                os.close(tmp_fd)
            except OSError as e:
                biz.warn_once(
                    f"⚠️ 非关键异常已忽略：临时文件描述符关闭失败（已忽略）：fd={tmp_fd}，原因={type(e).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )
        if tmp_path:
            try:
                os.remove(tmp_path)
            except OSError as e:
                biz.warn_once(
                    f"⚠️ 非关键异常已忽略：临时文件删除失败（已忽略）：路径={tmp_path}，原因={type(e).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )
    return session_version

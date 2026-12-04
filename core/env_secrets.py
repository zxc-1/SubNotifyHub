"""`.env` 里的账号密码、Token、Cookie、API Key 就地加密（AES-256-GCM）。

密文仍放在原来的键上：KEY=enc:v1:<key_id>:<base64url(nonce‖ciphertext‖tag)>，AAD 绑定键名，
挪到别的键上解不开。密钥默认在 .env 同目录的 <文件名>.key（JSON，0600），可用 ENV_SECRETS_KEY_FILE 改位置。
写入时在 core/storage/env_store.update_env_file 里加密；读取时在 Settings 的 before 校验里解密，
读取方照旧用 get_settings()。设计见 docs/superpowers/specs/2026-10-30-env-credentials-encryption-design.md。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import secrets
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from Crypto.Cipher import AES

from core.env_utils import env_str
from core.logging import get_biz_logger
from core.runtime_env import get_env_path

biz = get_biz_logger(__name__)

# 账号密码、Token、Cookie、API Key：拿到就能登录或调用对应服务。
# 往这里加键前先确认：读取方都走 get_settings()（不直接读 .env 原文）；配置页以外的写入方
# 看 update_env_file 的返回值（密钥丢了时它返回 False，不抛异常）。
# 不含 CD2_API_KEY：废弃别名，只从进程环境变量读。
SEALED_ENV_KEYS: tuple[str, ...] = (
    "HDHIVE_ACCOUNTS",
    "HDHIVE_PASSWORD",
    "MEDIAHELP_LOGIN_PASSWORD",
    "MEDIAHELP_TOKEN",
    "CRAWLER_DELIVER_CD2_PASSWORD",
    "CRAWLER_DELIVER_CD2_TOKEN",
    "CRAWLER_DELIVER_CD2_WEBHOOK_SECRET",
    "EMBY_API_KEY",
    "TMDB_API_KEY",
    "WEBHOOK_SECRET",
    "METRICS_TOKEN",
    "TG_BOT_TOKEN",
    "TG_BOT_WEBHOOK_SECRET",
    "CLOUD115_COOKIE",
    "CLOUD115_OPEN_ACCESS_TOKEN",
    "CLOUD115_OPEN_REFRESH_TOKEN",
    "FORWARD_BRIDGE_TOKEN",
)

_PREFIX = "enc:v1:"
_AAD_DOMAIN = "subnotifyhub-env-secret-v1"
_KEY_FILE_VERSION = 1
_KEY_BYTES = 32
_NONCE_BYTES = 12
_TAG_BYTES = 16
_RECOVERY_HINT = "处理：从备份恢复密钥文件；或在配置页把这些值一起重新填写后保存；或运行 python -m tools.env_secrets drop-unreadable --apply 删掉解不开的值。"


class EnvSecretError(Exception):
    """加解密失败。不继承 RuntimeError/OSError，免得被当成普通写入失败吞掉：
    update_env_file 默认记警告、返回 False；配置页保存传 raise_secret_errors=True 拿到原因。"""


class EnvSecretKeyMissingError(EnvSecretError):
    """密钥文件不存在。"""


class EnvSecretKeyInvalidError(EnvSecretError):
    """密钥文件读不了或内容不对。"""


class EnvSecretUnreadableError(EnvSecretError):
    """密文解不开：密钥对不上、密文被改或格式不对。"""


def key_path_for(env_file: Path) -> Path:
    """默认放在 .env 旁边，跟着 ENV_PATH 走：/data/.env → /data/.env.key。

    设了 ENV_SECRETS_KEY_FILE 就用它：想把密钥放在另一个持久卷里、和 .env 分开备份时用。
    """
    override = env_str("ENV_SECRETS_KEY_FILE", "").strip()
    if override:
        return Path(override).expanduser()
    env_file = Path(env_file)
    return env_file.parent / (env_file.name + ".key")


def default_key_path() -> Path:
    return key_path_for(get_env_path())


def _same_filesystem(a: Path, b: Path) -> bool:
    try:
        return a.stat().st_dev == b.stat().st_dev
    except OSError:
        # .env 还没创建：第一次写时就建在这个目录里，不存在单独挂载
        return True


def env_seal_blocked_reason(env_file: Path) -> str:
    """不能加密时返回原因，能加密返回空串。

    .env 被单独挂载成一个文件（和所在目录不在同一个文件系统）时，旁边的密钥文件在容器重建后会丢，
    之后这些密文就解不开了，所以宁可明文。设了 ENV_SECRETS_KEY_FILE 就按用户指定的位置放，不判断。
    """
    if env_str("ENV_SECRETS_KEY_FILE", "").strip():
        return ""
    env_file = Path(env_file)
    if _same_filesystem(env_file, env_file.parent):
        return ""
    return f"{env_file} 是单独挂载的文件，旁边的密钥文件在容器重建后会丢"


def is_sealed(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(_PREFIX)


def _key_id(key: bytes) -> str:
    return hashlib.sha256(key).hexdigest()[:16]


def _aad(env_key: str) -> bytes:
    return f"{_AAD_DOMAIN}\0{env_key}".encode("utf-8")


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _seal(env_key: str, plaintext: str, key: bytes) -> str:
    nonce = secrets.token_bytes(_NONCE_BYTES)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce, mac_len=_TAG_BYTES)
    cipher.update(_aad(env_key))
    ciphertext, tag = cipher.encrypt_and_digest(plaintext.encode("utf-8"))
    return f"{_PREFIX}{_key_id(key)}:{_b64e(nonce + ciphertext + tag)}"


def _open(env_key: str, token: str, key: bytes) -> str:
    key_id, sep, body = token[len(_PREFIX) :].partition(":")
    if not sep or not body:
        raise EnvSecretUnreadableError("密文格式不对")
    if key_id != _key_id(key):
        raise EnvSecretUnreadableError("密文不是用当前密钥加密的")
    try:
        blob = _b64d(body)
        if len(blob) < _NONCE_BYTES + _TAG_BYTES:
            raise ValueError("too short")
        nonce, ciphertext, tag = blob[:_NONCE_BYTES], blob[_NONCE_BYTES:-_TAG_BYTES], blob[-_TAG_BYTES:]
        cipher = AES.new(key, AES.MODE_GCM, nonce=nonce, mac_len=_TAG_BYTES)
        cipher.update(_aad(env_key))
        return cipher.decrypt_and_verify(ciphertext, tag).decode("utf-8")
    except (ValueError, binascii.Error):
        # GCM 校验失败、base64 或 UTF-8 解码失败都是 ValueError 的子类
        raise EnvSecretUnreadableError("密文校验失败（被改过，或不属于这个键）") from None


def load_key(key_file: Path) -> bytes:
    if not key_file.exists():
        raise EnvSecretKeyMissingError(f"密钥文件不存在：{key_file}")
    try:
        data = json.loads(key_file.read_text(encoding="utf-8"))
        key = base64.b64decode(str(data["key"]), validate=True)
        valid = data.get("version") == _KEY_FILE_VERSION and len(key) == _KEY_BYTES and data.get("key_id") == _key_id(key)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        # 读不了（权限）、不是 JSON、缺字段或 base64 不对；ValueError 涵盖 JSON、base64 和 UTF-8 解码错误
        valid = False
    if not valid:
        raise EnvSecretKeyInvalidError(f"密钥文件读不了或内容不对：{key_file}")
    return key


def _write_key(key_file: Path, key: bytes) -> None:
    """临时文件 → fsync → os.replace → 目录 fsync，权限 0600。"""
    payload = json.dumps({"version": _KEY_FILE_VERSION, "key_id": _key_id(key), "key": base64.b64encode(key).decode("ascii")})
    try:
        key_file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{key_file.name}.", dir=str(key_file.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                os.fchmod(handle.fileno(), 0o600)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, key_file)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
        dir_fd = os.open(str(key_file.parent), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError as exc:
        raise EnvSecretError(f"写密钥文件失败：{key_file}（{type(exc).__name__}）") from exc


def _dependent_sealed_keys(current: Mapping[str, str], changes: Mapping[str, str | None], remove: Iterable[str]) -> list[str]:
    """写完之后 .env 里仍是密文、因而还要靠现有密钥才能解开的键。"""
    after = dict(current)
    for key in remove:
        after.pop(key, None)
    for key, value in changes.items():
        if value is None:
            after.pop(key, None)
        else:
            after[key] = value
    return sorted(key for key in SEALED_ENV_KEYS if is_sealed(after.get(key)))


def _process_env_sealed_keys() -> list[str]:
    """容器 environment: 里直接给的密文（tools.env_secrets seal-value 生成的），同样靠现有密钥解开。"""
    return [key for key in SEALED_ENV_KEYS if is_sealed(env_str(key, ""))]


def _key_for_sealing(key_file: Path, current: Mapping[str, str], changes: Mapping[str, str | None], remove: Iterable[str]) -> bytes:
    try:
        return load_key(key_file)
    except (EnvSecretKeyMissingError, EnvSecretKeyInvalidError) as exc:
        # 不悄悄换新密钥：那样这些密文就永远解不开了
        dependents = _dependent_sealed_keys(current, changes, remove)
        if dependents:
            raise type(exc)(f"{exc}；.env 里还有要靠它解开的值：{'、'.join(dependents)}。{_RECOVERY_HINT}") from None
        in_process_env = _process_env_sealed_keys()
        if in_process_env:
            raise type(exc)(
                f"{exc}；容器环境变量里还有要靠它解开的值：{'、'.join(in_process_env)}。处理：从备份恢复密钥文件；或把这些环境变量换成明文、重建容器后再试。"
            ) from None
        replacing = isinstance(exc, EnvSecretKeyInvalidError)
    key = secrets.token_bytes(_KEY_BYTES)
    _write_key(key_file, key)
    if replacing:
        biz.warn(
            "⚠️ .env 加密密钥文件读不了，已换成新密钥：.env 里没有依赖旧密钥的密文，没有数据受影响。建议：检查是谁改动了密钥文件。",
            密钥文件=str(key_file),
        )
    return key


def _needs_seal(env_key: str, value: str | None) -> bool:
    # 空值不加密，和 Settings 的 env_ignore_empty 一致；已经是密文的原样写（回滚时字节不变）
    return env_key in SEALED_ENV_KEYS and value is not None and bool(str(value).strip()) and not is_sealed(value)


def seal_env_changes(
    changes: Mapping[str, str | None],
    *,
    current: Mapping[str, str],
    remove: Iterable[str] = (),
    key_file: Path,
    env_file: Path | None = None,
) -> dict[str, str | None]:
    """把要写进 .env 的明文密钥换成密文。只在真要加密时才读或创建密钥。

    给了 env_file 且它是单独挂载的文件时不加密（见 env_seal_blocked_reason），按明文写并记一次警告。
    """
    out = dict(changes)
    pending = [key for key, value in out.items() if _needs_seal(str(key).strip(), value)]
    if not pending:
        return out
    blocked = env_seal_blocked_reason(env_file) if env_file is not None else ""
    if blocked:
        biz.warn_once(
            f"⚠️ .env 里的密钥这次没有加密：{blocked}，按明文保存。建议：把整个目录挂成卷（如 /data），或用 ENV_SECRETS_KEY_FILE 把密钥放到持久位置。",
            key=f"env_secrets:seal_blocked:{env_file}",
            配置项="、".join(sorted(str(key) for key in pending)),
        )
        return out
    key = _key_for_sealing(key_file, current, out, list(remove))
    for env_key in pending:
        out[env_key] = _seal(str(env_key).strip(), str(out[env_key]), key)
    return out


def seal_value(env_key: str, plaintext: str, *, current: Mapping[str, str], key_file: Path) -> str:
    """单独加密一个值，给容器 environment: 里用（tools.env_secrets seal-value）。建密钥的规则和写 .env 一样。"""
    env_key = str(env_key).strip()
    if env_key not in SEALED_ENV_KEYS:
        raise EnvSecretError(f"{env_key} 不在加密范围内：{'、'.join(SEALED_ENV_KEYS)}")
    if not str(plaintext).strip():
        raise EnvSecretError("要加密的值是空的")
    return _seal(env_key, str(plaintext), _key_for_sealing(key_file, current, {}, ()))


def plaintext_process_env_keys() -> list[str]:
    """进程环境变量（如容器 environment:）里以明文给出的密钥。它们不经过 .env，没法就地加密，只能提醒。"""
    return [key for key in SEALED_ENV_KEYS if _needs_seal(key, env_str(key, ""))]


def open_env_values(values: Mapping[str, Any], *, keep_unreadable: bool, key_file: Path | None = None) -> dict[str, Any]:
    """把账号密码的密文解成明文，其余原样返回。

    解不开的：keep_unreadable=True 时保留密文（配置页快照，回滚时原样写回）；
    False 时去掉这个键（Settings 按没配置处理，回到默认值）。每个键记一次警告。
    """
    targets = [key for key in SEALED_ENV_KEYS if is_sealed(values.get(key))]
    if not targets:
        return dict(values)
    key_file = key_file or default_key_path()
    out = dict(values)
    key: bytes | None = None
    key_error: EnvSecretError | None = None
    try:
        key = load_key(key_file)
    except EnvSecretError as exc:
        key_error = exc
    for env_key in targets:
        try:
            if key is None:
                raise key_error or EnvSecretKeyMissingError(str(key_file))
            out[env_key] = _open(env_key, str(values[env_key]), key)
        except EnvSecretError as exc:
            _warn_unreadable(env_key, exc, key_file, from_process_env=env_str(env_key, "") == values[env_key])
            if not keep_unreadable:
                out.pop(env_key, None)
    return out


def _warn_unreadable(env_key: str, exc: EnvSecretError, key_file: Path, *, from_process_env: bool) -> None:
    if from_process_env:
        where, hint = "容器环境变量里", "处理：从备份恢复密钥文件；或把这个环境变量换成明文（或用 tools.env_secrets seal-value 重新生成）后重建容器。"
    else:
        where, hint = ".env 里", _RECOVERY_HINT
    biz.warn_once(
        f"⚠️ {where}的 {env_key} 解不开：{exc}。这一项按没配置处理（用到它的登录、通知或接口会失败）。{hint}",
        key=f"env_secrets:unreadable:{env_key}:{type(exc).__name__}",
        配置项=env_key,
        密钥文件=str(key_file),
    )


def describe_env_values(values: Mapping[str, str], *, key_file: Path) -> dict[str, str]:
    """每个加密范围内的键的状态：sealed / plaintext / unreadable:<原因>。没设置的不列。不含值。"""
    states: dict[str, str] = {}
    key: bytes | None = None
    key_error: EnvSecretError | None = None
    try:
        key = load_key(key_file)
    except EnvSecretError as exc:
        key_error = exc
    for env_key in SEALED_ENV_KEYS:
        value = values.get(env_key)
        if value is None or not str(value).strip():
            continue
        if not is_sealed(value):
            states[env_key] = "plaintext"
            continue
        try:
            if key is None:
                raise key_error or EnvSecretKeyMissingError(str(key_file))
            _open(env_key, value, key)
            states[env_key] = "sealed"
        except EnvSecretError as exc:
            states[env_key] = f"unreadable:{exc}"
    return states


def plaintext_sealed_keys(values: Mapping[str, str]) -> list[str]:
    """加密范围内、还是明文的键（启动迁移用）。"""
    return [key for key in SEALED_ENV_KEYS if _needs_seal(key, values.get(key))]


__all__ = [
    "SEALED_ENV_KEYS",
    "EnvSecretError",
    "EnvSecretKeyInvalidError",
    "EnvSecretKeyMissingError",
    "EnvSecretUnreadableError",
    "default_key_path",
    "describe_env_values",
    "env_seal_blocked_reason",
    "is_sealed",
    "key_path_for",
    "load_key",
    "open_env_values",
    "plaintext_process_env_keys",
    "plaintext_sealed_keys",
    "seal_env_changes",
    "seal_value",
]

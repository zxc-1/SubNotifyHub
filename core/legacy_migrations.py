"""Small, best-effort migrations for backward compatibility.

Why this exists
--------------
v1.5.x used two dotenv files:
  - /data/.env (ENV_PATH)
  - /data/.env.local (ENV_LOCAL_PATH)

v1.6.x simplified to a single supported file (.env). Some deployments still
have their persisted configuration in the legacy .env.local, so after upgrade
the UI appears "reset".

We keep the single-file scheme, but we *migrate* legacy values into .env on
startup (one-way, best-effort):
  - If .env is missing/empty and .env.local exists -> copy all keys.
  - If both exist -> copy keys that are missing in .env.

We do NOT delete .env.local. Only secrets (core.env_secrets.SEALED_ENV_KEYS) that
.env already holds a readable value for are removed from it: otherwise a plaintext
copy would sit next to the encrypted one.

These run before init_logging, so INFO logs here are dropped: results go into a
StartupEnvReport that create_app logs once logging is ready.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional

from core.env_secrets import (
    SEALED_ENV_KEYS,
    EnvSecretError,
    default_key_path,
    env_seal_blocked_reason,
    open_env_values,
    plaintext_sealed_keys,
)
from core.env_utils import env_str
from core.logging import get_biz_logger
from core.runtime_env import get_env_path
from core.storage import dump_env_file, load_env_file, transform_env_file

biz = get_biz_logger(__name__)


@dataclass
class StartupEnvReport:
    """启动期 env 迁移的结果，等日志就绪后由 log_startup_env_report 记下来。"""

    env_local_copied: int = 0
    cd2_moved: int = 0
    sealed_keys: list[str] = field(default_factory=list)
    env_local_scrubbed: list[str] = field(default_factory=list)
    # 进程环境变量（容器 environment:）里的明文密钥：不经过 .env，没法就地加密
    process_env_plaintext: list[str] = field(default_factory=list)
    # .env 不能加密的原因（单独挂载的文件），以及因此留着明文的键
    seal_blocked: str = ""
    seal_blocked_keys: list[str] = field(default_factory=list)


def _legacy_env_local_path() -> Path:
    # v1.5.x supported ENV_LOCAL_PATH (default: /data/.env.local)
    legacy_raw = env_str("ENV_LOCAL_PATH", "").strip()
    return Path(legacy_raw or str(Path(get_env_path()).parent / ".env.local"))


def migrate_env_local_to_env() -> int:
    """Best-effort migration from legacy ENV_LOCAL_PATH/.env.local -> ENV_PATH/.env；返回迁过来的键数量。"""

    env_path = Path(get_env_path())
    legacy_path = _legacy_env_local_path()

    try:
        if not legacy_path.exists():
            return 0

        legacy = load_env_file(legacy_path) or {}
        if not legacy:
            return 0

        cur: Dict[str, str] = {}
        if env_path.exists():
            cur = load_env_file(env_path) or {}

        # Determine if .env is effectively empty
        env_effectively_empty = (not env_path.exists()) or (not cur)

        merged = dict(cur)
        copied = 0
        for k, v in legacy.items():
            kk = str(k or "").strip()
            if not kk:
                continue
            # If .env is empty, copy everything; otherwise only fill missing keys
            if env_effectively_empty or kk not in merged:
                merged[kk] = str(v)
                copied += 1

        if copied <= 0:
            return 0

        dump_env_file(env_path, merged)
        return copied
    except Exception:
        # Never block startup on migration
        biz.warn_once("⚠️ 非关键异常已忽略：配置迁移失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)
        return 0


def seal_plaintext_env_secrets() -> list[str]:
    """把 .env 里还是明文的密钥就地换成密文（core.env_secrets），返回这次加密了的键。

    要在 .env.local 和 cd2 迁移之后跑：它们可能带进明文。最佳努力：失败只记警告，明文照样能读。
    .env 是单独挂载的文件时不加密（见 env_seal_blocked_reason），由 unsealed_env_secrets 报出来。
    """
    env_path = Path(get_env_path())
    pending = plaintext_sealed_keys(load_env_file(env_path))
    if env_seal_blocked_reason(env_path) or not pending:
        return []
    sealed: list[str] = []

    def _compute(current: Dict[str, str]) -> Optional[Dict[str, Optional[str]]]:
        # 锁里重新算：读和写之间别人写入的值不会被这次的旧数据覆盖
        sealed[:] = plaintext_sealed_keys(current)
        return {key: current[key] for key in sealed} or None

    # 这时日志还没初始化，字段显示不出来：留成明文的键要写进正文
    try:
        if transform_env_file(_compute, verify=True):
            return sealed
        if sealed:
            biz.warn(
                f"⚠️ 密钥加密迁移失败：写入 .env 未成功，{'、'.join(sealed)} 仍是明文，下次启动再试。建议：检查 .env 所在目录的写权限和磁盘空间。",
                配置项="、".join(sealed),
            )
    except EnvSecretError as exc:
        biz.warn(
            f"⚠️ 密钥加密迁移失败：{str(exc).rstrip('。')}。在这之前 {'、'.join(sealed)} 仍是明文、照样能用，处理好后重启会自动加密。",
            配置项="、".join(sealed),
        )
    except Exception:
        # Never block startup on migration
        biz.warn_once(
            f"⚠️ 密钥加密迁移出错（已跳过，不影响启动）：{'、'.join(sealed or pending)} 仍是明文。建议：查看 traceback 后重启重试。",
            exc_info=True,
        )
    return []


def scrub_legacy_env_local_secrets() -> list[str]:
    """从 .env.local 删掉 .env 里已经有可用值的密钥，返回删掉的键。

    .env.local 只在上面的迁移里补缺用；留着就是 .env 加密之后旁边还有一份明文。
    .env 里没有、或解不开的不删：那时 .env.local 可能是唯一的一份。
    """
    env_path = Path(get_env_path())
    legacy_path = _legacy_env_local_path()
    try:
        if not legacy_path.exists() or legacy_path.resolve() == env_path.resolve():
            return []
        legacy = load_env_file(legacy_path)
        usable = open_env_values(load_env_file(env_path), keep_unreadable=False)
        scrubbed = [key for key in SEALED_ENV_KEYS if key in legacy and str(usable.get(key) or "").strip()]
        if not scrubbed:
            return []
        dump_env_file(legacy_path, {key: value for key, value in legacy.items() if key not in scrubbed})
        return scrubbed
    except (OSError, RuntimeError, ValueError) as exc:
        # 不阻塞启动：路径解析（符号链接成环是 RuntimeError）、读写或编码出错都只记警告
        biz.warn(
            "⚠️ 清理 .env.local 里的明文密钥失败：它们仍留在旧文件里（服务不读它）。建议：检查该文件的写权限，或手动删掉这些行。",
            文件=str(legacy_path),
            原因=type(exc).__name__,
        )
        return []


def unsealed_env_secrets() -> tuple[str, list[str]]:
    """.env 不能加密时返回 (原因, 因此留着明文的键)；能加密返回 ("", [])。"""
    env_path = Path(get_env_path())
    blocked = env_seal_blocked_reason(env_path)
    if not blocked:
        return "", []
    return blocked, plaintext_sealed_keys(load_env_file(env_path))


def log_startup_env_report(report: StartupEnvReport) -> None:
    """日志就绪后记下启动迁移的结果。"""
    if report.env_local_copied:
        biz.ok(f"✅ 配置迁移完成：从 {_legacy_env_local_path()} 迁移 {report.env_local_copied} 个配置项到 .env。")
    if report.cd2_moved:
        biz.ok(f"✅ cd2 配置迁移完成：从 crawler_overrides.json 搬运 {report.cd2_moved} 个配置项到 .env。")
    if report.sealed_keys:
        biz.ok(
            f"✅ 已把 .env 里 {len(report.sealed_keys)} 项密钥改为加密保存：{'、'.join(report.sealed_keys)}。"
            f"密钥文件 {default_key_path()} 要和 .env 一起备份；降级到旧镜像前先运行 tools.env_secrets decrypt --apply。"
        )
    if report.env_local_scrubbed:
        biz.ok(f"✅ 已从旧的 .env.local 删掉 {len(report.env_local_scrubbed)} 项和 .env 重复的明文密钥：{'、'.join(report.env_local_scrubbed)}。")
    if report.seal_blocked and report.seal_blocked_keys:
        biz.warn(
            f"⚠️ .env 里的密钥没有加密：{report.seal_blocked}，按明文保存。建议：把整个目录挂成卷（如 /data），或用 ENV_SECRETS_KEY_FILE 把密钥放到持久位置。",
            配置项="、".join(report.seal_blocked_keys),
        )
    if report.process_env_plaintext:
        biz.warn(
            f"⚠️ 容器环境变量里有 {len(report.process_env_plaintext)} 项密钥是明文：{'、'.join(report.process_env_plaintext)}。"
            "它们不经过 .env，没法自动加密。建议：用 python -m tools.env_secrets seal-value <键名> 生成密文换进 compose；"
            "或从 compose 删掉、改在配置页填写（会加密存进 .env）。",
            配置项="、".join(report.process_env_plaintext),
        )


__all__ = [
    "StartupEnvReport",
    "log_startup_env_report",
    "migrate_env_local_to_env",
    "scrub_legacy_env_local_secrets",
    "seal_plaintext_env_secrets",
    "unsealed_env_secrets",
]

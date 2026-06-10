"""一次性迁移：把 crawler_overrides.json 的 deliver_cd2 块搬进 .env。

背景
----
cd2 投递配置历史上存放在 crawler_overrides.json 的 ``deliver_cd2`` 块，由
crawler 自身的 os.getenv + override JSON 读取。迁移到统一配置中心（.env +
pydantic Settings）后，真相来源改为 .env 文件。已部署用户原先在 NSFW 设置
弹窗里配置的 cd2 值仍留在 override JSON，迁移后将不再被读取。

本模块在启动时做一次幂等的最佳努力迁移：
- 若 override JSON 的 deliver_cd2 块有非空值、而 .env 缺对应键 -> 搬进 .env；
- .env 已有的键不覆盖；
- 搬运后清除 JSON 的 deliver_cd2 块（幂等：再次启动不重复搬）。

废弃别名映射：JSON 的 ``url`` -> ``CRAWLER_DELIVER_CD2_BASE_URL``，
``api_key`` -> ``CRAWLER_DELIVER_CD2_TOKEN``（与 build_config 的回退一致）。

绝不阻塞启动：任何异常都吞掉并告警。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core.data_paths import resolve_file_with_data_fallback
from core.env_utils import env_str
from core.logging import get_biz_logger
from core.runtime_env import get_env_path
from core.storage import load_env_file, update_env_file

biz = get_biz_logger(__name__)

# JSON 字段名 -> .env 键名。bool 字段单列，便于编码为 "1"/"0"。
_STR_FIELD_TO_ENV_KEY: dict[str, str] = {
    "save_path": "CRAWLER_SAVE_PATH_CD2",
    "mode": "CRAWLER_DELIVER_CD2_MODE",
    "base_url": "CRAWLER_DELIVER_CD2_BASE_URL",
    "username": "CRAWLER_DELIVER_CD2_USERNAME",
    "password": "CRAWLER_DELIVER_CD2_PASSWORD",
    "grpc_addr": "CRAWLER_DELIVER_CD2_GRPC_ADDR",
    "token": "CRAWLER_DELIVER_CD2_TOKEN",
    "cloud_name": "CRAWLER_DELIVER_CD2_CLOUD_NAME",
    "cloud_account_id": "CRAWLER_DELIVER_CD2_CLOUD_ACCOUNT_ID",
    "webhook_secret": "CRAWLER_DELIVER_CD2_WEBHOOK_SECRET",
    # 废弃别名：仅在新键缺失时回退映射。
    "url": "CRAWLER_DELIVER_CD2_BASE_URL",
    "api_key": "CRAWLER_DELIVER_CD2_TOKEN",
}
_BOOL_FIELD_TO_ENV_KEY: dict[str, str] = {
    "enabled": "CRAWLER_DELIVER_CD2_ENABLED",
    "auto_mkdir": "CRAWLER_DELIVER_CD2_AUTO_MKDIR",
}


def _overrides_path() -> Path:
    configured = env_str("CRAWLER_OVERRIDES_FILE", "/data/crawler_overrides.json")
    resolved, _ = resolve_file_with_data_fallback(configured, fallback_name="crawler_overrides.json")
    return resolved


def _read_overrides(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8") or "{}") or {}


def _write_overrides(path: Path, overrides: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(overrides, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _collect_str_changes(cd2: dict[str, Any], existing: dict[str, str]) -> dict[str, str]:
    """收集字符串字段的待写入项（跳过空值与 .env 已有键）。

    别名（url/api_key）映射到与新键相同的 env key；若同时存在新键与别名，
    遍历顺序保证新键先处理，别名因 env_key 已在 changes 中而被跳过。
    """
    changes: dict[str, str] = {}
    for field, env_key in _STR_FIELD_TO_ENV_KEY.items():
        if field not in cd2:
            continue
        if env_key in existing or env_key in changes:
            continue
        value = str(cd2.get(field) or "").strip()
        if not value:
            continue
        changes[env_key] = value
    return changes


def _collect_bool_changes(cd2: dict[str, Any], existing: dict[str, str]) -> dict[str, str]:
    changes: dict[str, str] = {}
    for field, env_key in _BOOL_FIELD_TO_ENV_KEY.items():
        if field not in cd2:
            continue
        if env_key in existing:
            continue
        changes[env_key] = "1" if bool(cd2.get(field)) else "0"
    return changes


def migrate_cd2_overrides_to_env() -> int:
    """把 override JSON 的 deliver_cd2 块搬进 .env，返回搬运的键数量。

    幂等、最佳努力：异常不抛出（不阻塞启动），返回 0。
    """
    try:
        overrides_path = _overrides_path()
        overrides = _read_overrides(overrides_path)
        cd2 = overrides.get("deliver_cd2")
        if not isinstance(cd2, dict) or not cd2:
            return 0

        env_path = get_env_path()
        existing = load_env_file(env_path) if Path(env_path).exists() else {}

        changes: dict[str, str] = {}
        changes.update(_collect_str_changes(cd2, existing))
        changes.update(_collect_bool_changes(cd2, existing))

        # 无论是否有值可搬，都清除 JSON 的 cd2 块（避免显示/运行时不一致、保证幂等）。
        overrides.pop("deliver_cd2", None)

        if changes:
            ok = update_env_file(changes, verify=True)
            if not ok:
                # 写入失败：保留 JSON 块以便下次重试，不算迁移成功。
                biz.warn(
                    "⚠️ cd2 配置迁移失败：写入 .env 未成功，已保留 override JSON 待下次重试。建议：检查 .env 文件权限与磁盘空间后重启。",
                    文件=str(env_path),
                )
                return 0

        _write_overrides(overrides_path, overrides)

        if changes:
            biz.ok(
                f"cd2 配置迁移完成：从 {overrides_path} 搬运 {len(changes)} 个配置项到 {env_path}（已清除 JSON 的 deliver_cd2 块）",
                搬运键数=len(changes),
                来源=str(overrides_path),
                目标=str(env_path),
            )
        return len(changes)
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：cd2 配置迁移失败（已忽略，不阻塞启动）。建议：请检查 crawler_overrides.json 与 .env 的格式和权限。",
            exc_info=True,
        )
        return 0


__all__ = ["migrate_cd2_overrides_to_env"]

from __future__ import annotations

import json
from typing import Any

from core.logging import get_biz_logger
from core.suppress import suppress
from crawler.queue.delivery import mark_delivery_invalid, mark_delivery_submitted
from integrations.cd2_bridge import submit_to_cd2
from integrations.cd2_client import Cd2Client, Cd2Config
from services.dedup.factory import get_cloud115_client

biz = get_biz_logger(__name__)


def _delivery_meta(task: dict[str, Any]) -> dict[str, Any]:
    raw = task.get("meta") or {}
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return {}
    try:
        loaded = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _v2_delivery_target(task: dict[str, Any], *, provider: str) -> dict[str, Any] | None:
    meta = _delivery_meta(task)
    try:
        version = int(meta.get("delivery_contract_version") or 0)
    except (TypeError, ValueError, OverflowError):
        version = 0
    if version < 2:
        return None
    raw_target = meta.get("delivery_target")
    target = raw_target if isinstance(raw_target, dict) else {}
    frozen_provider = str(target.get("provider") or task.get("deliver_to") or "").strip().lower()
    if frozen_provider != provider:
        raise ValueError("delivery_target_provider_mismatch")
    return target


def _v2_115_directory_cid(task: dict[str, Any], target: dict[str, Any]) -> int | None:
    raw_cid = task.get("directory_cid") if "directory_cid" in task else target.get("directory_cid")
    if raw_cid in (None, ""):
        return None
    try:
        cid = int(str(raw_cid).strip())
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("invalid_directory_cid") from exc
    if cid < 0:
        raise ValueError("invalid_directory_cid")
    return cid


def _settings_bool(value: object, *, default: bool = True) -> bool:
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
        return bool(default)
    if value is None:
        return bool(default)
    return bool(value)


async def resolve_115_path_id(*, client: Any, save_path: str, fallback_id: int | None, logger: Any) -> int | None:
    if save_path.isdigit():
        return int(save_path)
    cleaned = save_path.strip().strip("/")
    if not cleaned:
        return fallback_id
    try:
        downpaths = await client.get_downpath()
        for matcher in (lambda name: name == cleaned, lambda name: cleaned in name):
            for item in downpaths or []:
                name = str((item or {}).get("name") or "").strip()
                if not name or not matcher(name):
                    continue
                file_id = (item or {}).get("file_id") or (item or {}).get("fileId") or (item or {}).get("id")
                if file_id is not None and str(file_id).isdigit():
                    return int(str(file_id))
    except Exception as exc:
        suppress(site="crawler/service:resolve_wp_path_id", exc=exc, logger=logger, fallback=None)
    return fallback_id


async def submit_115_delivery(
    *,
    pool: Any,
    task: dict[str, Any],
    cfg: Any,
    fallback_path_id: int | None,
    logger: Any,
) -> None:
    magnet = str(task.get("magnet") or "").strip()
    if not magnet:
        logger.detail(
            "⚠️ 115 投递失败：该投递任务缺少磁力链接，已标记为 failed，避免把非法任务记为成功。",
            投递任务ID=str(task.get("id")),
        )
        await mark_delivery_invalid(pool, str(task.get("id")), error="missing_magnet")
        return
    client = get_cloud115_client()
    if client is None:
        raise RuntimeError("Cloud115Client 未就绪：请配置 CLOUD115_COOKIE")

    from crawler.pipeline.dedup import magnet_hash

    v2_target = _v2_delivery_target(task, provider="115")
    if v2_target is not None:
        save_path = ""
        wp_path_id = _v2_115_directory_cid(task, v2_target)
    else:
        save_path = str(task.get("save_path") or getattr(cfg, "deliver_115_save_path", "") or "").strip()
        wp_path_id = await resolve_115_path_id(client=client, save_path=save_path, fallback_id=fallback_path_id, logger=logger)
    btih = magnet_hash(magnet) or ""
    with logger.entry(domain="NSFW", action="投递/115", 投递任务ID=str(task.get("id"))):
        logger.step(
            "开始提交 115 离线任务（仅受理；完成状态将由轮询确认后再标记 success 并通知）。",
            投递任务ID=str(task.get("id")),
            目标目录=str(save_path or ""),
            工作目录ID=str(wp_path_id or ""),
            BTIH=(btih[:12] + "…") if btih else "",
        )
        await client.add_offline_url(magnet, wp_path_id=wp_path_id)
        await mark_delivery_submitted(
            pool,
            task_id=str(task.get("id")),
            remote_kind="115",
            remote_backend=f"115:{wp_path_id if wp_path_id is not None else ''}",
            remote_task_id=btih or str(task.get("article_id") or task.get("item_id") or ""),
            remote_status="pending",
            next_poll_after_sec=10,
        )
        logger.ok(
            "📨 115 已受理：已进入离线下载队列（等待轮询确认完成）。",
            投递任务ID=str(task.get("id")),
            工作目录ID=str(wp_path_id or ""),
        )


def build_cd2_client(cfg: Any) -> Cd2Client:
    return Cd2Client(
        Cd2Config(
            mode=str(getattr(cfg, "deliver_cd2_mode", "cloudapi") or "cloudapi").strip() or "cloudapi",
            base_url=str(getattr(cfg, "deliver_cd2_base_url", "") or getattr(cfg, "deliver_cd2_url", "") or "").strip(),
            username=str(getattr(cfg, "deliver_cd2_username", "") or "").strip(),
            password=str(getattr(cfg, "deliver_cd2_password", "") or "").strip(),
            grpc_addr=str(getattr(cfg, "deliver_cd2_grpc_addr", "") or "").strip(),
            token=str(getattr(cfg, "deliver_cd2_token", "") or getattr(cfg, "deliver_cd2_api_key", "") or "").strip(),
            cloud_name=str(getattr(cfg, "deliver_cd2_cloud_name", "") or "").strip(),
            cloud_account_id=str(getattr(cfg, "deliver_cd2_cloud_account_id", "") or "").strip(),
            auto_mkdir=False,
        )
    )


async def submit_cd2_delivery(*, pool: Any, task: dict[str, Any], cfg: Any, logger: Any) -> None:
    magnet = str(task.get("magnet") or "").strip()
    if not magnet:
        logger.detail(
            "⚠️ CD2 投递失败：该投递任务缺少磁力链接，已标记为 failed，避免把非法任务记为成功。",
            投递任务ID=str(task.get("id")),
        )
        await mark_delivery_invalid(pool, str(task.get("id")), error="missing_magnet")
        return
    v2_target = _v2_delivery_target(task, provider="cd2")
    if v2_target is not None:
        save_path = str(task.get("save_path") if "save_path" in task else v2_target.get("save_path") or "")
    else:
        save_path = str(task.get("save_path") or getattr(cfg, "deliver_cd2_save_path", "") or "")
    if not save_path.strip():
        raise ValueError("save_path_required")
    cd2_mode = str(getattr(cfg, "deliver_cd2_mode", "cloudapi") or "cloudapi").strip() or "cloudapi"
    with logger.entry(domain="NSFW", action="投递/CD2", 投递任务ID=str(task.get("id"))):
        logger.step("开始提交 CD2 投递任务", 投递任务ID=str(task.get("id")), 保存路径=save_path)
        resp = await submit_to_cd2(
            magnet=magnet,
            save_path=save_path,
            title=None,
            mode=cd2_mode,
            base_url=str(getattr(cfg, "deliver_cd2_base_url", "") or getattr(cfg, "deliver_cd2_url", "") or "").strip() or None,
            username=str(getattr(cfg, "deliver_cd2_username", "") or "").strip() or None,
            password=str(getattr(cfg, "deliver_cd2_password", "") or "").strip() or None,
            grpc_addr=str(getattr(cfg, "deliver_cd2_grpc_addr", "") or "").strip() or None,
            token=str(getattr(cfg, "deliver_cd2_token", "") or getattr(cfg, "deliver_cd2_api_key", "") or "").strip() or None,
            cloud_name=str(getattr(cfg, "deliver_cd2_cloud_name", "") or "").strip() or None,
            cloud_account_id=str(getattr(cfg, "deliver_cd2_cloud_account_id", "") or "").strip() or None,
            auto_mkdir=_settings_bool(getattr(cfg, "deliver_cd2_auto_mkdir", True), default=True),
        )
        remote_task_id = str(
            (resp or {}).get("task_id")
            or (resp or {}).get("fileId")
            or (resp or {}).get("file_id")
            or (resp or {}).get("infoHash")
            or (resp or {}).get("info_hash")
            or ""
        ).strip()
        if not remote_task_id:
            from crawler.pipeline.dedup import magnet_hash

            remote_task_id = str(magnet_hash(magnet) or "").strip()
        if not remote_task_id:
            raise ValueError("cd2_missing_task_id")
        await mark_delivery_submitted(
            pool,
            task_id=str(task.get("id")),
            remote_kind="cd2",
            remote_backend=cd2_mode,
            remote_task_id=remote_task_id,
            remote_status="pending",
            next_poll_after_sec=5,
        )
        logger.ok(
            "✅ CD2 已受理（submitted）。",
            投递任务ID=str(task.get("id")),
            CD2任务ID=remote_task_id,
            保存路径=save_path,
            说明="已写回 task_id，后续由后台轮询/回调更新最终 success/failed。",
        )

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse

from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_send_message, tg_send_message_once
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.options import RapidBatchOptions
from services.netdisk_rapid.provider_registry import SUPPORTED_SHARE_PROVIDERS, provider_for_host
from services.netdisk_rapid.sanitization import redact_sensitive_text
from tg_bot.common.bg_tasks import spawn_bg_task
from tg_bot.features.rapid.formatting import format_batch_terminal_notification as _format_batch_terminal_notification
from tg_bot.features.rapid.formatting import format_bytes as _format_bytes
from tg_bot.features.rapid.notifications import (
    NotificationTicket,
    notification_is_current,
    pending_notifications,
    prepare_notification,
    send_persistent_notification,
    watcher_config,
)

_URL_RE = re.compile(r"https?://[^\s<>\"'（(，。；]+", re.IGNORECASE)
_DIR_RE = re.compile(r"(?:^|\s)dir\s*[:=]\s*([0-9]{1,20})(?:\s|$)", re.IGNORECASE)
_PASSWORD_RE = re.compile(r"(?:提取码|提取碼|取码|访问码|訪問碼|密[码碼]|password|pwd)\s*[:：=\-]?\s*([0-9A-Za-z]{3,16})", re.IGNORECASE)
_RUNNING_STATUSES = frozenset(
    {
        "pending",
        "detecting",
        "probing_native",
        "receiving",
        "resolving_openlist",
        "preflighting",
        "hashing",
        "rapiding",
        "uploading",
        "moving",
    }
)
_RUNTIME_UNAVAILABLE_MESSAGE = "秒传运行时未就绪，请检查 Rapid 配置和启动状态"
_TERMINAL_STATUSES = frozenset({"success", "failed", "cancelled", "skipped", "cleaned"})
_LOGGER = logging.getLogger(__name__)


class RapidNotice(str):
    """提交前就拦下的提示（会话没了、没勾文件、来源不支持、目录失效、预览失败、运行时没就绪）：
    还没把任何东西交给网盘，选择清单可以留着接着选。交给网盘以后的结果（成功或失败）都用普通 str。

    做成 str 的子类：调用方照旧当文案用，选择清单用 isinstance 分辨要不要结束会话。
    """

    __slots__ = ()


RapidFacadeProvider = Callable[[], Any | None]
_rapid_facade_provider: RapidFacadeProvider | None = None


@dataclass(frozen=True)
class RapidInput:
    url: str
    provider: str
    target_cid_override: str | None = None
    password: str | None = None


@dataclass(frozen=True)
class RapidTargetDir:
    cid: str
    label: str


@dataclass(frozen=True)
class RapidSubmitOutcome:
    ok: bool
    provider: str | None = None
    target_cid: str | None = None
    target_label: str | None = None
    task_id: str | None = None
    status: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class RapidTaskNotificationContext:
    chat_id: int
    task_id: str
    provider: str | None = None
    target_label: str | None = None
    file_name: str | None = None


@dataclass(frozen=True)
class RapidBatchNotificationContext:
    chat_id: int
    batch_id: str
    target_label: str | None = None


@dataclass(frozen=True)
class RapidMultiTaskNotificationContext:
    chat_id: int
    task_ids: tuple[str, ...]
    target_label: str | None = None


_BATCH_TERMINAL_STATUSES = frozenset({"success", "partial_success", "failed", "cancelled"})


def set_rapid_facade_provider(provider: RapidFacadeProvider | None) -> None:
    global _rapid_facade_provider
    _rapid_facade_provider = provider


def get_rapid_facade() -> Any | None:
    if _rapid_facade_provider is None:
        return None
    try:
        runtime_or_facade = _rapid_facade_provider()
    except Exception:
        return None
    return _coerce_facade(runtime_or_facade)


def _coerce_facade(value: Any | None) -> Any | None:
    if value is None:
        return None
    facade = getattr(value, "facade", None)
    return facade if facade is not None else value


def detect_supported_provider(url: str, *, explicit: bool = False) -> str | None:
    del explicit
    host = _host(url)
    if not host:
        return None
    try:
        provider = provider_for_host(host)
    except NetdiskRapidError:
        return None
    return provider


def is_supported_rapid_share_url(url: str, *, explicit: bool = False) -> bool:
    return detect_supported_provider(url, explicit=explicit) is not None


def parse_rapid_input(text: str, *, explicit: bool = True) -> RapidInput | None:
    raw = str(text or "")
    target_override = _extract_dir_override(raw)
    text_password = _extract_password(raw)
    for match in _URL_RE.finditer(raw):
        url = match.group(0).rstrip("，。；;、)）]】")
        provider = detect_supported_provider(url, explicit=explicit)
        if provider:
            return RapidInput(
                url=url,
                provider=provider,
                target_cid_override=target_override,
                password=text_password or _extract_password_from_url(url),
            )
    return None


def resolve_target_dir(override_cid: str | int | None = None) -> RapidTargetDir:
    cid_override = _normalize_positive_cid(override_cid)
    if cid_override is not None:
        return RapidTargetDir(cid=cid_override, label=f"单次指定目录 (cid={cid_override})")

    try:
        settings = get_settings()
        mode = str(getattr(settings, "CLOUD115_DIR_MODE", "default") or "default").strip().lower()
        cid = _normalize_positive_cid(getattr(settings, "CLOUD115_TARGET_WP_PATH_ID", None))
        if mode == "custom" and cid is not None:
            name = str(getattr(settings, "CLOUD115_TARGET_WP_PATH_NAME", "") or "").strip()
            label = f"自定义：{name} (cid={cid})" if name else f"自定义（cid={cid}）"
            return RapidTargetDir(cid=cid, label=label)
    except Exception as exc:
        _LOGGER.debug(
            "Failed to resolve Rapid target directory settings, falling back to default 115 directory: %s",
            exc,
            exc_info=True,
        )
    return RapidTargetDir(cid="0", label="115 默认目录")


def redact_rapid_text(value: object) -> str:
    return redact_sensitive_text(value)


async def submit_rapid_share(
    raw_url: str,
    *,
    facade: Any | None = None,
    target_cid: str | int | None = None,
    password: str | None = None,
    entry_ref: str | None = None,
) -> RapidSubmitOutcome:
    provider = detect_supported_provider(raw_url, explicit=True)
    if provider is None:
        return RapidSubmitOutcome(
            ok=False,
            error_code="SOURCE_UNSUPPORTED_PROVIDER",
            error_message="不支持的网盘来源",
        )

    target = resolve_target_dir(target_cid)
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return RapidSubmitOutcome(
            ok=False,
            provider=provider,
            target_cid=target.cid,
            target_label=target.label,
            error_code="NETDISK_RAPID_RUNTIME_UNAVAILABLE",
            error_message=redact_rapid_text("秒传运行时未就绪，请检查 Rapid 配置和启动状态"),
        )

    try:
        submit_args = {"raw_url": str(raw_url or "").strip(), "password": _normalize_password(password), "target_cid": target.cid, "target_type": "115_normal"}
        if entry_ref is None:
            receipt = await resolved_facade.submit_share(**submit_args)
        else:
            receipts = await resolved_facade.submit_selection(**submit_args, refs=[entry_ref])
            if len(receipts) != 1:
                raise NetdiskRapidError("NATIVE_SUBMIT_RECEIPT_INVALID", "single-file submission did not return one task")
            receipt = receipts[0]
    except NetdiskRapidError as exc:
        return RapidSubmitOutcome(
            ok=False,
            provider=provider,
            target_cid=target.cid,
            target_label=target.label,
            error_code=exc.code,
            error_message=redact_rapid_text(exc.message),
        )
    except Exception as exc:
        return RapidSubmitOutcome(
            ok=False,
            provider=provider,
            target_cid=target.cid,
            target_label=target.label,
            error_code="NETDISK_RAPID_TASK_FAILED",
            error_message=redact_rapid_text(exc),
        )

    return RapidSubmitOutcome(
        ok=True,
        provider=provider,
        target_cid=target.cid,
        target_label=target.label,
        task_id=str(getattr(receipt, "task_id", "") or ""),
        status=str(getattr(receipt, "status", "") or "pending"),
    )


@dataclass(frozen=True)
class RapidProbeOutcome:
    ok: bool
    provider: str | None = None
    listing: Any | None = None
    error_code: str | None = None
    error_message: str | None = None


async def probe_rapid_share(
    raw_url: str,
    *,
    facade: Any | None = None,
    password: str | None = None,
    cid: str = "0",
) -> RapidProbeOutcome:
    """只列出分享内某一层内容（不建任务），供 TG 判断单/多文件与渲染选择清单。"""
    provider = detect_supported_provider(raw_url, explicit=True)
    if provider is None:
        return RapidProbeOutcome(ok=False, error_code="SOURCE_UNSUPPORTED_PROVIDER", error_message="不支持的网盘来源")
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return RapidProbeOutcome(ok=False, provider=provider, error_code="NETDISK_RAPID_RUNTIME_UNAVAILABLE", error_message=_RUNTIME_UNAVAILABLE_MESSAGE)
    try:
        listing = await resolved_facade.probe_share(raw_url=str(raw_url or "").strip(), password=_normalize_password(password), cid=str(cid or "0"))
    except NetdiskRapidError as exc:
        return RapidProbeOutcome(ok=False, provider=provider, error_code=exc.code, error_message=redact_rapid_text(exc.message))
    except Exception as exc:
        return RapidProbeOutcome(ok=False, provider=provider, error_code="NETDISK_RAPID_TASK_FAILED", error_message=redact_rapid_text(exc))
    return RapidProbeOutcome(ok=True, provider=provider, listing=listing)


def _selection_source_kind(facade: Any, job: Any) -> str:
    """识别原生 ref 或历史选择格式；未知格式仅允许已有绝对路径。"""
    lister = getattr(facade, "share_lister", None)
    if lister is None:
        return "unknown"
    try:
        detected = lister.detect(job.url, job.password)
    except Exception:
        return "unknown"
    if _lister_flag(lister, "is_native", detected):
        return "native"
    if _lister_flag(lister, "is_bridge", detected):
        return "bridge"
    if _lister_flag(lister, "is_dynamic", detected):
        return "dynamic"
    return "unknown"


def _lister_flag(lister: Any, name: str, detected: Any) -> bool:
    fn = getattr(lister, name, None)
    if not callable(fn):
        return False
    try:
        return bool(fn(detected))
    except Exception:
        return False


async def submit_rapid_selection(token: str, *, dir_index: int | None = None, facade: Any | None = None) -> str:
    """将选中文件 ref 或整传目录交给同一 facade，保留选择会话的单次目标。"""
    from . import pick_jobs

    job = pick_jobs.get_pick_job(token)
    if job is None:
        return RapidNotice("⚠️ 选择会话已过期，请重新发送分享链接。")
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return RapidNotice(_RUNTIME_UNAVAILABLE_MESSAGE)
    target = resolve_target_dir(job.target_cid_override)
    if dir_index is not None:
        return await _submit_rapid_directory(resolved_facade, job, dir_index, target)
    return await _submit_rapid_files(resolved_facade, job, target)


async def preview_or_submit_rapid_directory(token: str, dir_index: int, *, facade: Any | None = None) -> tuple[str, dict[str, Any] | None]:
    """目录「整传」入口。

    - bridge（夸克/UC）：先只读递归展开，返回「即将整传 N 个文件 · 共 X」+ 确认键盘（不提交，
      记住待确认目录到 pick job），确认才真正提交，避免「看着 0 文件却传出一堆」的盲提交。
    - dynamic/未知：沿用既有直提逻辑，返回 (结果文案, None)。
    """
    from . import pick_jobs

    job = pick_jobs.get_pick_job(token)
    if job is None:
        return RapidNotice("⚠️ 选择会话已过期，请重新发送分享链接。"), None
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return RapidNotice(_RUNTIME_UNAVAILABLE_MESSAGE), None
    target = resolve_target_dir(job.target_cid_override)
    probe = await probe_rapid_share(job.url, password=job.password, cid=job.cwd_ref)
    entries = tuple(getattr(probe.listing, "entries", ()) or ()) if probe.ok else ()
    if dir_index < 0 or dir_index >= len(entries) or not entries[dir_index].is_dir:
        return RapidNotice("⚠️ 目录已失效，请重新浏览。"), None
    dir_entry = entries[dir_index]
    dir_ref = str(dir_entry.ref)
    kind = _selection_source_kind(resolved_facade, job)
    if kind == "native":
        try:
            preview = await resolved_facade.preview_selection(raw_url=job.url, password=job.password, refs=[dir_ref], recursive=True)
        except NetdiskRapidError as exc:
            return RapidNotice(f"❌ 整传预览失败\n原因：{redact_rapid_text(exc.message)}"), None
        if preview.file_count <= 0:
            return RapidNotice("⚠️ 该目录展开后没有可传输的文件。"), None
        pick_jobs.set_pending_dir(token, dir_ref, label=str(dir_entry.name or ""))
        return _format_directory_confirm_prompt(
            token, dir_label=str(dir_entry.name), file_count=preview.file_count, total_bytes=preview.total_bytes, target=target, truncated=preview.truncated
        )
    if kind == "bridge":
        return await _preview_bridge_directory(resolved_facade, job, dir_ref, dir_entry, target, token)
    if kind == "dynamic":
        return await _preview_dynamic_directory(resolved_facade, job, dir_ref, dir_entry, target, token)
    # 未知来源：非绝对路径 ref 无法整传，诚实拦下（保持既有语义，不建必然失败的批任务）。
    if not dir_ref.startswith("/"):
        return RapidNotice("⚠️ 该来源暂不支持整目录秒传，请进入目录逐个选择文件。"), None
    return await _submit_rapid_directory(resolved_facade, job, dir_index, target), None


async def _preview_bridge_directory(
    facade: Any, job: Any, dir_ref: str, dir_entry: Any, target: RapidTargetDir, token: str
) -> tuple[str, dict[str, Any] | None]:
    """bridge（夸克/UC）整传预览：只读递归展开选中目录 fid，返回确认键盘。"""
    from . import pick_jobs

    try:
        file_count, total_bytes = await facade.preview_bridge_selection(raw_url=job.url, password=job.password, refs=[dir_ref])
    except NetdiskRapidError as exc:
        return RapidNotice(f"❌ 整传预览失败\n错误码：{exc.code}\n原因：{redact_rapid_text(exc.message)}"), None
    except Exception as exc:
        return RapidNotice(f"❌ 整传预览失败\n原因：{redact_rapid_text(exc)}"), None
    if file_count <= 0:
        return RapidNotice("⚠️ 该目录展开后没有可秒传的文件。"), None
    pick_jobs.set_pending_dir(token, dir_ref, label=str(dir_entry.name or ""))
    return _format_directory_confirm_prompt(token, dir_label=str(dir_entry.name or "-"), file_count=file_count, total_bytes=total_bytes, target=target)


async def _preview_dynamic_directory(
    facade: Any, job: Any, dir_ref: str, dir_entry: Any, target: RapidTargetDir, token: str
) -> tuple[str, dict[str, Any] | None]:
    """dynamic（百度/123/天翼/迅雷/PikPak）整传预览：只读递归遍历挂载内目录，返回确认键盘。"""
    from . import pick_jobs

    try:
        file_count, total_bytes, truncated = await facade.preview_dynamic_directory(raw_url=job.url, password=job.password, path=dir_ref)
    except NetdiskRapidError as exc:
        return RapidNotice(f"❌ 整传预览失败\n错误码：{exc.code}\n原因：{redact_rapid_text(exc.message)}"), None
    except Exception as exc:
        return RapidNotice(f"❌ 整传预览失败\n原因：{redact_rapid_text(exc)}"), None
    if file_count <= 0:
        return RapidNotice("⚠️ 该目录展开后没有可秒传的文件。"), None
    pick_jobs.set_pending_dir(token, dir_ref, label=str(dir_entry.name or ""))
    return _format_directory_confirm_prompt(
        token,
        dir_label=str(dir_entry.name or "-"),
        file_count=file_count,
        total_bytes=total_bytes,
        target=target,
        truncated=truncated,
    )


async def submit_confirmed_rapid_directory(token: str, *, facade: Any | None = None) -> str:
    """将预览确认的目录提交为批次，保留单次目标并挂结果通知。"""
    from . import pick_jobs

    job = pick_jobs.get_pick_job(token)
    if job is None:
        return RapidNotice("⚠️ 选择会话已过期，请重新发送分享链接。")
    dir_ref = str(getattr(job, "pending_dir_ref", "") or "").strip()
    if not dir_ref:
        return RapidNotice("⚠️ 没有待确认的整传目录，请重新选择。")
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return RapidNotice(_RUNTIME_UNAVAILABLE_MESSAGE)
    target = resolve_target_dir(job.target_cid_override)
    kind = _selection_source_kind(resolved_facade, job)
    if kind == "native":
        return await _submit_native_directory_and_watch(resolved_facade, job, dir_ref, target)
    if kind == "dynamic":
        return await _submit_dynamic_directory_and_watch(resolved_facade, job, dir_ref, target)
    return await _submit_selection_and_watch(resolved_facade, job, [dir_ref], target)


def _format_directory_confirm_prompt(
    token: str,
    *,
    dir_label: str,
    file_count: int,
    total_bytes: int,
    target: RapidTargetDir,
    truncated: bool = False,
) -> tuple[str, dict[str, Any]]:
    from importlib import import_module

    prefix = str(import_module("tg_bot.callbacks.prefixes").CBPrefix.RAPID)
    count_text = f"{file_count} 个文件（仅统计前 {file_count} 个）" if truncated else f"{file_count} 个文件"
    lines = [
        "📁 整传确认",
        f"目录：{dir_label}",
        f"展开后：{count_text} · 共 {_format_bytes(total_bytes)}{'+' if truncated else ''}",
        f"目标：{target.label}",
        "确认后逐个秒传，完成推送汇总。",
    ]
    keyboard = {
        "inline_keyboard": [
            [
                {"text": f"✅ 确认整传（{file_count}{'+' if truncated else ''}）", "callback_data": f"{prefix}dcfm:{token}"},
                {"text": "❌ 取消", "callback_data": f"{prefix}dcxl:{token}"},
            ]
        ]
    }
    return redact_rapid_text("\n".join(lines)), keyboard


async def _submit_rapid_directory(facade: Any, job: Any, dir_index: int, target: RapidTargetDir) -> str:
    probe = await probe_rapid_share(job.url, password=job.password, cid=job.cwd_ref)
    entries = tuple(getattr(probe.listing, "entries", ()) or ()) if probe.ok else ()
    if dir_index < 0 or dir_index >= len(entries) or not entries[dir_index].is_dir:
        return RapidNotice("⚠️ 目录已失效，请重新浏览。")
    dir_ref = str(entries[dir_index].ref)
    kind = _selection_source_kind(facade, job)
    if kind == "native":
        return await _submit_native_directory_and_watch(facade, job, dir_ref, target)
    if kind == "bridge":
        # 夸克/UC：目录 ref 是 fid，save_selection 会递归展开成文件后逐个建任务。
        return await _submit_selection_and_watch(facade, job, [dir_ref], target)
    if not dir_ref.startswith("/"):
        return RapidNotice("⚠️ 该来源暂不支持整目录秒传，请进入目录逐个选择文件。")
    # dynamic：整目录批量走受管挂载批任务，递归展开时持续持有临时资源。
    return await _submit_dynamic_directory_and_watch(facade, job, dir_ref, target)


async def _submit_dynamic_directory_and_watch(facade: Any, job: Any, dir_ref: str, target: RapidTargetDir) -> str:
    """dynamic 整目录：把分享上下文交给 facade 建受管批任务，并挂 batch watcher。"""
    try:
        receipt = await facade.submit_dynamic_directory(
            raw_url=job.url,
            password=job.password,
            path=dir_ref,
            target_cid=target.cid,
            target_type="115_normal",
            options=RapidBatchOptions(recursive=True),
        )
    except NetdiskRapidError as exc:
        return f"❌ 整目录秒传创建失败\n错误码：{exc.code}\n原因：{redact_rapid_text(exc.message)}"
    except Exception as exc:
        return f"❌ 整目录秒传创建失败\n原因：{redact_rapid_text(exc)}"
    batch_id = str(getattr(receipt, "batch_id", "") or "")
    if batch_id:
        # 批任务是 fire-and-forget，挂 batch watcher 轮询到终态推汇总（共N·成功X·失败Y）。
        await schedule_rapid_batch_terminal_notification(job.chat_id, batch_id, target_label=target.label)
    return redact_rapid_text(
        "\n".join(
            [
                "📁 已创建整目录批量秒传",
                f"目标：{target.label}",
                f"批次：{batch_id or '-'}",
                "完成后会推送汇总；也可在 /rapid → 任务列表 查看进度。",
            ]
        )
    )


async def _submit_native_directory_and_watch(facade: Any, job: Any, dir_ref: str, target: RapidTargetDir) -> str:
    try:
        receipt = await facade.submit_directory(
            raw_url=job.url,
            password=job.password,
            entry_ref=dir_ref,
            target_cid=target.cid,
            target_type="115_normal",
            options=RapidBatchOptions(recursive=True),
        )
    except NetdiskRapidError as exc:
        return f"❌ 整目录传输创建失败\n错误码：{exc.code}\n原因：{redact_rapid_text(exc.message)}"
    batch_id = str(receipt.batch_id)
    await schedule_rapid_batch_terminal_notification(job.chat_id, batch_id, target_label=target.label)
    return f"📁 已创建整目录传输\n目标：{target.label}\n批次：{batch_id}\n完成后会推送汇总。"


async def _submit_rapid_files(facade: Any, job: Any, target: RapidTargetDir) -> str:
    selected = sorted(job.selected)
    if not selected:
        return RapidNotice("⚠️ 尚未选择任何文件。")
    kind = _selection_source_kind(facade, job)
    refs = selected
    if kind not in {"native", "bridge", "dynamic"}:
        # 未知来源：保守地只放行挂载路径（dynamic 语义），绝不把 fid 当路径提交。
        refs = [ref for ref in selected if str(ref).startswith("/")]
        if not refs:
            return RapidNotice(
                "\n".join(
                    [
                        f"⚠️ 该来源暂不支持只传勾选的部分文件（你勾选了 {len(selected)} 个）。",
                        "请改用「进入目录」逐层浏览，或直接发送单个文件的分享链接。",
                    ]
                )
            )
    return await _submit_selection_and_watch(facade, job, refs, target)


async def _submit_selection_and_watch(facade: Any, job: Any, refs: list[str], target: RapidTargetDir) -> str:
    """把选中项交给 facade.submit_selection（内部按 bridge/dynamic 分派），逐文件建独立任务并挂 watcher。"""
    try:
        receipts = await facade.submit_selection(
            raw_url=job.url,
            password=job.password,
            refs=refs,
            target_cid=target.cid,
            target_type="115_normal",
        )
    except NetdiskRapidError as exc:
        return f"❌ 秒传所选文件失败\n错误码：{exc.code}\n原因：{redact_rapid_text(exc.message)}"
    except Exception as exc:
        return f"❌ 秒传所选文件失败\n原因：{redact_rapid_text(exc)}"
    task_ids = [tid for tid in (str(getattr(receipt, "task_id", "") or "") for receipt in (receipts or ())) if tid]
    if len(task_ids) == 1:
        # 单文件：保留逐任务详细通知（含错误码/重试按钮/确认闸门）。
        await schedule_rapid_task_terminal_notification_for_id(
            job.chat_id,
            task_ids[0],
            provider=detect_supported_provider(job.url, explicit=True),
            target_label=target.label,
        )
    elif task_ids:
        # 多文件：挂一个聚合 watcher，全部到终态后只推一条汇总，避免 N 条通知刷屏。
        await schedule_rapid_multi_task_terminal_notification(job.chat_id, task_ids, target_label=target.label)
    return redact_rapid_text(
        "\n".join(
            [
                f"⚡ 已提交所选 {len(receipts or ())} 个文件的秒传",
                f"目标：{target.label}",
                "可在 /rapid → 任务列表 查看进度。",
            ]
        )
    )


async def schedule_rapid_task_terminal_notification(
    chat_id: int,
    outcome: RapidSubmitOutcome,
    *,
    file_name: str | None = None,
) -> None:
    if not outcome.ok or not outcome.task_id:
        return
    ctx = RapidTaskNotificationContext(
        chat_id=int(chat_id),
        task_id=str(outcome.task_id),
        provider=outcome.provider,
        target_label=outcome.target_label,
        file_name=str(file_name or "").strip() or None,
    )
    await _schedule_notification("task", ctx)


async def schedule_rapid_task_terminal_notification_for_id(
    chat_id: int,
    task_id: str,
    *,
    provider: str | None = None,
    target_label: str | None = None,
    file_name: str | None = None,
) -> None:
    """按 task_id 重挂终态 watcher（确认恢复后调用），复用已有 watch 逻辑。"""
    tid = str(task_id or "").strip()
    if not tid:
        return
    ctx = RapidTaskNotificationContext(
        chat_id=int(chat_id),
        task_id=tid,
        provider=str(provider or "").strip() or None,
        target_label=str(target_label or "").strip() or None,
        file_name=str(file_name or "").strip() or None,
    )
    await _schedule_notification("task", ctx)


async def _schedule_notification(kind: str, ctx: Any, ticket: NotificationTicket | None = None) -> None:
    facade = get_rapid_facade()
    if ticket is None:
        ticket = await prepare_notification(facade, get_settings(), kind, ctx)
    if ticket is not None and ticket.record.get("phase") != "pending":
        return
    watcher, prefix, action, key, subject = watcher_config(
        kind, ctx, (watch_rapid_task_terminal_state, watch_rapid_batch_terminal_state, watch_rapid_multi_task_terminal_state)
    )
    kwargs = {"notification_ticket": ticket} if ticket is not None else {}
    await spawn_bg_task(watcher(ctx, **kwargs), name=f"{prefix}:{subject}", domain="tg_rapid", action=action, **{key: subject, "chat_id": ctx.chat_id})


async def resume_rapid_terminal_notifications() -> None:
    contexts = {"task": RapidTaskNotificationContext, "batch": RapidBatchNotificationContext, "multi": RapidMultiTaskNotificationContext}
    for ticket in await pending_notifications(get_rapid_facade(), get_settings()):
        kind = ticket.record.get("kind")
        if kind not in contexts:
            raise RuntimeError("Rapid notification record has an invalid kind")
        ctx = contexts[kind](**ticket.record["context"])
        await _schedule_notification(kind, ctx, ticket)


async def _send_notification(chat_id: int, text: str, *, reply_markup: Any = None, ticket: NotificationTicket | None = None) -> None:
    if ticket is None:
        await tg_send_message(chat_id, text, reply_markup=reply_markup)
    else:
        await send_persistent_notification(ticket, get_settings, tg_send_message_once, chat_id, text, reply_markup)


async def watch_rapid_task_terminal_state(
    ctx: RapidTaskNotificationContext,
    *,
    facade: Any | None = None,
    poll_interval: float = 3.0,
    timeout_seconds: float = 1800.0,
    notification_ticket: NotificationTicket | None = None,
) -> None:
    if not ctx.task_id or timeout_seconds <= 0:
        return
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(float(timeout_seconds), 0.0)
    interval = max(float(poll_interval), 0.0)
    while loop.time() < deadline:
        if notification_ticket is not None and not await notification_is_current(notification_ticket):
            return
        task = await resolved_facade.get_task(ctx.task_id)
        status = str(getattr(task, "status", "") or "").strip().lower()
        if status in _TERMINAL_STATUSES:
            await _send_notification(
                ctx.chat_id,
                _format_terminal_notification(ctx, task, status=status),
                reply_markup=_terminal_failure_keyboard(ctx, task, status=status),
                ticket=notification_ticket,
            )
            return
        if status == "awaiting_confirmation":
            # 命中确认闸门：推确认键盘后结束本轮 watcher；用户点确认/取消会重挂 watcher（确认）或收尾（取消）。
            text, keyboard = _format_confirmation_prompt(ctx, task)
            await _send_notification(ctx.chat_id, text, reply_markup=keyboard, ticket=notification_ticket)
            return
        await asyncio.sleep(interval)


async def schedule_rapid_batch_terminal_notification(chat_id: int, batch_id: str, *, target_label: str | None = None) -> None:
    """整目录/批量提交后挂 batch watcher，轮询到终态推汇总（共N·成功X·失败Y）。"""
    bid = str(batch_id or "").strip()
    if not bid:
        return
    ctx = RapidBatchNotificationContext(chat_id=int(chat_id), batch_id=bid, target_label=target_label)
    await _schedule_notification("batch", ctx)


async def watch_rapid_batch_terminal_state(
    ctx: RapidBatchNotificationContext,
    *,
    facade: Any | None = None,
    poll_interval: float = 3.0,
    timeout_seconds: float = 3600.0,
    notification_ticket: NotificationTicket | None = None,
) -> None:
    if not ctx.batch_id or timeout_seconds <= 0:
        return
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(float(timeout_seconds), 0.0)
    interval = max(float(poll_interval), 0.0)
    while loop.time() < deadline:
        if notification_ticket is not None and not await notification_is_current(notification_ticket):
            return
        batch = await resolved_facade.get_batch(ctx.batch_id)
        status = str(getattr(batch, "status", "") or "").strip().lower()
        if status in _BATCH_TERMINAL_STATUSES:
            await _send_notification(ctx.chat_id, _format_batch_terminal_notification(ctx, batch, status=status), ticket=notification_ticket)
            return
        await asyncio.sleep(interval)


async def schedule_rapid_multi_task_terminal_notification(chat_id: int, task_ids: list[str], *, target_label: str | None = None) -> None:
    """多文件（bridge 整目录/多选）提交后挂一个聚合 watcher：全部到终态后只推一条汇总，避免逐 task 刷屏。"""
    ids = tuple(str(tid).strip() for tid in (task_ids or ()) if str(tid).strip())
    if not ids:
        return
    ctx = RapidMultiTaskNotificationContext(chat_id=int(chat_id), task_ids=ids, target_label=target_label)
    await _schedule_notification("multi", ctx)


async def watch_rapid_multi_task_terminal_state(
    ctx: RapidMultiTaskNotificationContext,
    *,
    facade: Any | None = None,
    poll_interval: float = 3.0,
    timeout_seconds: float = 3600.0,
    notification_ticket: NotificationTicket | None = None,
) -> None:
    if not ctx.task_ids or timeout_seconds <= 0:
        return
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(float(timeout_seconds), 0.0)
    interval = max(float(poll_interval), 0.0)
    terminal: dict[str, Any] = {}
    pending = list(ctx.task_ids)
    while loop.time() < deadline:
        if notification_ticket is not None and not await notification_is_current(notification_ticket):
            return
        still_pending: list[str] = []
        for task_id in pending:
            task = await resolved_facade.get_task(task_id)
            status = str(getattr(task, "status", "") or "").strip().lower()
            if status in _TERMINAL_STATUSES:
                terminal[task_id] = task
            else:
                still_pending.append(task_id)
        pending = still_pending
        if not pending:
            await _send_notification(ctx.chat_id, _format_multi_task_terminal_notification(ctx, terminal), ticket=notification_ticket)
            return
        await asyncio.sleep(interval)
    # 超时仍有未完成项：按已知终态推汇总，其余计入进行中，避免用户等不到任何反馈。
    await _send_notification(ctx.chat_id, _format_multi_task_terminal_notification(ctx, terminal, pending_count=len(pending)), ticket=notification_ticket)


def _format_multi_task_terminal_notification(
    ctx: RapidMultiTaskNotificationContext,
    terminal: dict[str, Any],
    *,
    pending_count: int = 0,
) -> str:
    target_label = ctx.target_label or "-"
    total = len(ctx.task_ids)
    success = 0
    failed = 0
    other = 0
    failure_reasons: dict[str, int] = {}
    for task in terminal.values():
        status = str(getattr(task, "status", "") or "").strip().lower()
        if status == "success":
            success += 1
        elif status == "failed":
            failed += 1
            code = str(getattr(task, "error_code", "") or "NETDISK_RAPID_TASK_FAILED")
            failure_reasons[code] = failure_reasons.get(code, 0) + 1
        else:
            other += 1
    if pending_count:
        header = "⚠️ 批量秒传部分完成（仍有进行中）"
    elif failed == 0 and other == 0:
        header = "✅ 批量秒传完成"
    elif success == 0:
        header = "❌ 批量秒传失败"
    else:
        header = "⚠️ 批量秒传部分成功"
    lines = [
        header,
        f"目标：{target_label}",
        f"共 {total} · 成功 {success} · 失败 {failed}",
    ]
    if other:
        lines.append(f"其他终态 {other}")
    if pending_count:
        lines.append(f"进行中 {pending_count}（可在 /rapid → 任务列表 查看）")
    if failure_reasons:
        lines.append("失败原因：")
        for code, count in sorted(failure_reasons.items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append(f"· {code} ×{count}")
        lines.append("失败项可在 /rapid → 失败任务 中逐个重试。")
    return redact_rapid_text("\n".join(lines))


def _format_confirmation_prompt(ctx: RapidTaskNotificationContext, task: Any) -> tuple[str, dict[str, Any]]:
    from importlib import import_module

    prefix = str(import_module("tg_bot.callbacks.prefixes").CBPrefix.RAPID)
    provider = str(getattr(task, "provider", "") or ctx.provider or "-")
    target_label = ctx.target_label or "-"
    task_id = str(getattr(task, "task_id", "") or ctx.task_id)
    name = str(getattr(task, "pending_name", "") or "-")
    size_text = _format_bytes(getattr(task, "total_bytes", 0))
    retired = (
        getattr(task, "source_type", None) != "provider_share_entry"
        or getattr(task, "target_type", "115_normal") != "115_normal"
        or str(getattr(getattr(task, "route_mode", None), "value", getattr(task, "route_mode", ""))) != "native_only"
    )
    lines = [
        "⏸ 历史任务等待继续入库",
        f"文件：{name}",
        f"大小：{size_text}",
        f"来源：{provider}",
        f"目标：{target_label}",
        f"任务：{task_id}",
        "历史执行入口已退役，请重新发送分享链接。" if retired else "继续后将先尝试 115 秒传；未命中则上传原文件。",
    ]
    keyboard = {
        "inline_keyboard": [
            [
                *([] if retired else [{"text": "✅ 继续入库", "callback_data": f"{prefix}confirm:{task_id}"}]),
                {"text": "❌ 取消", "callback_data": f"{prefix}cancel:{task_id}"},
            ]
        ]
    }
    return redact_rapid_text("\n".join(lines)), keyboard


def _terminal_failure_keyboard(ctx: RapidTaskNotificationContext, task: Any, *, status: str) -> dict[str, Any] | None:
    """失败终态附带自助按钮（重试/去配置检查等），据错误码分类；非失败态返回 None。"""
    if status != "failed":
        return None
    from .error_hints import build_error_hint

    error_code = str(getattr(task, "error_code", "") or "NETDISK_RAPID_TASK_FAILED")
    task_id = str(getattr(task, "task_id", "") or ctx.task_id)
    _text, keyboard = build_error_hint(error_code, task_id=task_id)
    return keyboard


def _notification_file_name(ctx: RapidTaskNotificationContext, task: Any) -> str | None:
    for value in (ctx.file_name, getattr(task, "pending_name", None)):
        normalized = str(value or "").strip()
        if normalized:
            return normalized

    source_path = str(getattr(task, "source_path", "") or "").strip()
    if not source_path or urlparse(source_path).scheme or ("/" not in source_path and "\\" not in source_path):
        return None
    return source_path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].strip() or None


def _notification_target_label(ctx: RapidTaskNotificationContext, task: Any) -> str | None:
    context_label = str(ctx.target_label or "").strip()
    if context_label:
        return context_label

    target_cid = str(getattr(task, "target_cid", "") or "").strip()
    if target_cid == "0":
        return "115 默认目录"
    normalized_cid = _normalize_positive_cid(target_cid)
    if normalized_cid is None:
        return None
    target = resolve_target_dir(normalized_cid)
    return target.label if target.cid == normalized_cid else None


def _notification_provider_label(ctx: RapidTaskNotificationContext, task: Any) -> str | None:
    display_names = {spec.name: spec.display_name for spec in SUPPORTED_SHARE_PROVIDERS}
    for value in (ctx.provider, getattr(task, "provider", None)):
        display_name = display_names.get(str(value or "").strip())
        if display_name:
            return display_name
    return None


def _format_terminal_notification(ctx: RapidTaskNotificationContext, task: Any, *, status: str) -> str:
    titles = {
        "success": "✅ 入库完成",
        "cleaned": "✅ 入库完成",
        "failed": "❌ 入库失败",
        "cancelled": "⚠️ 入库已取消",
        "skipped": "⚠️ 未执行入库",
    }
    lines = [titles.get(status, "⚠️ 入库已结束")]
    if status in {"success", "cleaned"}:
        method = {"target_hash_rapid": "哈希秒传", "target_native_upload": "普通上传"}.get(str(getattr(task, "transfer_mode", "")))
        if method:
            lines.append(f"方式：{method}")
    for label, value in (
        ("文件", _notification_file_name(ctx, task)),
        ("保存到", _notification_target_label(ctx, task)),
        ("来源", _notification_provider_label(ctx, task)),
    ):
        if value:
            lines.append(f"{label}：{value}")
    if status == "failed":
        from .error_hints import terminal_failure_reason

        lines.append(f"原因：{terminal_failure_reason(getattr(task, 'error_code', None), getattr(task, 'error_message', None))}")
    return redact_rapid_text("\n".join(lines))


def _host(url: str) -> str:
    try:
        return str(urlparse(str(url or "")).netloc or "").split("@")[-1].split(":", 1)[0].lower().strip()
    except Exception:
        return ""


def _extract_dir_override(text: str) -> str | None:
    match = _DIR_RE.search(str(text or ""))
    if not match:
        return None
    return _normalize_positive_cid(match.group(1))


def _extract_password(text: str) -> str | None:
    match = _PASSWORD_RE.search(str(text or ""))
    if not match:
        return None
    return _normalize_password(match.group(1))


def _extract_password_from_url(url: str) -> str | None:
    try:
        query = parse_qs(urlparse(str(url or "")).query)
    except Exception:
        return None
    for key in ("pwd", "password", "pass"):
        values = query.get(key) or []
        if values:
            return _normalize_password(values[0])
    return None


def _normalize_password(value: str | None) -> str | None:
    text = str(value or "").strip()
    return text or None


def _normalize_positive_cid(value: str | int | None) -> str | None:
    if value is None:
        return None
    try:
        cid = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    if cid > 0:
        return str(cid)
    return None


@dataclass(frozen=True)
class RapidTaskSummary:
    task_id: str
    provider: str
    status: str
    updated_at: str
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class RapidTaskPage:
    tasks: tuple[RapidTaskSummary, ...]
    next_cursor: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class RapidOperationOutcome:
    ok: bool
    task_id: str | None = None
    status: str | None = None
    error_code: str | None = None
    error_message: str | None = None


async def list_rapid_tasks(
    *,
    status: str | None = None,
    facade: Any | None = None,
    limit: int = 8,
    cursor: str | None = None,
) -> RapidTaskPage:
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return RapidTaskPage(
            tasks=(),
            error_code="NETDISK_RAPID_RUNTIME_UNAVAILABLE",
            error_message=_RUNTIME_UNAVAILABLE_MESSAGE,
        )
    if status == "running":
        return await _list_running_tasks(resolved_facade, limit=limit, cursor=cursor)

    query_status = status
    try:
        raw_tasks, next_cursor = await resolved_facade.list_task_page(limit=limit, cursor=cursor, status=query_status)
    except NetdiskRapidError as exc:
        return RapidTaskPage(tasks=(), error_code=exc.code, error_message=redact_rapid_text(exc.message))
    except Exception as exc:
        return RapidTaskPage(tasks=(), error_code="NETDISK_RAPID_TASK_FAILED", error_message=redact_rapid_text(exc))
    tasks = tuple(_task_summary(item) for item in (raw_tasks or ()))
    return RapidTaskPage(
        tasks=tasks,
        next_cursor=(str(next_cursor) if next_cursor else None),
    )


async def _list_running_tasks(resolved_facade: Any, *, limit: int, cursor: str | None) -> RapidTaskPage:
    collected: list[RapidTaskSummary] = []
    next_cursor = cursor
    seen_cursors: set[str] = set()
    try:
        while len(collected) < limit:
            raw_tasks, page_cursor = await resolved_facade.list_task_page(limit=limit, cursor=next_cursor, status=None)
            page_tasks = tuple(_task_summary(item) for item in (raw_tasks or ()))
            collected.extend(item for item in page_tasks if item.status in _RUNNING_STATUSES)
            if not page_cursor:
                next_cursor = None
                break
            next_cursor = str(page_cursor)
            if next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
    except NetdiskRapidError as exc:
        return RapidTaskPage(tasks=(), error_code=exc.code, error_message=redact_rapid_text(exc.message))
    except Exception as exc:
        return RapidTaskPage(tasks=(), error_code="NETDISK_RAPID_TASK_FAILED", error_message=redact_rapid_text(exc))
    return RapidTaskPage(tasks=tuple(collected[:limit]), next_cursor=next_cursor)


async def retry_rapid_task(task_id: str, *, facade: Any | None = None) -> RapidOperationOutcome:
    return await _operate_rapid_task("retry", task_id, facade=facade)


async def cancel_rapid_task(task_id: str, *, facade: Any | None = None) -> RapidOperationOutcome:
    return await _operate_rapid_task("cancel", task_id, facade=facade)


async def confirm_rapid_task(task_id: str, *, facade: Any | None = None) -> RapidOperationOutcome:
    return await _operate_rapid_task("confirm", task_id, facade=facade)


async def _operate_rapid_task(action: str, task_id: str, *, facade: Any | None = None) -> RapidOperationOutcome:
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return RapidOperationOutcome(
            ok=False,
            task_id=task_id,
            error_code="NETDISK_RAPID_RUNTIME_UNAVAILABLE",
            error_message="秒传运行时未就绪",
        )
    try:
        if action == "retry":
            result = await resolved_facade.retry_task(task_id)
        elif action == "confirm":
            result = await resolved_facade.confirm_task(task_id)
        else:
            result = await resolved_facade.cancel_task(task_id)
    except NetdiskRapidError as exc:
        return RapidOperationOutcome(ok=False, task_id=task_id, error_code=exc.code, error_message=redact_rapid_text(exc.message))
    except Exception as exc:
        return RapidOperationOutcome(ok=False, task_id=task_id, error_code="NETDISK_RAPID_TASK_FAILED", error_message=redact_rapid_text(exc))
    return RapidOperationOutcome(
        ok=True,
        task_id=str(getattr(result, "task_id", task_id) or task_id),
        status=str(getattr(result, "status", "") or "pending"),
    )


async def _capability_check_lines(facade: Any | None) -> list[str]:
    if facade is None:
        return ["来源状态：秒传运行时未就绪"]
    try:
        value = await facade.capability_gateway.get_capabilities()
    except NetdiskRapidError as exc:
        return [f"来源状态：{exc.code} · {redact_rapid_text(exc.message)}"]
    labels = [
        f"{item['label']} {'已配置' if item['configured'] else ('可匿名读取' if item['provider_id'] == 'pan123' else '未配置')}" for item in value["providers"]
    ]
    return ["分享来源：" + "，".join(labels)]


async def build_config_check_text(*, facade: Any | None = None) -> str:
    settings = get_settings()
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    capability_lines = await _capability_check_lines(resolved_facade)
    target = resolve_target_dir(None)
    lines = [
        "🔎 秒传配置检查",
        "",
        f"Rapid：{_enabled_text(getattr(settings, 'NETDISK_RAPID_ENABLED', True))}",
        f"115 Cookie：{_configured_label(getattr(settings, 'CLOUD115_COOKIE', None), 'Cookie')}",
        *capability_lines,
        f"批量并发：{getattr(settings, 'NETDISK_RAPID_BATCH_MAX_CONCURRENCY', 2)}",
        f"临时资源 TTL：{getattr(settings, 'NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS', 3600)} 秒",
        f"清理批大小：{getattr(settings, 'NETDISK_RAPID_CLEANUP_BATCH_SIZE', 20)}",
        f"默认目标目录：{target.label}",
    ]
    return "\n".join(lines)


def _task_summary(item: Any) -> RapidTaskSummary:
    return RapidTaskSummary(
        task_id=str(getattr(item, "task_id", "") or ""),
        provider=str(getattr(item, "provider", "") or "-"),
        status=str(getattr(item, "status", "") or "-"),
        updated_at=_format_time(getattr(item, "updated_at", None)),
        error_code=(str(getattr(item, "error_code", "") or "") or None),
        error_message=(redact_rapid_text(getattr(item, "error_message", "") or "") or None),
    )


def _format_time(value: Any) -> str:
    if value is None:
        return "-"
    try:
        return value.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(value)


def _enabled_text(value: Any) -> str:
    return "✅ 已启用" if bool(value) else "❌ 未启用"


def _configured_text(value: Any) -> str:
    return "✅" if str(value or "").strip() else "❌"


def _configured_word(value: Any) -> str:
    return "已配置" if str(value or "").strip() else "未配置"


def _configured_label(value: Any, label: str) -> str:
    return f"{_configured_text(value)} {label} {_configured_word(value)}"

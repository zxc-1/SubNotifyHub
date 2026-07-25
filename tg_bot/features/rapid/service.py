from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse

from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_send_message
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.options import RapidBatchOptions, RapidOptions
from services.netdisk_rapid.provider_registry import dynamic_openlist_provider_specs, provider_for_host
from services.netdisk_rapid.sanitization import redact_sensitive_text
from tg_bot.common.bg_tasks import spawn_bg_task

_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_DIR_RE = re.compile(r"(?:^|\s)dir\s*[:=]\s*(\d{1,12})(?:\s|$)", re.IGNORECASE)
_PASSWORD_RE = re.compile(r"(?:提取码|提取碼|取码|密[码碼]|password|pwd)\s*[:：=\-]?\s*([0-9A-Za-z]{3,16})", re.IGNORECASE)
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
    host = _host(url)
    if not host:
        return None
    try:
        provider = provider_for_host(host)
    except NetdiskRapidError:
        return None
    if provider == "115_share" and not explicit:
        return None
    return provider


def is_supported_rapid_share_url(url: str, *, explicit: bool = False) -> bool:
    return detect_supported_provider(url, explicit=explicit) is not None


def parse_rapid_input(text: str, *, explicit: bool = True) -> RapidInput | None:
    raw = str(text or "")
    target_override = _extract_dir_override(raw)
    text_password = _extract_password(raw)
    for match in _URL_RE.finditer(raw):
        url = match.group(0).rstrip("，。；;、)")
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
        receipt = await resolved_facade.submit_share(
            raw_url=str(raw_url or "").strip(),
            password=_normalize_password(password),
            target_cid=target.cid,
            target_type="115_normal",
            options=RapidOptions(allow_hybrid_hash=True, allow_upload_fallback=True),
        )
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
    """按 share_lister 判定选择来源类别：native(115) / bridge(夸克·UC) / dynamic(百度等) / unknown。

    unknown 表示拿不到 share_lister（旧 facade 或测试桩）——此时回退到「仅放行挂载路径」的
    dynamic 保守语义，绝不把 provider fid 当路径提交。
    """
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
    """提交选择清单的结果。

    - dir_index 非空（目录「整传」）：对该目录 ref 走整目录秒传。
    - 否则（「秒传选中」）：提交当前 job 勾选的文件。

    按来源分派：
    - dynamic（百度/123/天翼/迅雷/PikPak）：ref 是挂载内 OpenList 路径。整目录走
      submit_openlist_directory（批任务 + batch watcher）；逐文件走 submit_selection。
    - bridge（夸克/UC）：ref 是分享内 fid。整目录/逐文件都走 submit_selection，由 facade
      经 save_selection 转存到临时挂载后逐个建任务（H2：转存文件夹带 owner 租约防传输中被回收）。
    - native（115）：分享已在 115 本盘，picker 不接入；万一到达则诚实拦下。
    """
    from . import pick_jobs

    job = pick_jobs.get_pick_job(token)
    if job is None:
        return "⚠️ 选择会话已过期，请重新发送分享链接。"
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return _RUNTIME_UNAVAILABLE_MESSAGE
    target = resolve_target_dir(None)
    if dir_index is not None:
        return await _submit_rapid_directory(resolved_facade, job, dir_index, target)
    return await _submit_rapid_files(resolved_facade, job, target)


async def preview_or_submit_rapid_directory(token: str, dir_index: int, *, facade: Any | None = None) -> tuple[str, dict[str, Any] | None]:
    """目录「整传」入口。

    - bridge（夸克/UC）：先只读递归展开，返回「即将整传 N 个文件 · 共 X」+ 确认键盘（不提交，
      记住待确认目录到 pick job），确认才真正提交，避免「看着 0 文件却传出一堆」的盲提交。
    - dynamic/native/未知：沿用既有直提逻辑，返回 (结果文案, None)。
    """
    from . import pick_jobs

    job = pick_jobs.get_pick_job(token)
    if job is None:
        return "⚠️ 选择会话已过期，请重新发送分享链接。", None
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return _RUNTIME_UNAVAILABLE_MESSAGE, None
    target = resolve_target_dir(None)
    probe = await probe_rapid_share(job.url, password=job.password, cid=job.cwd_ref)
    entries = tuple(getattr(probe.listing, "entries", ()) or ()) if probe.ok else ()
    if dir_index < 0 or dir_index >= len(entries) or not entries[dir_index].is_dir:
        return "⚠️ 目录已失效，请重新浏览。", None
    dir_entry = entries[dir_index]
    dir_ref = str(dir_entry.ref)
    kind = _selection_source_kind(resolved_facade, job)
    if kind == "native":
        return "⚠️ 115 分享暂不支持整目录秒传，请进入目录逐个选择文件。", None
    if kind == "bridge":
        return await _preview_bridge_directory(resolved_facade, job, dir_ref, dir_entry, target, token)
    if kind == "dynamic":
        return await _preview_dynamic_directory(resolved_facade, job, dir_ref, dir_entry, target, token)
    # 未知来源：非绝对路径 ref 无法整传，诚实拦下（保持既有语义，不建必然失败的批任务）。
    if not dir_ref.startswith("/"):
        return "⚠️ 该来源暂不支持整目录秒传，请进入目录逐个选择文件。", None
    return await _submit_rapid_directory(resolved_facade, job, dir_index, target), None


async def _preview_bridge_directory(
    facade: Any, job: Any, dir_ref: str, dir_entry: Any, target: RapidTargetDir, token: str
) -> tuple[str, dict[str, Any] | None]:
    """bridge（夸克/UC）整传预览：只读递归展开选中目录 fid，返回确认键盘。"""
    from . import pick_jobs

    try:
        file_count, total_bytes = await facade.preview_bridge_selection(raw_url=job.url, password=job.password, refs=[dir_ref])
    except NetdiskRapidError as exc:
        return f"❌ 整传预览失败\n错误码：{exc.code}\n原因：{redact_rapid_text(exc.message)}", None
    except Exception as exc:
        return f"❌ 整传预览失败\n原因：{redact_rapid_text(exc)}", None
    if file_count <= 0:
        return "⚠️ 该目录展开后没有可秒传的文件。", None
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
        return f"❌ 整传预览失败\n错误码：{exc.code}\n原因：{redact_rapid_text(exc.message)}", None
    except Exception as exc:
        return f"❌ 整传预览失败\n原因：{redact_rapid_text(exc)}", None
    if file_count <= 0:
        return "⚠️ 该目录展开后没有可秒传的文件。", None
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
    """确认整传：按来源把待确认目录 ref 真正提交。

    - bridge（夸克/UC）：ref 是分享内 fid → submit_selection 展开转存逐个建任务（聚合 watcher）。
    - dynamic（百度/123 等）：ref 是挂载内路径 → submit_openlist_directory 建批任务（batch watcher）。
    """
    from . import pick_jobs

    job = pick_jobs.get_pick_job(token)
    if job is None:
        return "⚠️ 选择会话已过期，请重新发送分享链接。"
    dir_ref = str(getattr(job, "pending_dir_ref", "") or "").strip()
    if not dir_ref:
        return "⚠️ 没有待确认的整传目录，请重新选择。"
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    if resolved_facade is None:
        return _RUNTIME_UNAVAILABLE_MESSAGE
    target = resolve_target_dir(None)
    kind = _selection_source_kind(resolved_facade, job)
    if kind == "dynamic":
        return await _submit_openlist_directory_and_watch(resolved_facade, job, dir_ref, target)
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
        return "⚠️ 目录已失效，请重新浏览。"
    dir_ref = str(entries[dir_index].ref)
    kind = _selection_source_kind(facade, job)
    if kind == "native":
        return "⚠️ 115 分享暂不支持整目录秒传，请进入目录逐个选择文件。"
    if kind == "bridge":
        # 夸克/UC：目录 ref 是 fid，save_selection 会递归展开成文件后逐个建任务。
        return await _submit_selection_and_watch(facade, job, [dir_ref], target)
    if not dir_ref.startswith("/"):
        return "⚠️ 该来源暂不支持整目录秒传，请进入目录逐个选择文件。"
    # dynamic：整目录批量走 submit_openlist_directory（递归展开为批任务）。
    return await _submit_openlist_directory_and_watch(facade, job, dir_ref, target)


async def _submit_openlist_directory_and_watch(facade: Any, job: Any, dir_ref: str, target: RapidTargetDir) -> str:
    """dynamic 整目录：走 submit_openlist_directory 建批任务（递归展开），挂 batch watcher 推汇总。"""
    try:
        receipt = await facade.submit_openlist_directory(
            path=dir_ref,
            target_cid=target.cid,
            target_type="115_normal",
            options=RapidBatchOptions(allow_hybrid_hash=True, allow_upload_fallback=True, recursive=True),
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


async def _submit_rapid_files(facade: Any, job: Any, target: RapidTargetDir) -> str:
    selected = sorted(job.selected)
    if not selected:
        return "⚠️ 尚未选择任何文件。"
    kind = _selection_source_kind(facade, job)
    if kind == "native":
        return "\n".join(
            [
                "⚠️ 115 分享暂不支持只传勾选的部分文件。",
                "请直接发送单个文件的分享链接，或使用整分享秒传。",
            ]
        )
    refs = selected
    if kind not in {"bridge", "dynamic"}:
        # 未知来源：保守地只放行挂载路径（dynamic 语义），绝不把 fid 当路径提交。
        refs = [ref for ref in selected if str(ref).startswith("/")]
        if not refs:
            return "\n".join(
                [
                    f"⚠️ 该来源暂不支持只传勾选的部分文件（你勾选了 {len(selected)} 个）。",
                    "请改用「进入目录」逐层浏览，或直接发送单个文件的分享链接。",
                ]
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
            options=RapidOptions(allow_hybrid_hash=True, allow_upload_fallback=True),
        )
    except NetdiskRapidError as exc:
        return f"❌ 秒传所选文件失败\n错误码：{exc.code}\n原因：{redact_rapid_text(exc.message)}"
    except Exception as exc:
        return f"❌ 秒传所选文件失败\n原因：{redact_rapid_text(exc)}"
    task_ids = [tid for tid in (str(getattr(receipt, "task_id", "") or "") for receipt in (receipts or ())) if tid]
    if len(task_ids) == 1:
        # 单文件：保留逐任务详细通知（含错误码/重试按钮/确认闸门）。
        await schedule_rapid_task_terminal_notification_for_id(job.chat_id, task_ids[0])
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


async def schedule_rapid_task_terminal_notification(chat_id: int, outcome: RapidSubmitOutcome) -> None:
    if not outcome.ok or not outcome.task_id:
        return
    ctx = RapidTaskNotificationContext(
        chat_id=int(chat_id),
        task_id=str(outcome.task_id),
        provider=outcome.provider,
        target_label=outcome.target_label or outcome.target_cid,
    )
    await spawn_bg_task(
        watch_rapid_task_terminal_state(ctx),
        name=f"tg_rapid_watch:{ctx.task_id}",
        domain="tg_rapid",
        action="watch_terminal",
        task_id=ctx.task_id,
        chat_id=ctx.chat_id,
    )


async def schedule_rapid_task_terminal_notification_for_id(chat_id: int, task_id: str) -> None:
    """按 task_id 重挂终态 watcher（确认恢复后调用），复用已有 watch 逻辑。"""
    tid = str(task_id or "").strip()
    if not tid:
        return
    ctx = RapidTaskNotificationContext(chat_id=int(chat_id), task_id=tid)
    await spawn_bg_task(
        watch_rapid_task_terminal_state(ctx),
        name=f"tg_rapid_watch:{ctx.task_id}",
        domain="tg_rapid",
        action="watch_terminal",
        task_id=ctx.task_id,
        chat_id=ctx.chat_id,
    )


async def watch_rapid_task_terminal_state(
    ctx: RapidTaskNotificationContext,
    *,
    facade: Any | None = None,
    poll_interval: float = 3.0,
    timeout_seconds: float = 1800.0,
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
        task = await resolved_facade.get_task(ctx.task_id)
        status = str(getattr(task, "status", "") or "").strip().lower()
        if status in _TERMINAL_STATUSES:
            await tg_send_message(ctx.chat_id, _format_terminal_notification(ctx, task, status=status))
            return
        if status == "awaiting_confirmation":
            # 命中确认闸门：推确认键盘后结束本轮 watcher；用户点确认/取消会重挂 watcher（确认）或收尾（取消）。
            text, keyboard = _format_confirmation_prompt(ctx, task)
            await tg_send_message(ctx.chat_id, text, reply_markup=keyboard)
            return
        await asyncio.sleep(interval)


async def schedule_rapid_batch_terminal_notification(chat_id: int, batch_id: str, *, target_label: str | None = None) -> None:
    """整目录/批量提交后挂 batch watcher，轮询到终态推汇总（共N·成功X·失败Y）。"""
    bid = str(batch_id or "").strip()
    if not bid:
        return
    ctx = RapidBatchNotificationContext(chat_id=int(chat_id), batch_id=bid, target_label=target_label)
    await spawn_bg_task(
        watch_rapid_batch_terminal_state(ctx),
        name=f"tg_rapid_batch_watch:{ctx.batch_id}",
        domain="tg_rapid",
        action="watch_batch_terminal",
        batch_id=ctx.batch_id,
        chat_id=ctx.chat_id,
    )


async def watch_rapid_batch_terminal_state(
    ctx: RapidBatchNotificationContext,
    *,
    facade: Any | None = None,
    poll_interval: float = 3.0,
    timeout_seconds: float = 3600.0,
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
        batch = await resolved_facade.get_batch(ctx.batch_id)
        status = str(getattr(batch, "status", "") or "").strip().lower()
        if status in _BATCH_TERMINAL_STATUSES:
            await tg_send_message(ctx.chat_id, _format_batch_terminal_notification(ctx, batch, status=status))
            return
        await asyncio.sleep(interval)


async def schedule_rapid_multi_task_terminal_notification(chat_id: int, task_ids: list[str], *, target_label: str | None = None) -> None:
    """多文件（bridge 整目录/多选）提交后挂一个聚合 watcher：全部到终态后只推一条汇总，避免逐 task 刷屏。"""
    ids = tuple(str(tid).strip() for tid in (task_ids or ()) if str(tid).strip())
    if not ids:
        return
    ctx = RapidMultiTaskNotificationContext(chat_id=int(chat_id), task_ids=ids, target_label=target_label)
    await spawn_bg_task(
        watch_rapid_multi_task_terminal_state(ctx),
        name=f"tg_rapid_multi_watch:{ids[0]}",
        domain="tg_rapid",
        action="watch_multi_terminal",
        task_id=ids[0],
        chat_id=ctx.chat_id,
    )


async def watch_rapid_multi_task_terminal_state(
    ctx: RapidMultiTaskNotificationContext,
    *,
    facade: Any | None = None,
    poll_interval: float = 3.0,
    timeout_seconds: float = 3600.0,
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
            await tg_send_message(ctx.chat_id, _format_multi_task_terminal_notification(ctx, terminal))
            return
        await asyncio.sleep(interval)
    # 超时仍有未完成项：按已知终态推汇总，其余计入进行中，避免用户等不到任何反馈。
    await tg_send_message(ctx.chat_id, _format_multi_task_terminal_notification(ctx, terminal, pending_count=len(pending)))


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


def _format_batch_terminal_notification(ctx: RapidBatchNotificationContext, batch: Any, *, status: str) -> str:
    target_label = ctx.target_label or "-"
    batch_id = str(getattr(batch, "batch_id", "") or ctx.batch_id)
    total = int(getattr(batch, "total_count", 0) or 0)
    success = int(getattr(batch, "success_count", 0) or 0)
    failed = int(getattr(batch, "failed_count", 0) or 0)
    skipped = int(getattr(batch, "skipped_count", 0) or 0)
    cancelled = int(getattr(batch, "cancelled_count", 0) or 0)
    header = {
        "success": "✅ 批量秒传完成",
        "partial_success": "⚠️ 批量秒传部分成功",
        "failed": "❌ 批量秒传失败",
        "cancelled": "⚠️ 批量秒传已取消",
    }.get(status, "批量秒传已结束")
    lines = [
        header,
        f"目标：{target_label}",
        f"批次：{batch_id}",
        f"共 {total} · 成功 {success} · 失败 {failed}",
    ]
    if skipped:
        lines.append(f"跳过 {skipped}")
    if cancelled:
        lines.append(f"取消 {cancelled}")
    if failed:
        lines.append("失败项可在 /rapid → 失败任务 中逐个重试。")
    return redact_rapid_text("\n".join(lines))


def _format_confirmation_prompt(ctx: RapidTaskNotificationContext, task: Any) -> tuple[str, dict[str, Any]]:
    from importlib import import_module

    prefix = str(import_module("tg_bot.callbacks.prefixes").CBPrefix.RAPID)
    provider = str(getattr(task, "provider", "") or ctx.provider or "-")
    target_label = ctx.target_label or "-"
    task_id = str(getattr(task, "task_id", "") or ctx.task_id)
    reason = str(getattr(task, "pending_reason", "") or "").strip().lower()
    name = str(getattr(task, "pending_name", "") or "-")
    size_text = _format_bytes(getattr(task, "total_bytes", 0))
    if reason == "openlist_move":
        lines = [
            "⏸ 等待确认",
            f"文件：{name}",
            "确认后开始移动到 115",
        ]
        confirm_text = "✅ 确认移动"
    elif reason == "upload_fallback":
        lines = [
            "⚠️ 无法秒传，需真实上传（会产生流量）",
            f"文件：{name}",
            f"大小：{size_text}",
            f"来源：{provider}",
            f"目标：{target_label}",
            f"任务：{task_id}",
        ]
        confirm_text = "✅ 真实上传"
    else:
        lines = [
            "⚠️ 该文件超过确认阈值",
            f"文件：{name}",
            f"大小：{size_text}",
            f"来源：{provider}",
            f"目标：{target_label}",
            f"任务：{task_id}",
        ]
        confirm_text = "✅ 确认秒传"
    keyboard = {
        "inline_keyboard": [
            [
                {"text": confirm_text, "callback_data": f"{prefix}confirm:{task_id}"},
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


def _format_terminal_notification(ctx: RapidTaskNotificationContext, task: Any, *, status: str) -> str:
    provider = str(getattr(task, "provider", "") or ctx.provider or "-")
    target_label = ctx.target_label or "-"
    task_id = str(getattr(task, "task_id", "") or ctx.task_id)
    if status == "success":
        if str(getattr(task, "transfer_mode", "") or "") == "openlist_move":
            return "✅ 已完成"
        return redact_rapid_text(
            "\n".join(
                [
                    "✅ 秒传成功",
                    f"来源：{provider}",
                    f"目标：{target_label}",
                    f"任务：{task_id}",
                ]
            )
        )
    if status == "failed":
        error_code = str(getattr(task, "error_code", "") or "NETDISK_RAPID_TASK_FAILED")
        error_message = redact_rapid_text(getattr(task, "error_message", "") or "请在 /rapid → 失败任务 中查看详情")
        return redact_rapid_text(
            "\n".join(
                [
                    "❌ 秒传失败",
                    f"来源：{provider}",
                    f"目标：{target_label}",
                    f"任务：{task_id}",
                    f"错误码：{error_code}",
                    f"原因：{error_message}",
                ]
            )
        )
    return redact_rapid_text(
        "\n".join(
            [
                "⚠️ 秒传任务已结束",
                f"状态：{status}",
                f"来源：{provider}",
                f"目标：{target_label}",
                f"任务：{task_id}",
            ]
        )
    )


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
        return ["能力模式：检测失败（秒传运行时未就绪）"]
    try:
        capabilities = await facade.get_openlist_capabilities(refresh=False)
    except NetdiskRapidError as exc:
        return [f"能力模式：检测失败（{redact_rapid_text(exc.message)}）"]
    if capabilities.mode == "legacy_create_probe":
        return ["能力模式：兼容检测（首次任务时验证）"]
    by_provider = {item.provider: item for item in capabilities.providers}
    names: list[str] = []
    for spec in dynamic_openlist_provider_specs():
        item = by_provider.get(spec.name)
        if item is None or not item.temporary_storage:
            # 先判「此版能否支持」，再判「配没配」，与 Admin 能力视图顺序一致。
            state = "不支持"
        elif not item.configured:
            state = "未配置"
        else:
            state = "可用"
        names.append(f"{spec.display_name} {state}")
    return ["动态来源：" + "，".join(names), "能力模式：实时发现"]


async def build_config_check_text(*, facade: Any | None = None) -> str:
    settings = get_settings()
    resolved_facade = _coerce_facade(facade) or get_rapid_facade()
    capability_lines = await _capability_check_lines(resolved_facade)
    target = resolve_target_dir(None)
    cloud115_open_token = getattr(settings, "CLOUD115_OPEN_ACCESS_TOKEN", None)
    lines = [
        "🔎 秒传配置检查",
        "",
        f"Rapid：{_enabled_text(getattr(settings, 'NETDISK_RAPID_ENABLED', True))}",
        (
            "OpenList："
            f"{_configured_label(getattr(settings, 'NETDISK_RAPID_OPENLIST_BASE_URL', None), 'Base URL')} / "
            f"{_configured_label(getattr(settings, 'NETDISK_RAPID_OPENLIST_TOKEN', None), 'Token')}"
        ),
        f"115 普通通道：{_configured_label(getattr(settings, 'CLOUD115_COOKIE', None), 'Cookie')}",
        f"115 Open 通道：{_configured_text(cloud115_open_token)} {_configured_word(cloud115_open_token)}",
        *capability_lines,
        (
            "Hybrid Hash："
            f"{_enabled_text(getattr(settings, 'NETDISK_RAPID_ALLOW_HYBRID_HASH', False))}"
            f"（上限 {_format_bytes(getattr(settings, 'NETDISK_RAPID_HYBRID_MAX_BYTES', 0))}）"
        ),
        (
            "Upload Fallback："
            f"{_enabled_text(getattr(settings, 'NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED', False))}"
            f"（上限 {_format_bytes(getattr(settings, 'NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES', 0))}，真实上传会产生流量）"
        ),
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


def _format_bytes(value: Any) -> str:
    try:
        size = int(value or 0)
    except (TypeError, ValueError):
        size = 0
    if size <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    amount = float(size)
    unit = units[0]
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            break
        amount /= 1024
    return f"{amount:.1f} {unit}" if unit != "B" else f"{int(amount)} B"

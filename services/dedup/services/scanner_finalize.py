from __future__ import annotations

import asyncio
from importlib import import_module
from inspect import isawaitable
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlsplit

from core.time_utils import utc_now_iso_z

from ..models import ScanOptions
from ..stores.scan_store import ScanResult, ScanSummary
from . import scanner as core
from .strm_catalog_builder import _normalize_cloud_path


def _scanner_collect_module():
    return import_module("services.dedup.services.scanner_collect")


def _scanner_grouping_module():
    return import_module("services.dedup.services.scanner_grouping")


async def get_results(scanner: Any, task_id: str) -> Any:
    groups = await scanner._task_store.get_results(task_id)
    if groups is not None:
        return groups
    history_result = await _load_history_result(task_id)
    return history_result.groups if history_result is not None else None


async def get_duplicate_groups(scanner: Any, task_id: str | None = None) -> Any:
    groups, _effective_task_id = await get_duplicate_groups_with_task_id(scanner, task_id)
    return groups


async def _load_history_result(task_id: str) -> Any:
    from services.dedup import get_scan_store

    return await get_scan_store().load(task_id)


async def _load_latest_history_result() -> Any:
    from services.dedup import get_scan_store

    store = get_scan_store()
    entries, _total = await store.list_history(page=1, page_size=1, status="completed")
    if not entries:
        return None
    return await store.load(entries[0].task_id)


async def _groups_from_history_result(result: Any) -> tuple[Any, str | None]:
    if result is None:
        return None, None
    return result.groups, result.task_id


def _scanner_account_identity(scanner: Any) -> str:
    configured = str(getattr(scanner, "_account_identity", "") or "").strip()
    if configured:
        return configured
    resolver = getattr(scanner, "_provenance_resolver", None)
    return str(getattr(resolver, "_account_identity", "") or "").strip()


def _owned_115_file_ids_from_files(files: Any) -> set[str]:
    return set(_owned_115_files_by_reference_from_files(files))


def _owned_115_files_by_reference_from_files(files: Any) -> dict[str, dict[str, Any]]:
    owned_files: dict[str, dict[str, Any]] = {}
    ambiguous_references: set[str] = set()
    for file in files or ():
        if str(getattr(file, "data_source", "") or "").strip() != "115":
            continue
        file_id = str(getattr(file, "file_id", "") or "").strip()
        if not file_id.isdecimal():
            continue
        parent_cid = getattr(file, "parent_id", None)
        try:
            parent_cid = int(parent_cid) if parent_cid is not None else None
        except (TypeError, ValueError):
            parent_cid = None
        facts = {"cloud115_file_id": file_id, "cloud115_parent_cid": parent_cid}
        references = {file_id}
        pick_code = str(getattr(file, "pick_code", "") or "").strip()
        if pick_code:
            references.add(pick_code)
        for reference in references:
            if reference in ambiguous_references:
                continue
            previous = owned_files.get(reference)
            if previous is not None and previous["cloud115_file_id"] != file_id:
                owned_files.pop(reference, None)
                ambiguous_references.add(reference)
                continue
            owned_files[reference] = dict(facts)
    return owned_files


def _owned_115_files_by_path_from_files(files: Any) -> dict[str, dict[str, Any]]:
    owned_files: dict[str, dict[str, Any]] = {}
    ambiguous_paths: set[str] = set()
    for file in files or ():
        if str(getattr(file, "data_source", "") or "").strip() != "115":
            continue
        file_id = str(getattr(file, "file_id", "") or "").strip()
        path_key = _normalize_cloud_path(getattr(file, "path", ""))
        if not file_id.isdecimal() or not path_key or path_key in ambiguous_paths:
            continue
        parent_cid = getattr(file, "parent_id", None)
        try:
            parent_cid = int(parent_cid) if parent_cid is not None else None
        except (TypeError, ValueError):
            parent_cid = None
        facts = {"cloud115_file_id": file_id, "cloud115_parent_cid": parent_cid}
        previous = owned_files.get(path_key)
        if previous is not None and previous["cloud115_file_id"] != file_id:
            owned_files.pop(path_key, None)
            ambiguous_paths.add(path_key)
            continue
        owned_files[path_key] = facts
    return owned_files


def _owned_115_file_ids(groups: list[Any]) -> set[str]:
    owned_ids: set[str] = set()
    for group in groups:
        owned_ids.update(_owned_115_file_ids_from_files(getattr(group, "files", None)))
    return owned_ids


def _owned_115_files_by_reference(groups: list[Any]) -> dict[str, dict[str, Any]]:
    files: list[Any] = []
    for group in groups:
        files.extend(getattr(group, "files", None) or ())
    return _owned_115_files_by_reference_from_files(files)


def _owned_115_files_by_path(groups: list[Any]) -> dict[str, dict[str, Any]]:
    files: list[Any] = []
    for group in groups:
        files.extend(getattr(group, "files", None) or ())
    return _owned_115_files_by_path_from_files(files)


def _strm_file_id(target_url: str) -> str:
    raw = str(target_url or "").strip()
    if not raw:
        return ""
    try:
        query = parse_qs(urlsplit(raw).query)
    except ValueError:
        return ""
    values = query.get("fileId") or query.get("file_id") or [""]
    return str(values[0] or "").strip()


async def _call_ownership_facts(ownership_facts: Any, target_url: str) -> Any:
    if ownership_facts is None:
        return None
    result = ownership_facts(target_url)
    if isawaitable(result):
        result = await result
    return result


def _compose_ownership_facts(
    primary: Any,
    fallback: Any,
) -> Callable[[str], Any]:
    async def _combined(target_url: str) -> Any:
        primary_result = await _call_ownership_facts(primary, target_url)
        if getattr(primary_result, "get", None) is not None and str(primary_result.get("verified_account_identity") or "").strip():
            return primary_result
        fallback_result = await _call_ownership_facts(fallback, target_url)
        if getattr(fallback_result, "get", None) is not None and str(fallback_result.get("verified_account_identity") or "").strip():
            return fallback_result
        return primary_result if primary_result is not None else fallback_result

    return _combined


def _ownership_facts_from_scan(scanner: Any, groups: list[Any]) -> Callable[[str], Any] | None:
    account_identity = _scanner_account_identity(scanner)
    owned_files = dict(getattr(scanner, "_owned_cloud115_files_by_reference", {}) or {})
    owned_paths = dict(getattr(scanner, "_owned_cloud115_files_by_path", {}) or {})
    if not owned_files:
        # Direct callers/tests may persist a pre-collected group snapshot. The
        # normal run_scan path populates the complete source snapshot first.
        owned_files = _owned_115_files_by_reference(groups)
    if not owned_paths:
        owned_paths = _owned_115_files_by_path(groups)
    if not owned_files:
        for reference in set(getattr(scanner, "_owned_cloud115_file_ids", set()) or ()):
            normalized = str(reference or "").strip()
            if normalized.isdecimal():
                owned_files[normalized] = {"cloud115_file_id": normalized, "cloud115_parent_cid": None}
    if not account_identity or (not owned_files and not owned_paths):
        return None

    async def _facts(target_url: str) -> dict[str, Any] | None:
        reference = _strm_file_id(target_url)
        file_facts = owned_files.get(reference)
        if file_facts is None:
            file_facts = owned_paths.get(_normalize_cloud_path(target_url))
        if file_facts is not None:
            return {
                "ownership_hint": "owned",
                "verified_account_identity": account_identity,
                **file_facts,
            }
        return None

    return _facts


async def _rebuild_strm_catalog(scanner: Any, groups: list[Any]) -> list[Any]:
    builder = getattr(scanner, "_strm_catalog_builder", None)
    if builder is None:
        return []
    rebuild = getattr(builder, "rebuild", None)
    if not callable(rebuild):
        return []
    derived_facts = _ownership_facts_from_scan(scanner, groups)
    original_facts = getattr(builder, "_ownership_facts", None) if hasattr(builder, "_ownership_facts") else None
    try:
        if derived_facts is not None and hasattr(builder, "_ownership_facts"):
            builder._ownership_facts = _compose_ownership_facts(derived_facts, original_facts) if original_facts is not None else derived_facts
        rows = await rebuild()
        return list(rows or ())
    finally:
        if derived_facts is not None and hasattr(builder, "_ownership_facts"):
            builder._ownership_facts = original_facts


async def _enrich_group_provenance(scanner: Any, task_id: str, groups: list[Any]) -> None:
    resolver = getattr(scanner, "_provenance_resolver", None)
    if resolver is None:
        return
    resolve = getattr(resolver, "resolve", None)
    if not callable(resolve):
        return
    for group in groups:
        files = getattr(group, "files", None) or []
        for file in files:
            if file is None:
                continue
            provenance = await resolve(file, task_id=task_id)
            if provenance is None:
                continue
            file.provenance = provenance


async def _materialize_scan_groups(scanner: Any, task_id: str, groups: list[Any]) -> list[Any]:
    catalog_rows = await _rebuild_strm_catalog(scanner, groups)
    await _enrich_group_provenance(scanner, task_id, groups)

    from .result_materializer import materialize_result_groups

    return materialize_result_groups(groups, catalog_rows)


async def get_duplicate_groups_with_task_id(scanner: Any, task_id: str | None = None) -> tuple[Any, str | None]:
    if task_id:
        groups = await scanner._task_store.get_results(task_id)
        if groups is not None:
            return groups, task_id
        return await _groups_from_history_result(await _load_history_result(task_id))

    latest_task = await scanner._task_store.get_latest_completed_task()
    if latest_task:
        groups = await scanner._task_store.get_results(latest_task.task_id)
        if groups is not None:
            return groups, latest_task.task_id
        return await _groups_from_history_result(await _load_history_result(latest_task.task_id))
    return await _groups_from_history_result(await _load_latest_history_result())


def _summarize_groups(groups: list[Any]) -> tuple[int, int, int]:
    total_groups = len(groups)
    total_files = sum(group.file_count for group in groups)
    total_reclaimable = sum(group.reclaimable_size for group in groups)
    return total_groups, total_files, total_reclaimable


def _normalize_scan_options(options: Any) -> ScanOptions:
    if isinstance(options, ScanOptions):
        return options
    target = getattr(options, "target", "all")
    if target not in ("115", "emby", "all"):
        target = "all"
    return ScanOptions(
        target=target,
        video_only=bool(getattr(options, "video_only", True)),
        recursive=bool(getattr(options, "recursive", True)),
        path_filter=getattr(options, "path_filter", None),
        scope_cid=getattr(options, "scope_cid", None),
        emby_library=getattr(options, "emby_library", None),
        incremental=bool(getattr(options, "incremental", False)),
    )


async def _persist_scan_history(
    scanner: Any,
    task_id: str,
    options: Any,
    groups: list[Any],
    *,
    total_groups: int,
    total_files: int,
    total_reclaimable: int,
    total_scanned: int,
    materialized: bool = False,
) -> None:
    if not all(hasattr(group, "to_dict") for group in groups):
        return

    if not materialized:
        groups = await _materialize_scan_groups(scanner, task_id, groups)
    total_groups, total_files, total_reclaimable = _summarize_groups(groups)

    from services.dedup import get_index_service, get_scan_store

    task = await scanner._task_store.get_task(task_id)
    scan_time = getattr(task, "completed_at", None) or utc_now_iso_z(timespec="seconds")
    result = ScanResult(
        task_id=task_id,
        scan_time=scan_time,
        options=_normalize_scan_options(options),
        summary=ScanSummary(
            duplicate_groups=total_groups,
            duplicate_files=total_files,
            reclaimable_size=total_reclaimable,
            total_scanned=total_scanned,
        ),
        groups=groups,
        status="completed",
    )
    await get_scan_store().save(result)
    await get_index_service().replace_task_snapshot(task_id, groups)


def _cleanup_runtime_state(scanner: Any, task_id: str) -> None:
    scanner._running_tasks.pop(task_id, None)
    scanner._cancel_flags.pop(task_id, None)
    scanner._pause_flags.pop(task_id, None)
    scanner._pause_events.pop(task_id, None)
    scanner._scan_stats.pop(task_id, None)


async def _notify_completion(
    scanner: Any,
    task_id: str,
    progress_callback: Optional[Callable[[Any], None]],
) -> None:
    if not progress_callback:
        return
    task = await scanner._task_store.get_task(task_id)
    if task:
        try:
            progress_callback(task)
        except Exception:
            core.logger.warn(
                "⚠️ 扫描完成通知已降级：进度回调抛出异常，但任务已完成，已忽略回调失败。建议检查上层订阅者实现。",
                任务ID=task_id,
                exc_info=True,
            )


async def run_scan(
    scanner: Any,
    task_id: str,
    options: Any,
    progress_callback: Optional[Callable[[Any], None]] = None,
) -> None:
    try:
        scanner_collect = _scanner_collect_module()
        scanner_grouping = _scanner_grouping_module()
        await scanner._task_store.start_task(task_id)

        files, incremental_result = await scanner_collect.collect_files(
            scanner,
            task_id,
            options,
            progress_callback,
        )
        if scanner._cancel_flags.get(task_id):
            return

        if options.incremental and incremental_result:
            core.logger.detail(
                "增量扫描统计 - 新增=%d 修改=%d 已存在=%d 已删除=%d",
                incremental_result.total_new,
                incremental_result.total_modified,
                incremental_result.total_existing,
                incremental_result.total_deleted,
            )

        groups = await scanner_grouping.group_duplicates(
            scanner,
            task_id,
            files,
            options,
            progress_callback,
        )
        if scanner._cancel_flags.get(task_id):
            return

        state_files = getattr(incremental_result, "state_files", files) if incremental_result is not None else files
        scanner._owned_cloud115_files_by_reference = _owned_115_files_by_reference_from_files(state_files)
        scanner._owned_cloud115_files_by_path = _owned_115_files_by_path_from_files(state_files)
        scanner._owned_cloud115_file_ids = set(scanner._owned_cloud115_files_by_reference)
        await scanner_collect.update_incremental_state(scanner, task_id, options.target, state_files)
        groups = await _materialize_scan_groups(scanner, task_id, groups)
        total_groups, total_files, total_reclaimable = _summarize_groups(groups)
        await scanner._task_store.set_results(task_id, groups)
        await scanner._task_store.complete_task(
            task_id,
            duplicate_groups=total_groups,
            duplicate_files=total_files,
            reclaimable_size=total_reclaimable,
        )
        await _persist_scan_history(
            scanner,
            task_id,
            options,
            groups,
            total_groups=total_groups,
            total_files=total_files,
            total_reclaimable=total_reclaimable,
            total_scanned=len(files),
            materialized=True,
        )
        await _notify_completion(scanner, task_id, progress_callback)
    except asyncio.CancelledError:
        core.logger.warn("⚠️ 扫描任务已取消：检测到取消标志，已停止后续扫描。建议如需继续请重新创建任务。", 任务ID=task_id)
        task = await scanner._task_store.get_task(task_id)
        if task is None or getattr(task, "status", None) != "cancelled":
            await scanner._task_store.cancel_task(task_id)
    except Exception as exc:
        core.logger.fail(
            "❌ 扫描任务失败：扫描过程中发生未处理异常。建议查看错误堆栈并检查数据源连通性。",
            任务ID=task_id,
            错误=type(exc).__name__,
            exc_info=True,
        )
        await scanner._task_store.fail_task(task_id, str(exc))
    finally:
        _cleanup_runtime_state(scanner, task_id)

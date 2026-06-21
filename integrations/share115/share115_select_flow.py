from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.suppress import safe_hash8

from .share115_errors import Share115Error, classify_share115_error
from .share115_extract import extract_share_title
from .share115_resolve import (
    RESOLVE_CACHE,
    biz,
)
from .share115_resolve_helpers import (
    cache_resolve_result,
    compute_root_sig,
    fallback_hint_result,
    folder_result,
    load_persistent_cache_hit,
    log_root_snapshot,
    maybe_heal_single_root_dir,
    prioritize_root_dirs,
    resolve_cache_keys,
    root_video_result,
    run_bfs_scan,
    snap_paged_files,
)


@dataclass(slots=True)
class Share115VideoSelectionState:
    share_title: str = ""
    root_sig: str = ""
    root_files: list[Any] = field(default_factory=list)
    root_paging: dict[str, Any] = field(default_factory=dict)
    dirs: list[Any] = field(default_factory=list)
    best_found: dict[str, Any] | None = None
    fallback: bool = False
    filename: str = ""
    hint_name: str = ""
    dir_path: list[Any] = field(default_factory=list)
    video_count: int = 0
    video_count_scope: str = "unknown"
    reason: str = ""
    reason_code: str = ""
    error: Any = None


def _merge_payload_state(payload: dict[str, Any]) -> dict[str, Any]:
    raw_fallback = payload.get("fallback")
    if isinstance(raw_fallback, bool):
        fallback = raw_fallback
    else:
        fallback = str(raw_fallback or "").strip().lower() in {"1", "true", "yes", "on"}
    state = Share115VideoSelectionState(
        share_title=str(payload.get("share_title") or ""),
        root_sig=str(payload.get("root_sig") or ""),
        root_files=list(payload.get("root_files") or []),
        root_paging=dict(payload.get("root_paging") or {}),
        dirs=list(payload.get("dirs") or []),
        best_found=payload.get("best_found"),
        fallback=fallback,
        filename=str(payload.get("filename") or ""),
        hint_name=str(payload.get("hint_name") or ""),
        dir_path=list(payload.get("dir_path") or []),
        video_count=_safe_int(payload.get("video_count")),
        video_count_scope=str(payload.get("video_count_scope") or "unknown"),
        reason=str(payload.get("reason") or ""),
        reason_code=str(payload.get("reason_code") or ""),
        error=payload.get("error"),
    )
    merged = dict(payload)
    merged.update(
        {
            "share_title": state.share_title,
            "fallback": state.fallback,
            "filename": state.filename,
            "hint_name": state.hint_name,
            "video_count": state.video_count,
            "video_count_scope": state.video_count_scope,
        }
    )
    return merged


def _safe_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


async def resolve_best_video_for_share(client, **kwargs):
    share_code = kwargs["share_code"]
    receive_code = kwargs.get("receive_code")
    max_depth = kwargs.get("max_depth", 3)
    max_dir_scans = kwargs.get("max_dir_scans", 10)
    with biz.entry(
        domain="115",
        action="分享解析",
        group_title="115 分享解析",
        share_code=safe_hash8(share_code),
        receive_code=bool(receive_code),
        max_depth=max_depth,
        max_dir_scans=max_dir_scans,
    ):
        mem_key, persistent_key = resolve_cache_keys(
            share_code=share_code,
            receive_code=receive_code,
            max_depth=max_depth,
            max_dir_scans=max_dir_scans,
        )
        biz.step("检查缓存", i=1, total=5, cache="mem")
        cached = RESOLVE_CACHE.get(mem_key)
        if isinstance(cached, dict) and cached.get("ok") is not None:
            biz.ok("命中内存缓存", ok=bool(cached.get("ok")), 原因=str(cached.get("reason") or ""))
            payload = dict(cached)
        else:
            try:
                raw_payload, root_files, root_paging = await snap_paged_files(
                    client,
                    share_code=share_code,
                    receive_code=receive_code,
                    cid=0,
                )
            except Exception as exc:
                if isinstance(exc, Share115Error):
                    classified = classify_share115_error(exc)
                    payload = await cache_resolve_result(
                        {
                            "ok": False,
                            "reason": f"snap_root_failed:{classified.get('reason_code')}",
                            "reason_code": classified.get("reason_code"),
                            "error": classified,
                            "video_count_scope": "unknown",
                        },
                        mem_key=mem_key,
                        persistent_key=persistent_key,
                        root_sig="",
                        ttl=5,
                    )
                else:
                    payload = await cache_resolve_result(
                        {"ok": False, "reason": f"snap_root_failed:{exc}", "video_count_scope": "unknown"},
                        mem_key=mem_key,
                        persistent_key=persistent_key,
                        root_sig="",
                        ttl=5,
                    )
            else:
                share_title = extract_share_title(raw_payload)
                root_files = await maybe_heal_single_root_dir(
                    client,
                    share_code=share_code,
                    receive_code=receive_code,
                    root_files=root_files,
                )
                root_sig = compute_root_sig(root_files)
                persistent_hit = await load_persistent_cache_hit(
                    persistent_key=persistent_key,
                    root_sig=root_sig,
                )
                if persistent_hit:
                    payload = await cache_resolve_result(
                        persistent_hit,
                        mem_key=mem_key,
                        persistent_key=persistent_key,
                        root_sig=root_sig,
                    )
                else:
                    log_root_snapshot(
                        payload=raw_payload,
                        root_files=root_files,
                        share_title=share_title,
                    )
                    root_result = root_video_result(
                        root_files=root_files,
                        root_paging=root_paging,
                        share_title=share_title,
                    )
                    if root_result:
                        payload = await cache_resolve_result(
                            root_result,
                            mem_key=mem_key,
                            persistent_key=persistent_key,
                            root_sig=root_sig,
                        )
                    else:
                        dirs = prioritize_root_dirs(root_files)
                        best_found = await run_bfs_scan(
                            client,
                            share_code=share_code,
                            receive_code=receive_code,
                            max_depth=max_depth,
                            max_dir_scans=max_dir_scans,
                            dirs=dirs,
                        )
                        if best_found:
                            payload = await cache_resolve_result(
                                folder_result(best_found=best_found, share_title=share_title),
                                mem_key=mem_key,
                                persistent_key=persistent_key,
                                root_sig=root_sig,
                            )
                        else:
                            fallback_result = fallback_hint_result(
                                share_title=share_title,
                                dirs=dirs,
                            )
                            if fallback_result:
                                payload = await cache_resolve_result(
                                    fallback_result,
                                    mem_key=mem_key,
                                    persistent_key=persistent_key,
                                    root_sig=root_sig,
                                )
                            else:
                                payload = await cache_resolve_result(
                                    {"ok": False, "reason": "no_video_found", "video_count_scope": "unknown"},
                                    mem_key=mem_key,
                                    persistent_key=persistent_key,
                                    root_sig=root_sig,
                                    ttl=10,
                                )

    return _merge_payload_state(payload)


__all__ = ["Share115VideoSelectionState", "resolve_best_video_for_share"]

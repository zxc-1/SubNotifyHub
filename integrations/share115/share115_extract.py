"""Helpers to extract file lists/titles from 115 share responses.

Root cause addressed:
Some 115 share/snap payload variants (often when a share root contains a *single folder*)
do NOT reliably mark that entry as a directory (missing/odd `is_dir`, no `fid`, etc.).

When we mis-classify that folder as a file:
  - BFS cannot descend -> we never see episode filenames like "S01E.."
  - TMDB hint becomes only the outer folder/share title -> wrong movie/TV guess

So we add extra dir-detection heuristics:
  - Treat non-zero numeric flags as truthy (e.g. is_dir=2)
  - If no `fid` but `cid` exists, size==0, name has no extension, and no pick_code -> likely folder
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

from core.logging import get_biz_logger_adapter

from .share115_models import ShareFile

__all__ = ["extract_share_files", "extract_share_title"]

logger = get_biz_logger_adapter(__name__)


def _as_int(v: Any) -> int:
    try:
        return int(v)
    except (ValueError, TypeError) as e:
        logger.detail(f"整数转换失败 - 输入值={v!r}, 原因={type(e).__name__}")
        return 0


def _brief_raw_item(it: Dict[str, Any]) -> Dict[str, Any]:
    """Pick a stable subset of fields for debugging 115 payload shape."""
    if not isinstance(it, dict):
        return {"_type": str(type(it))}
    keys = list(it.keys())
    # common keys observed in 115 webapi variants
    pick = {}
    for k in (
        "n",
        "name",
        "file_name",
        "fid",
        "file_id",
        "id",
        "cid",
        "pid",
        "pcid",
        "is_dir",
        "is_folder",
        "folder",
        "ico",
        "fc",
        "file_category",
        "type",
        "pick_code",
        "pc",
        "s",
        "size",
        "file_size",
        "sha",
        "md5",
        "t",
        "te",
        "utime",
        "ptime",
    ):
        if k in it:
            v = it.get(k)
            # shorten big strings
            if isinstance(v, str) and len(v) > 120:
                v = v[:120] + "…"
            pick[k] = v
    pick["_keys"] = keys[:60]
    pick["_keys_more"] = len(keys) - min(len(keys), 60)
    return pick


def _payload_items(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    root = payload or {}
    data = root.get("data") if isinstance(root, dict) else None
    if not isinstance(data, dict):
        data = root if isinstance(root, dict) else {}
    items = data.get("list") or data.get("filelist") or data.get("files") or data.get("items") or []
    return items if isinstance(items, list) else []


def _is_fileish_name(name: str) -> bool:
    low_name = name.lower()
    has_ext = "." in low_name and len(low_name.rsplit(".", 1)[-1]) <= 6
    ext = ("." + low_name.rsplit(".", 1)[-1]) if has_ext else ""
    return bool(has_ext and ext and ext not in {".", ".."})


def _flag_is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "2")
    return bool(value)


def _infer_is_dir(item: Dict[str, Any], name: str) -> bool:
    is_dir = any(_flag_is_truthy(item.get(key)) for key in ("is_dir", "is_folder", "folder", "isFolder"))

    folder_type = item.get("ico") or item.get("type") or item.get("file_category") or item.get("fc")
    folder_type = str(folder_type).lower().strip() if folder_type is not None else ""
    low_name = name.lower()
    fileish = _is_fileish_name(name)

    if (not is_dir) and folder_type in ("folder", "dir", "directory"):
        is_dir = True
    if (not is_dir) and (not fileish) and (re.search(r"\bseason\s*\d+\b", low_name) or re.search(r"\bs\d{1,2}\b", low_name)):
        is_dir = True
    return is_dir


def _normalized_item_ids(item: Dict[str, Any]) -> tuple[str, str]:
    cid_raw = item.get("cid")
    cid = str(cid_raw).strip() if cid_raw not in (None, "") else ""
    fid_raw = item.get("fid") or item.get("file_id") or item.get("fileId") or item.get("id") or item.get("fileid")
    fid = str(fid_raw).strip() if fid_raw not in (None, "") else ""
    return cid, fid


def _should_force_directory(item: Dict[str, Any], *, fileish: bool, fid: str, cid: str, size: int) -> bool:
    if fileish or fid or size != 0:
        return False
    pc = item.get("pick_code") or item.get("pc")
    has_pick = bool(str(pc).strip()) if pc is not None else False
    return (not has_pick) and bool(cid and cid not in ("0", "None"))


def extract_share_files(payload: Dict[str, Any]) -> List[ShareFile]:
    """Extract file list from share/snap response (tolerant to shape variations).

    P0 fix: do field normalization first (dir_id/file_id), then decide `chosen`,
    and only then apply empty checks. This avoids dropping directory entries when
    115 payload fields drift (cid/fid/id variants).
    """
    out: List[ShareFile] = []
    skipped_no_id = 0

    for it in _payload_items(payload):
        if not isinstance(it, dict):
            continue

        name = str(it.get("n") or it.get("file_name") or it.get("name") or "").strip()
        if not name:
            continue

        is_dir = _infer_is_dir(it, name)
        fileish = _is_fileish_name(name)
        size = _as_int(it.get("s") or it.get("file_size") or it.get("size") or 0)
        cid, fid = _normalized_item_ids(it)
        if (not is_dir) and _should_force_directory(it, fileish=fileish, fid=fid, cid=cid, size=size):
            is_dir = True

        # NOTE:
        # - `cid` is often the *parent/current directory id* in share/snap.
        # - Folder items typically carry their own id in fid/file_id/id.
        # - Some payload variants only provide cid for folder items; keep it as a last-resort fallback.
        dir_id = fid or (cid if cid not in ("0", "None") else "")
        file_id = fid or (cid if cid not in ("0", "None") else "")

        chosen = dir_id if is_dir else file_id
        if not chosen:
            if skipped_no_id < 5:
                logger.detail("share115 skip item missing id：操作异常：%s", _brief_raw_item(it))
                skipped_no_id += 1
            continue

        out.append(ShareFile(file_id=chosen, name=name, size=size, is_dir=is_dir))

    return out


def extract_share_title(payload: Dict[str, Any]) -> str:
    """Best-effort extract share title from share/snap payload.

    115 webapi response shape is not stable; we try several common keys.
    """
    root = payload or {}
    data = root.get("data") if isinstance(root, dict) else None
    if not isinstance(data, dict):
        data = root if isinstance(root, dict) else {}

    # Common locations
    candidates = []
    for k in ("share_title", "share_name", "title", "name"):
        v = data.get(k)
        if isinstance(v, str) and v.strip():
            candidates.append(v.strip())
    for k in ("shareinfo", "share_info", "share"):
        info = data.get(k)
        if isinstance(info, dict):
            for kk in ("share_title", "title", "name"):
                v = info.get(kk)
                if isinstance(v, str) and v.strip():
                    candidates.append(v.strip())
    # Heuristic: pick the longest non-empty title
    candidates = [c for c in candidates if c and len(c) >= 2]
    if not candidates:
        return ""
    candidates.sort(key=lambda x: len(x), reverse=True)
    return candidates[0]

"""秒传多文件选择态（pick job）—— 进程内存储。

单容器 APP_ROLE=all，选择态放进程内即可（见部署不变量）。每个 job 保存：
- 浏览定位：cwd_ref（当前层 cid/path）+ breadcrumb（面包屑，供返回上层）+ page（分页）
- 勾选态：selected（跨页/跨层保留的文件 ref 集合）

TG callback_data ≤ 64B，只带 token + 短索引/ref；清单本身按需重新 probe。
job 带 TTL，惰性过期清理，避免长期泄漏。
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field

_DEFAULT_TTL_SECONDS = 1800.0
_ROOT_REF = "0"
_ROOT_LABEL = "根目录"


@dataclass
class RapidPickJob:
    token: str
    chat_id: int
    user_id: int
    url: str
    password: str | None
    target_cid_override: str | None = None
    cwd_ref: str = _ROOT_REF
    current_label: str = _ROOT_LABEL
    page: int = 0
    selected: set[str] = field(default_factory=set)
    # 面包屑：从根到当前层的父级 (ref, label) 列表；不含当前层。
    breadcrumb: list[tuple[str, str]] = field(default_factory=list)
    # bridge 整目录「整传」预览确认态：待确认的目录 ref/名称（None = 无待确认整传）。
    pending_dir_ref: str | None = None
    pending_dir_label: str | None = None
    created_at: float = field(default_factory=time.monotonic)
    updated_at: float = field(default_factory=time.monotonic)


_JOBS: dict[str, RapidPickJob] = {}


def reset_pick_jobs() -> None:
    _JOBS.clear()


def create_pick_job(
    *, chat_id: int, user_id: int, url: str, password: str | None, target_cid_override: str | None = None, ttl: float = _DEFAULT_TTL_SECONDS
) -> str:
    _expire_due(ttl)
    token = uuid.uuid4().hex[:12]
    now = time.monotonic()
    _JOBS[token] = RapidPickJob(
        token=token,
        chat_id=int(chat_id),
        user_id=int(user_id),
        url=str(url or ""),
        password=password,
        target_cid_override=target_cid_override,
        created_at=now,
        updated_at=now,
    )
    return token


def get_pick_job(token: str) -> RapidPickJob | None:
    job = _JOBS.get(str(token or ""))
    return job


def delete_pick_job(token: str) -> None:
    _JOBS.pop(str(token or ""), None)


def toggle_selection(token: str, ref: str) -> None:
    job = _require(token)
    ref = str(ref or "")
    if ref in job.selected:
        job.selected.discard(ref)
    else:
        job.selected.add(ref)
    _touch(job)


def clear_selection(token: str) -> None:
    job = _require(token)
    job.selected.clear()
    _touch(job)


def set_page(token: str, page: int) -> None:
    job = _require(token)
    job.page = max(0, int(page))
    _touch(job)


def enter_directory(token: str, ref: str, *, label: str) -> None:
    """钻入子目录：把当前层 (cwd_ref, 当前层标签) 压入面包屑，切到新层，重置分页。

    label 是即将进入的子目录名，供渲染新层标题；面包屑保存的是被离开层的标签。
    """
    job = _require(token)
    job.breadcrumb.append((job.cwd_ref, job.current_label))
    job.cwd_ref = str(ref or "")
    job.current_label = str(label or "")
    job.page = 0
    _touch(job)


def go_up(token: str) -> None:
    job = _require(token)
    if not job.breadcrumb:
        job.cwd_ref = _ROOT_REF
        job.current_label = _ROOT_LABEL
        return
    parent_ref, parent_label = job.breadcrumb.pop()
    job.cwd_ref = parent_ref
    job.current_label = parent_label
    job.page = 0
    _touch(job)


def set_pending_dir(token: str, ref: str, *, label: str) -> None:
    """记录 bridge 整目录「整传」待确认的目录 ref/名称（预览确认前置态）。"""
    job = _require(token)
    job.pending_dir_ref = str(ref or "")
    job.pending_dir_label = str(label or "")
    _touch(job)


def clear_pending_dir(token: str) -> None:
    job = _require(token)
    job.pending_dir_ref = None
    job.pending_dir_label = None
    _touch(job)


def _require(token: str) -> RapidPickJob:
    job = _JOBS.get(str(token or ""))
    if job is None:
        raise KeyError(f"pick job not found: {token}")
    return job


def _touch(job: RapidPickJob) -> None:
    job.updated_at = time.monotonic()


def _expire_due(ttl: float) -> None:
    if ttl <= 0:
        return
    now = time.monotonic()
    stale = [token for token, job in _JOBS.items() if now - job.created_at > ttl]
    for token in stale:
        _JOBS.pop(token, None)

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
    # 正在提交（提交 / 确认整传 / 整传）：这时清单上别的按钮一律不处理，免得重复提交、或把回执改回清单
    claimed: bool = False
    created_at: float = field(default_factory=time.monotonic)
    updated_at: float = field(default_factory=time.monotonic)


_JOBS: dict[str, RapidPickJob] = {}
# 自己结束（已提交 / 已取消）的会话：token → 结束时间。polling 一条一条处理更新，连点两下时第二下
# 要等第一下处理完、会话删掉以后才轮到；靠这里认出「刚结束」，不把回执改成「会话已过期」。
_FINISHED: dict[str, float] = {}


def reset_pick_jobs() -> None:
    _JOBS.clear()
    _FINISHED.clear()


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


def finish_pick_job(token: str) -> None:
    """会话自己结束了（已提交 / 已取消）：删掉，并记下「刚结束」，晚到的点击据此不再改消息。"""
    key = str(token or "")
    _JOBS.pop(key, None)
    _FINISHED[key] = time.monotonic()


def pick_job_finished(token: str) -> bool:
    return str(token or "") in _FINISHED


def claim_pick_job(token: str) -> bool:
    """开始提交前占住选择会话；已经有人在提交（或会话不在了）返回 False。

    检查和置位之间没有 await，同一事件循环里的两次点击不会同时拿到。
    """
    job = _JOBS.get(str(token or ""))
    if job is None or job.claimed:
        return False
    job.claimed = True
    _touch(job)
    return True


def release_pick_job(token: str) -> None:
    """没有真正提交（只出了确认提示，或提交前就出错）时放开选择会话，让用户接着操作。"""
    job = _JOBS.get(str(token or ""))
    if job is not None:
        job.claimed = False
        _touch(job)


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
    for token in [token for token, finished_at in _FINISHED.items() if now - finished_at > ttl]:
        _FINISHED.pop(token, None)

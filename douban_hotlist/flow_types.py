from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .models import HotlistItem, HotlistResult


@dataclass(slots=True)
class HotlistSubscriberConfig:
    chat_id: int
    mode: str
    notify_new: bool
    notify_auto: bool
    auto_on: bool
    top_n: Optional[int]
    page_size: int
    auto_rules: dict[str, Any] = field(default_factory=dict)
    filters: dict[str, Any] = field(default_factory=dict)
    baseline_ready: bool = True
    # 暂停：轮询不为这个订阅自动建订阅，seen 照常推进（rules.read_paused）
    paused: bool = False


@dataclass(slots=True)
class HotlistPollContext:
    list_key: str
    list_url: str
    task_registry: Any = None
    prev_hash: str = ""
    subscribers: list[HotlistSubscriberConfig] = field(default_factory=list)
    wanted_count: int = 20


@dataclass(slots=True)
class HotlistPollState:
    result: Optional[HotlistResult] = None
    items: list[HotlistItem] = field(default_factory=list)
    items_hash: str = ""
    per_chat: dict[int, dict[str, Any]] = field(default_factory=dict)
    seen_map: dict[int, set[str]] = field(default_factory=dict)
    # seen_map 的子集：基线 / 手动补抓 / 暂停期间记下的已见，轮询不为它们「补漏」
    seen_without_catch_up: dict[int, set[str]] = field(default_factory=dict)
    auto_need_keys: set[str] = field(default_factory=set)
    auto_reason: dict[str, str] = field(default_factory=dict)
    subj_hints: dict[str, dict[str, Any]] = field(default_factory=dict)
    meta_cache: dict[str, dict[str, Any]] = field(default_factory=dict)
    auto_results: dict[str, tuple[bool, str]] = field(default_factory=dict)
    auto_total: int = 0
    auto_ok_count: int = 0
    auto_fail_count: int = 0


@dataclass(slots=True)
class HotlistBackfillContext:
    chat_id: int
    list_key: str
    list_url: str
    filters: dict[str, Any] = field(default_factory=dict)
    page_size: int = 20
    start: int = 0
    limit: int = 10
    list_title: str = ""
    resolved_url: str = ""
    items: list[Any] = field(default_factory=list)
    candidates: list[Any] = field(default_factory=list)
    candidate_ids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class HotlistResolveContext:
    subject_id: str
    title_hint: str = ""
    clean_title: str = ""
    season_hint: Optional[int] = None
    prefer_media_type: str = ""
    source_tag: Optional[str] = None
    source_label: Optional[str] = None
    source_value: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)
    imdb_id: str = ""
    tmdb: Optional[dict[str, Any]] = None
    year_hint: Optional[int] = None
    media_type_hint: str = ""

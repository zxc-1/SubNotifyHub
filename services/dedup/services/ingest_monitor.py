"""入库监控服务

与 Emby Webhook 集成，实时检测新入库文件的重复情况。

Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 24.1, 24.2, 24.3, 24.4, 24.5, 24.6
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional, cast

from core.logging import get_biz_logger
from core.suppress import suppress
from core.time_utils import ensure_utc, parse_iso_datetime_utc
from services.dedup.models import (
    DuplicateMatch,
    MediaFile,
    MonitorConfig,
    MonitorLog,
)
from services.dedup.services import ingest_event_retry
from services.dedup.services.errors import ConfigPersistenceError, MonitorLogLoadError, MonitorPersistenceError
from services.dedup.services.ingest_event_completion import (
    RETRY_QUEUE_FULL,
    SIZE,
    TMDB_OR_CODE,
    ItemFetcher,
    complete_event,
    event_item_id,
    is_movie_event,
    missing_event_fields,
    persistable_event,
    warn_incomplete_event,
)
from services.dedup.services.ingest_event_identity import EventIdentity, event_identity
from services.dedup.services.ingest_event_identity import path_key as _path_key
from services.dedup.services.ingest_event_retry import EventRetryQueue, RetryJournal
from services.dedup.services.ingest_library_lookup import NOT_CONFIGURED, fetch_emby_item, lookup_emby_versions

biz = get_biz_logger(__name__)


def _clone_monitor_config(config: MonitorConfig) -> MonitorConfig:
    return MonitorConfig.from_dict(config.to_dict())


def _clone_monitor_log(log: MonitorLog) -> MonitorLog:
    return MonitorLog.from_dict(log.to_dict())


def _coerce_file_size(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def _monitor_log_time_sort_key(log: MonitorLog) -> datetime:
    parsed = parse_iso_datetime_utc(log.timestamp)
    return parsed if parsed is not None else datetime.min


# action_taken 的两套写法：策略自动处理时写结果值（_auto_process → _update_log_result），
# 页面手动处理时写动作名（merge_versions / keep_new / keep_old / ignore_log → _apply_log_action）。
_AUTO_ACTIONS = frozenset({"merged", "kept_new", "kept_existing"})
_MANUAL_ACTIONS = frozenset({"merge_versions", "keep_new", "keep_old", "ignore"})


def monitor_log_decided_by(log: MonitorLog) -> Optional[Literal["auto", "manual"]]:
    """这条记录是谁处理的：策略自动处理为 auto，页面上手动处理为 manual，还没处理（待确认 / 仅通知）为 None。"""
    action = str(log.action_taken or "")
    if action in _AUTO_ACTIONS:
        return "auto"
    if action in _MANUAL_ACTIONS:
        return "manual"
    return None


@dataclass
class LogActionResult:
    """监控记录操作结果"""

    success: bool
    log_id: str
    action: str
    message: str
    old_status: Optional[str] = None
    new_status: Optional[str] = None
    affected_files: Optional[List[str]] = None


@dataclass
class BatchLogActionResult:
    """批量监控记录操作结果"""

    success_count: int
    failed_count: int
    results: List[LogActionResult]


class IngestMonitor:
    """入库监控服务 - 与 Emby Webhook 集成

    功能：
    - 监控新入库文件
    - 检测重复文件
    - 根据策略自动处理或通知
    - 记录监控日志
    """

    def __init__(
        self,
        scorer: Any = None,
        config_store: Any = None,
        notifier: Any = None,
        log_store: Any = None,
        library_lookup: Optional[Callable[[EventIdentity, MediaFile], Awaitable[Optional[List[MediaFile]]]]] = None,
        item_lookup: Optional[ItemFetcher] = None,
    ):
        """初始化入库监控服务

        Args:
            scorer: 质量评分器（可选）
            config_store: 配置存储（可选）
            notifier: 通知服务（可选）
            log_store: 监控日志 SQLite 存储（可选, Batch 5/H1c）。
                注入后, ``_logs`` 与 ``_known_files`` 的所有写入都会同步持久化;
                进程重启后, 首次访问会通过 :meth:`_ensure_loaded` 暖启动内存缓存。
                未注入时退化为纯内存模式, 与历史行为完全一致。
            library_lookup: 媒体库基线查询（可选）。按判重键返回媒体库里这部片子 / 这一集
                现有的全部版本；返回 None 表示查不了，退回 ``_known_files``。未注入时只比对
                进程内记住的已知文件，与历史行为一致。
            item_lookup: 按条目 ID 回查 Emby（可选）。事件缺文件路径 / 大小 / 判重键时回查一次补上；
                Emby 还没刮削完、补完仍没有判重键时按退避重查（见 ingest_event_retry）。
                未注入时缺路径的事件直接跳过、缺大小按 0 记，与历史行为一致。
        """
        self._scorer = scorer
        self._config_store = config_store
        self._notifier = notifier
        self._log_store = log_store
        self._library_lookup = library_lookup
        self._item_lookup = item_lookup
        # 有配置存储时等待中的重查记进磁盘，重启后由 resume_retries 接着查。
        self._journal = RetryJournal(config_store) if config_store is not None else None
        self._retries = EventRetryQueue(self._journal)

        # 内存存储 (热缓存; 持久化由 _log_store 负责)
        self._config = MonitorConfig()
        self._logs: List[MonitorLog] = []
        self._known_files: Dict[str, MediaFile] = {}  # media_id -> file
        # 第一次访问监控日志/已知文件时, 从 log_store 暖启动内存缓存的标志位。
        self._loaded_from_store: bool = False

        # 回调函数
        self._on_duplicate_detected: Optional[Callable[[DuplicateMatch], None]] = None

        # 入库事件串行判重用的锁；单例会跨事件循环复用（测试 / worker 重启），按循环懒建。
        self._event_lock: Optional[asyncio.Lock] = None
        self._event_lock_loop: Optional[asyncio.AbstractEventLoop] = None

    async def get_config(self) -> MonitorConfig:
        """获取监控配置

        Returns:
            当前监控配置
        """
        if self._config_store:
            try:
                data = await self._config_store.get_json("monitor_config")
                if data:
                    self._config = MonitorConfig.from_dict(data)
            except Exception as exc:
                suppress(site="services/dedup/ingest_monitor:get_config", exc=exc, fallback=None)
        return _clone_monitor_config(self._config)

    async def update_config(self, config: MonitorConfig) -> None:
        """更新监控配置

        Args:
            config: 新的监控配置
        """
        if self._config_store:
            try:
                await self._config_store.set_json("monitor_config", config.to_dict())
            except Exception as exc:
                suppress(site="services/dedup/ingest_monitor:update_config", exc=exc, fallback=None)
                raise ConfigPersistenceError("monitor config was not persisted") from exc
        self._config = _clone_monitor_config(config)

    async def _ensure_loaded(self, *, fail_fast: bool = False) -> None:
        """首次访问监控日志 / known_files 时, 从 log_store 暖启动内存缓存。

        仅在 ``self._log_store`` 存在时生效; store 故障会被
        ``suppress`` 记录后保留未加载状态, 让下一次访问有机会重试。
        重复调用 idempotent。
        """
        if self._log_store is None or self._loaded_from_store:
            return
        try:
            logs = await self._log_store.list_logs(limit=1000)
        except Exception as exc:
            suppress(site="services/dedup/ingest_monitor:load_logs", exc=exc, fallback=None)
            if fail_fast:
                raise MonitorLogLoadError("monitor logs were not loaded") from exc
            return

        try:
            files = await self._log_store.list_known_files()
        except Exception as exc:
            suppress(site="services/dedup/ingest_monitor:load_known_files", exc=exc, fallback=None)
            if fail_fast:
                raise MonitorLogLoadError("monitor known files were not loaded") from exc
            return

        # 两段都成功后再一次性替换热缓存，避免部分加载失败时污染内存态。
        # list_logs 返回 timestamp DESC；内存区原本是追加顺序 (oldest first)。
        hydrated_logs = list(reversed(logs))
        seen_log_ids = {log.log_id for log in hydrated_logs if log.log_id}
        self._logs = [
            *hydrated_logs,
            *(log for log in self._logs if not log.log_id or log.log_id not in seen_log_ids),
        ]
        hydrated_files = {f.media_id: f for f in files if f.media_id}
        hydrated_files.update(self._known_files)
        self._known_files = hydrated_files
        self._loaded_from_store = True

    async def _persist_known_file(self, file: MediaFile, *, fail_fast: bool = False) -> None:
        """在 ``_known_files`` 有变动时同步落库。store 为 None 时是 no-op。"""
        if self._log_store is None or not file.media_id:
            return
        try:
            await self._log_store.set_known_file(file)
        except Exception as exc:
            suppress(site="services/dedup/ingest_monitor:persist_known_file", exc=exc, fallback=None)
            if fail_fast:
                raise MonitorPersistenceError("monitor known file was not persisted") from exc

    async def _persist_log(self, log: MonitorLog, *, fail_fast: bool = False) -> None:
        """将 :class:`MonitorLog` 写入 / 更新到 ``log_store`` (UPSERT)。

        作为补充路径, 本函数不会修改内存状态 —— 由调用方负责先更新
        ``self._logs``, 再调用本方法同步落库。
        """
        if self._log_store is None:
            return
        try:
            await self._log_store.add_log(log)
        except Exception as exc:
            suppress(site="services/dedup/ingest_monitor:persist_log", exc=exc, fallback=None)
            if fail_fast:
                raise MonitorPersistenceError("monitor log was not persisted") from exc

    async def on_media_added(self, event: Dict[str, Any], *, attempt: int = 0) -> Optional[DuplicateMatch]:
        """处理 Emby 新入库事件，检测新入库文件是否重复。

        由 :mod:`services.dedup.services.ingest_monitor_hook` 在 webhook 入队成功后放到后台调用。
        幂等：同一路径重复推送不会被判成自己的重复；同一对文件已经记过日志就不再记、不再通知。
        事件缺文件路径 / 大小 / 判重键时先按条目 ID 回查 Emby 补全（每次最多一次请求）；Emby 还没刮削完、
        补完仍没有判重键时按退避重查，次数用完才跳过并说明原因。

        Args:
            event: Emby webhook 事件数据
            attempt: 第几次重查；0 是 webhook 推来的新事件（会顶替这个条目还在等待的重查）

        Returns:
            新检测到的重复匹配结果；没有重复、已经处理过、或在等待重查则返回 None
        """
        config = await self.get_config()
        if not config.enabled:
            return None
        if attempt == 0 and self._item_lookup is not None:
            self._retries.cancel(event_item_id(event))

        missing = missing_event_fields(event) if self._item_lookup is not None else ()
        file = None if missing else self._extract_file_from_event(event)
        needs_lookup = self._item_lookup is not None and (attempt > 0 or bool(missing) or bool(file is not None and self._blocking_fields(event, file)))
        if file is None and not needs_lookup:
            return None

        # 回查补全 + 查媒体库基线 + 判重 + 记日志串行执行：Emby 同一时刻最多一个查询；
        # 同一事件并发重推时也不会两边都以为"还没记过"。
        async with self._event_lock_for_current_loop():
            match = await self._match_event(event, file, needs_lookup=needs_lookup, attempt=attempt)
        if match is not None:
            await self._announce(match)
        return match

    async def _match_event(self, event: Dict[str, Any], file: Optional[MediaFile], *, needs_lookup: bool, attempt: int) -> Optional[DuplicateMatch]:
        """补全（需要时）后判重。调用方需持有 ``_event_lock``。"""
        completed, cause = event, None
        if needs_lookup and self._item_lookup is not None:
            completion = await complete_event(event, self._item_lookup)
            completed, cause = completion.event, completion.cause
            file = self._extract_file_from_event(completed)
        if not self._ready_for_matching(event, completed, file, cause, attempt):
            return None
        assert file is not None
        await self._ensure_loaded(fail_fast=True)
        library = await self._library_versions(completed, file)
        return await self._detect_duplicate(file, library)

    def _ready_for_matching(self, event: Dict[str, Any], completed: Dict[str, Any], file: Optional[MediaFile], cause: Optional[str], attempt: int) -> bool:
        """有判重键就能判重（缺的大小等写一条说明）；没有就安排重查，或者在次数用完时说明为什么跳过。"""
        if self._item_lookup is None:
            return file is not None
        blocking = self._blocking_fields(completed, file)
        if not blocking:
            if file is not None:
                warn_incomplete_event(completed, cause, skipped=False)
            return file is not None
        self._retry_or_explain(event, completed, cause, attempt, blocking)
        return False

    def _retry_or_explain(self, event: Dict[str, Any], completed: Dict[str, Any], cause: Optional[str], attempt: int, blocking: tuple[str, ...]) -> None:
        """Emby 多半还没刮削完：按条目 ID 隔一段时间再查；查不了（没配置 Emby、没有条目 ID）、次数用完或排满时说明原因。"""
        item_id = event_item_id(event)
        if item_id and cause != NOT_CONFIGURED:
            status = self._retries.schedule(
                item_id, attempt + 1, lambda next_attempt: self.on_media_added(event, attempt=next_attempt), event=persistable_event(event)
            )
            if status == "scheduled":
                return
            if status == "queue_full":
                cause = RETRY_QUEUE_FULL
        warn_incomplete_event(completed, cause, skipped=True, missing=blocking, attempts=attempt)

    def _blocking_fields(self, event: Dict[str, Any], file: Optional[MediaFile]) -> tuple[str, ...]:
        """拿不到判重键的原因；空表示可以判重。只缺文件大小不算（按 0 记照常判重）。"""
        if file is None:
            # 剧 / 季 / 合集这类文件夹条目没有缺失项：不判重，也不重查。
            return tuple(field for field in missing_event_fields(event) if field != SIZE)
        if file.media_id or not is_movie_event(event) or self._extract_media_id(file.name):
            return ()
        return (TMDB_OR_CODE,)

    async def _announce(self, match: DuplicateMatch) -> None:
        # 通知放在锁外：Telegram 慢不会拖住后面的入库事件。
        if self._notifier and self._config.strategy == "notify":
            await self._notify_duplicate(match)
        if self._on_duplicate_detected:
            self._on_duplicate_detected(match)

    def pending_retry_count(self) -> int:
        """还在等待重查的入库事件数。"""
        return self._retries.pending_count()

    async def wait_for_retries(self) -> None:
        """等所有重查跑完（含重查里再安排的下一次）。"""
        await self._retries.drain()

    async def shutdown_retries(self) -> None:
        """停服时取消所有等待中的重查（记录留着，重启后接着查）。"""
        await self._retries.shutdown()

    async def flush_retry_journal(self) -> None:
        """等重查记录写进磁盘。"""
        if self._journal is not None:
            await self._journal.flush()

    async def resume_retries(self) -> int:
        """接着跑上次停服前还在等待的重查（第几次照旧，等待时间按剩下的算）；入库监控已关闭时丢掉这些记录。

        Returns:
            重新安排上的重查数
        """
        if self._journal is None or self._item_lookup is None:
            return 0
        entries = await self._journal.load()
        if not entries:
            return 0
        if not (await self.get_config()).enabled:
            self._journal.clear()
            await self._journal.flush()
            return 0
        now = ingest_event_retry._now()
        resumed = 0
        for item_id, entry in sorted(entries.items(), key=lambda pair: pair[1]["due_at"]):
            event = entry["event"]
            status = self._retries.schedule(
                item_id,
                entry["attempt"],
                lambda next_attempt, event=event: self.on_media_added(event, attempt=next_attempt),
                event=event,
                delay=entry["due_at"] - now,
            )
            resumed += status == "scheduled"
        return resumed

    async def _library_versions(self, event: Dict[str, Any], file: MediaFile) -> Optional[List[MediaFile]]:
        if self._library_lookup is None:
            return None
        identity = event_identity(event)
        if identity is None:
            return None
        return await self._library_lookup(identity, file)

    async def _detect_duplicate(self, file: MediaFile, library: Optional[List[MediaFile]] = None) -> Optional[DuplicateMatch]:
        """判重并按策略落日志。调用方需持有 ``_event_lock``。

        ``library`` 是媒体库里这部片子 / 这一集现有的全部版本（含新文件自己），有就以它为准；
        为 None（查不了）时退回进程内记住的已知文件，首次见到的媒体记为已知文件。
        """
        media_id = file.media_id or self._extract_media_id(file.name)
        if not media_id:
            return None
        file.media_id = media_id

        existing = await self._baseline_for(file, media_id, library)
        if existing is None:
            return None
        if _path_key(existing.path) == _path_key(file.path) or self._pair_already_logged(file.path, existing.path):
            return None

        match = self._build_match(file, existing)
        await self._log_detection(match)
        await self._auto_process(match)
        return match

    async def _baseline_for(self, file: MediaFile, media_id: str, library: Optional[List[MediaFile]]) -> Optional[MediaFile]:
        """新文件要和谁比；没有可比的版本时把新文件记为已知文件并返回 None。"""
        if library is None:
            existing = self._known_files.get(media_id)
            if existing is None:
                await self._remember_known(media_id, file)
            return existing

        others = [version for version in library if _path_key(version.path) != _path_key(file.path)]
        known = self._known_files.get(media_id)
        if not others:
            # 媒体库里只有新文件自己：记住的旧文件已经不在库里（被删 / 被升级替换），不能拿它报重复。
            if known is None or _path_key(known.path) != _path_key(file.path):
                await self._remember_known(media_id, file)
            return None

        best = max(others, key=self._version_rank)
        best.media_id = media_id
        library_paths = {_path_key(version.path) for version in library}
        if known is None or _path_key(known.path) not in library_paths:
            await self._remember_known(media_id, best)
        return best

    def _version_rank(self, file: MediaFile) -> tuple[float, int]:
        score = self._scorer.score(file)[0] if self._scorer else 0.0
        return score, file.size

    async def _remember_known(self, media_id: str, file: MediaFile) -> None:
        self._known_files[media_id] = file
        await self._persist_known_file(file)

    def _event_lock_for_current_loop(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._event_lock is None or self._event_lock_loop is not loop:
            self._event_lock = asyncio.Lock()
            self._event_lock_loop = loop
        return self._event_lock

    def _pair_already_logged(self, path_a: str, path_b: str) -> bool:
        """这一对文件（不分新旧方向）是否已有检测日志。

        Emby 会重推同一事件；merge / keep_best 换了基准后旧文件的事件再来，也还是同一对。
        """
        pair = {_path_key(path_a), _path_key(path_b)}
        return any({_path_key(log.file_path), _path_key(log.duplicate_of)} == pair for log in self._logs if log.duplicate_of)

    def _extract_file_from_event(self, event: Dict[str, Any]) -> Optional[MediaFile]:
        """从 Emby webhook 事件中提取文件信息。

        判重键见 :func:`event_identity`：剧集按剧集 Id + 季集号；拿不到可靠季集号的剧集、
        以及剧 / 季 / 合集这类文件夹条目返回 None，不进判重。
        """
        try:
            item_payload = event.get("Item")
            item = item_payload if isinstance(item_payload, dict) else {}
            path = str(item.get("Path") or event.get("ItemPath") or "")
            name = str(item.get("Name") or event.get("ItemName") or (path.split("/")[-1] if path else ""))

            if not path:
                return None
            identity = event_identity(event)
            if identity is None:
                return None

            return MediaFile(
                file_id=str(item.get("Id") or event.get("ItemId") or uuid.uuid4()),
                path=path,
                name=name,
                size=_coerce_file_size(item.get("Size") if "Size" in item else event.get("ItemSize")),
                media_id=identity.media_key,
            )
        except Exception:
            return None

    async def check_duplicate(
        self,
        path: str,
        name: str,
        file: Optional[MediaFile] = None,
    ) -> Optional[DuplicateMatch]:
        """检查文件是否重复

        Args:
            path: 文件路径
            name: 文件名
            file: 媒体文件对象（可选）

        Returns:
            重复匹配结果，如果没有重复则返回 None
        """
        if file is None:
            file = MediaFile(
                file_id=str(uuid.uuid4()),
                path=path,
                name=name,
                size=0,
            )

        # 提取媒体标识
        media_id = file.media_id
        if not media_id:
            # 尝试从文件名提取
            media_id = self._extract_media_id(name)
            file.media_id = media_id

        if not media_id:
            return None

        # 查找已存在的文件
        existing = self._known_files.get(media_id)
        if not existing:
            # 记录新文件
            self._known_files[media_id] = file
            await self._persist_known_file(file)
            return None

        return self._build_match(file, existing)

    def _build_match(self, file: MediaFile, existing: MediaFile) -> DuplicateMatch:
        """给新旧两个版本评分并给出推荐操作；未注入评分器时两边都是 0 分、推荐待确认。"""
        new_score = 0.0
        existing_score = 0.0

        if self._scorer:
            new_score, _ = self._scorer.score(file)
            existing_score, _ = self._scorer.score(existing)

        # 确定推荐操作
        score_diff = new_score - existing_score
        if score_diff > self._config.score_threshold * 10:
            recommended = "keep_new"
        elif score_diff < -self._config.score_threshold * 10:
            recommended = "keep_existing"
        else:
            recommended = "pending"

        return DuplicateMatch(
            new_file=file,
            existing_file=existing,
            new_score=new_score,
            existing_score=existing_score,
            score_diff=score_diff,
            match_type="exact",
            similarity=1.0,
            recommended_action=recommended,
        )

    def _extract_media_id(self, name: str) -> Optional[str]:
        """从文件名提取媒体标识"""
        import re

        # 尝试提取番号（成人内容）
        # 注意：FC2-PPV 必须在通用模式之前，否则会被错误匹配
        adult_patterns = [
            r"(FC2-PPV-\d+)",  # FC2-PPV-1234567（优先匹配）
            r"(\d{6}[-_]\d{3})",  # 123456-123
            r"([A-Z]{2,6}-?\d{3,5})",  # ABC-123, SSIS-123
        ]

        for pattern in adult_patterns:
            match = re.search(pattern, name, re.IGNORECASE)
            if match:
                return match.group(1).upper()

        return None

    async def get_logs(self, limit: int = 50, *, fail_fast: bool = False) -> List[MonitorLog]:
        """获取监控日志

        Args:
            limit: 返回的最大日志数量

        Returns:
            监控日志列表（按时间倒序）
        """
        logs, _total = await self.get_log_page(limit=limit, fail_fast=fail_fast)
        return logs

    async def get_log_page(
        self,
        limit: int = 50,
        *,
        since: Optional[datetime] = None,
        results: Optional[frozenset[str]] = None,
        fail_fast: bool = False,
    ) -> tuple[List[MonitorLog], int]:
        """按时间倒序获取监控日志，可选只取 ``since`` 之后（含）、结果在 ``results`` 里的日志。

        先过滤再截断；返回 ``(logs, total)``，``total`` 是过滤后、截断前的数量。
        时间解析与排序共用 ``_monitor_log_time_sort_key``；无法解析时间的日志不落入任何时间窗。
        """
        await self._ensure_loaded(fail_fast=fail_fast)
        sorted_logs = sorted(
            self._logs,
            key=_monitor_log_time_sort_key,
            reverse=True,
        )
        if since is not None:
            # 排序键是 naive UTC，下界统一换算成同一口径再比较。
            cutoff = ensure_utc(since).replace(tzinfo=None)
            sorted_logs = [log for log in sorted_logs if _monitor_log_time_sort_key(log) >= cutoff]
        if results is not None:
            sorted_logs = [log for log in sorted_logs if log.result in results]
        return [_clone_monitor_log(log) for log in sorted_logs[:limit]], len(sorted_logs)

    async def _log_detection(self, match: DuplicateMatch) -> None:
        """记录检测日志"""
        log = MonitorLog(
            log_id=str(uuid.uuid4()),
            timestamp=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            file_path=match.new_file.path,
            file_name=match.new_file.name,
            media_id=match.new_file.media_id,
            duplicate_of=match.existing_file.path,
            new_score=match.new_score,
            existing_score=match.existing_score,
            result="detected",
        )
        self._logs.append(log)
        await self._persist_log(log)

        # 限制日志数量。注意: 持久化依然由 ``log_store.prune_old`` 负责保留 30 天,
        # 这里仅调整内存热缓存以控制进程内存。
        if len(self._logs) > 1000:
            self._logs = self._logs[-500:]

    async def _auto_process(self, match: DuplicateMatch) -> None:
        """根据策略自动处理"""
        strategy = self._config.strategy

        if strategy == "notify":
            # 仅通知，不自动处理
            pass
        elif strategy == "merge":
            # 自动合并（保留最佳版本）
            if match.new_score > match.existing_score:
                # 新版本更好，替换旧版本
                self._known_files[match.new_file.media_id] = match.new_file
                await self._persist_known_file(match.new_file)
                await self._update_log_result(match, "merged")
            else:
                # 旧版本更好，忽略新版本
                await self._update_log_result(match, "kept_existing")
        elif strategy == "keep_best":
            # 保留最佳版本
            if match.new_score > match.existing_score:
                self._known_files[match.new_file.media_id] = match.new_file
                await self._persist_known_file(match.new_file)
                await self._update_log_result(match, "kept_new")
            else:
                await self._update_log_result(match, "kept_existing")
        elif strategy == "pending":
            # 加入待确认队列
            await self._update_log_result(match, "pending")

    async def _update_log_result(
        self,
        match: DuplicateMatch,
        result: Literal["merged", "kept_new", "kept_existing", "pending"],
    ) -> None:
        """更新日志结果 (内存 + log_store 同步)"""
        for log in reversed(self._logs):
            if log.file_path == match.new_file.path:
                log.result = result
                log.action_taken = result
                await self._persist_log(log)
                break

    async def _notify_duplicate(self, match: DuplicateMatch) -> bool:
        """通过 Telegram 通知重复检测结果"""
        if not self._notifier:
            return False

        try:
            return bool(await self._notifier.notify_duplicate_detected(match))
        except Exception as exc:
            suppress(site="services/dedup/ingest_monitor:notify_duplicate", exc=exc, fallback=None)
            return False

    def set_on_duplicate_detected(
        self,
        callback: Callable[[DuplicateMatch], None],
    ) -> None:
        """设置重复检测回调"""
        self._on_duplicate_detected = callback

    def add_known_file(self, file: MediaFile) -> None:
        """添加已知文件（用于初始化）

        同步 API: 为保持向后兼容, 不发起 await。如需持久化,
        请使用 :meth:`add_known_file_async`。
        """
        if file.media_id:
            self._known_files[file.media_id] = file

    async def add_known_file_async(self, file: MediaFile) -> None:
        """同 add_known_file, 但允许 store 同步。在需要持久化的路径中使用。"""
        if file.media_id:
            self._known_files[file.media_id] = file
            await self._persist_known_file(file)

    def clear_known_files(self) -> None:
        """清除已知文件缓存 (内存级)。如需清库调用 :meth:`clear_known_files_async`。"""
        self._known_files.clear()

    async def clear_known_files_async(self) -> None:
        """清除已知文件 (内存 + log_store 同步)。"""
        self._known_files.clear()
        if self._log_store is not None:
            try:
                await self._log_store.clear_known_files()
            except Exception as exc:
                suppress(site="services/dedup/ingest_monitor:clear_known_files", exc=exc, fallback=None)

    def clear_logs(self) -> None:
        """清除日志 (内存级)。如需清库调用 :meth:`clear_logs_async`。"""
        self._logs.clear()

    async def clear_logs_async(self) -> None:
        """清除日志 (内存 + log_store 同步)。"""
        self._logs.clear()
        if self._log_store is not None:
            try:
                await self._log_store.clear_logs()
            except Exception as exc:
                suppress(site="services/dedup/ingest_monitor:clear_logs", exc=exc, fallback=None)

    # =========================================================================
    # 单条记录处理方法 (Requirement 24)
    # =========================================================================

    def _find_log_by_id(self, log_id: str) -> Optional[MonitorLog]:
        """根据 ID 查找日志记录"""
        for log in self._logs:
            if log.log_id == log_id:
                return log
        return None

    async def _apply_log_action(
        self,
        log: MonitorLog,
        *,
        result: Literal["merged", "kept_new", "kept_existing", "ignored", "pending"],
        action_taken: str,
    ) -> None:
        """更新日志状态；若落库失败则回滚本次内存变更。"""
        old_status = log.result
        old_action_taken = log.action_taken
        try:
            log.result = result
            log.action_taken = action_taken
            await self._persist_log(log, fail_fast=True)
        except MonitorPersistenceError:
            log.result = old_status
            log.action_taken = old_action_taken
            raise

    async def get_log_by_id(self, log_id: str, *, fail_fast: bool = False) -> Optional[MonitorLog]:
        """获取单条监控日志

        Args:
            log_id: 日志 ID

        Returns:
            监控日志，如果不存在则返回 None
        """
        await self._ensure_loaded(fail_fast=fail_fast)
        return self._find_log_by_id(log_id)

    async def merge_versions(self, log_id: str) -> LogActionResult:
        """合并版本 - 保留两个版本

        Requirements: 24.1

        Args:
            log_id: 日志 ID

        Returns:
            操作结果
        """
        await self._ensure_loaded(fail_fast=True)
        log = self._find_log_by_id(log_id)
        if not log:
            return LogActionResult(
                success=False,
                log_id=log_id,
                action="merge",
                message=f"日志记录 {log_id} 不存在",
            )

        old_status = log.result

        # 合并版本：两个文件都保留
        await self._apply_log_action(log, result="merged", action_taken="merge_versions")

        return LogActionResult(
            success=True,
            log_id=log_id,
            action="merge",
            message="已合并版本，两个文件都保留",
            old_status=old_status,
            new_status="merged",
            affected_files=[log.file_path, log.duplicate_of] if log.duplicate_of else [log.file_path],
        )

    async def keep_new(self, log_id: str) -> LogActionResult:
        """保留新版 - 标记保留新入库的文件

        Requirements: 24.2

        Args:
            log_id: 日志 ID

        Returns:
            操作结果
        """
        await self._ensure_loaded(fail_fast=True)
        log = self._find_log_by_id(log_id)
        if not log:
            return LogActionResult(
                success=False,
                log_id=log_id,
                action="keep_new",
                message=f"日志记录 {log_id} 不存在",
            )

        old_status = log.result
        old_action_taken = log.action_taken
        old_known_file = self._known_files.get(log.media_id) if log.media_id else None
        had_known_file = bool(log.media_id and log.media_id in self._known_files)

        try:
            # 保留新版：更新已知文件为新文件
            if log.media_id and log.file_path:
                # 创建新文件对象
                new_file = MediaFile(
                    file_id=str(uuid.uuid4()),
                    path=log.file_path,
                    name=log.file_name,
                    size=0,
                    media_id=log.media_id,
                )
                self._known_files[log.media_id] = new_file
                await self._persist_known_file(new_file, fail_fast=True)

            await self._apply_log_action(log, result="kept_new", action_taken="keep_new")
        except MonitorPersistenceError:
            if log.media_id:
                if had_known_file and old_known_file is not None:
                    self._known_files[log.media_id] = old_known_file
                else:
                    self._known_files.pop(log.media_id, None)
            log.result = old_status
            log.action_taken = old_action_taken
            raise

        return LogActionResult(
            success=True,
            log_id=log_id,
            action="keep_new",
            message="已保留新版本",
            old_status=old_status,
            new_status="kept_new",
            affected_files=[log.file_path],
        )

    async def keep_old(self, log_id: str) -> LogActionResult:
        """保留旧版 - 标记保留原有的文件

        Requirements: 24.3

        Args:
            log_id: 日志 ID

        Returns:
            操作结果
        """
        await self._ensure_loaded(fail_fast=True)
        log = self._find_log_by_id(log_id)
        if not log:
            return LogActionResult(
                success=False,
                log_id=log_id,
                action="keep_old",
                message=f"日志记录 {log_id} 不存在",
            )

        old_status = log.result

        # 保留旧版：不需要更新已知文件（已经是旧文件）
        await self._apply_log_action(log, result="kept_existing", action_taken="keep_old")

        return LogActionResult(
            success=True,
            log_id=log_id,
            action="keep_old",
            message="已保留旧版本",
            old_status=old_status,
            new_status="kept_existing",
            affected_files=[log.duplicate_of] if log.duplicate_of else [],
        )

    async def ignore_log(self, log_id: str) -> LogActionResult:
        """忽略 - 不做任何处理

        Requirements: 24.4

        Args:
            log_id: 日志 ID

        Returns:
            操作结果
        """
        await self._ensure_loaded(fail_fast=True)
        log = self._find_log_by_id(log_id)
        if not log:
            return LogActionResult(
                success=False,
                log_id=log_id,
                action="ignore",
                message=f"日志记录 {log_id} 不存在",
            )

        old_status = log.result

        # 忽略：只更新状态
        await self._apply_log_action(log, result="ignored", action_taken="ignore")

        return LogActionResult(
            success=True,
            log_id=log_id,
            action="ignore",
            message="已忽略该记录",
            old_status=old_status,
            new_status="ignored",
        )

    async def batch_process_logs(
        self,
        log_ids: List[str],
        action: Literal["merge", "keep_new", "keep_old", "ignore"],
    ) -> BatchLogActionResult:
        """批量处理监控记录

        Requirements: 24.6

        Args:
            log_ids: 日志 ID 列表
            action: 操作类型

        Returns:
            批量操作结果
        """
        results: List[LogActionResult] = []
        success_count = 0
        failed_count = 0

        # 根据操作类型选择处理方法
        action_methods = {
            "merge": self.merge_versions,
            "keep_new": self.keep_new,
            "keep_old": self.keep_old,
            "ignore": self.ignore_log,
        }

        method = action_methods.get(action)
        if not method:
            return BatchLogActionResult(
                success_count=0,
                failed_count=len(log_ids),
                results=[
                    LogActionResult(
                        success=False,
                        log_id=log_id,
                        action=action,
                        message=f"不支持的操作类型: {action}",
                    )
                    for log_id in log_ids
                ],
            )

        # 逐个处理
        for log_id in log_ids:
            result = await method(log_id)
            results.append(result)
            if result.success:
                success_count += 1
            else:
                failed_count += 1

        return BatchLogActionResult(
            success_count=success_count,
            failed_count=failed_count,
            results=results,
        )

    async def get_pending_logs(self, limit: int = 50, *, fail_fast: bool = False) -> List[MonitorLog]:
        """获取待处理的监控日志

        Args:
            limit: 返回的最大日志数量

        Returns:
            待处理的监控日志列表（按时间倒序）
        """
        await self._ensure_loaded(fail_fast=fail_fast)
        pending_logs = [log for log in self._logs if log.result in ("detected", "pending")]
        # 按时间倒序排序
        sorted_logs = sorted(
            pending_logs,
            key=_monitor_log_time_sort_key,
            reverse=True,
        )
        return [_clone_monitor_log(log) for log in sorted_logs[:limit]]


# 全局单例
_ingest_monitor: Optional[IngestMonitor] = None


def _build_default_scorer() -> Any:
    try:
        from ..core.quality_scorer import get_scorer

        return get_scorer()
    except Exception as exc:
        biz.warn(
            "⚠️ 入库监控评分器初始化失败：本进程内新旧版本评分都记为 0，推荐操作统一为待确认，重复检测与通知照常。建议：检查评分配置后重启服务。",
            错误=type(exc).__name__,
            exc_info=True,
        )
        return None


def _build_default_notifier() -> Any:
    try:
        from .notifier import get_dedup_notifier

        return get_dedup_notifier()
    except Exception as exc:
        biz.warn(
            "⚠️ 入库监控通知服务初始化失败：本进程内检测到重复只写监控日志，不发 Telegram。建议：检查媒体管理通知配置文件后重启服务。",
            错误=type(exc).__name__,
            exc_info=True,
        )
        return None


def get_ingest_monitor() -> IngestMonitor:
    """获取入库监控服务单例

    自动注入:
    - :class:`ConfigStore`: 让 :class:`MonitorConfig` 跨重启可恢复 (Batch 9 / H1b);
    - :class:`MonitorLogStore` (Batch 5 / H1c): 让 ``_logs`` 与 ``_known_files``
      跨重启不丢失, 修复进程崩溃后重复告警 / 同一文件被误认为“新”的 bug;
    - 质量评分器与媒体管理通知服务: 新旧版本有真实分数, 策略为“通知”时发 Telegram;
    - Emby 媒体库基线查询: 新入库的版本和库里已有的同一部片子 / 同一集比, 不只认部署后入库的文件;
    - Emby 条目回查: 入库事件缺文件路径 / 大小 / 判重键时按条目 ID 补全, 不再直接跳过。

    任何一个依赖初始化失败都会被吃掉, 让 IngestMonitor 降级运行 (纯内存 / 不评分 / 不通知),
    保证测试环境 / aiosqlite 缺失场景不会阻断服务启动。
    """
    global _ingest_monitor
    if _ingest_monitor is None:
        try:
            from ..stores.config_store import get_config_store

            config_store = get_config_store()
        except Exception:
            # 回退到无持久化模式 (典型场景: 测试环境或 ConfigStore 初始化失败)
            config_store = None
        try:
            from ..stores.monitor_log_store import get_monitor_log_store

            log_store = get_monitor_log_store()
        except Exception:
            # 回退到纯内存 (典型场景: aiosqlite 未安装 / DB 目录不可写)
            log_store = None
        _ingest_monitor = IngestMonitor(
            scorer=_build_default_scorer(),
            config_store=config_store,
            notifier=_build_default_notifier(),
            log_store=log_store,
            library_lookup=lookup_emby_versions,
            item_lookup=fetch_emby_item,
        )
    return cast(IngestMonitor, _ingest_monitor)


def reset_ingest_monitor() -> None:
    """重置单例 (仅用于测试)"""
    global _ingest_monitor
    _ingest_monitor = None


async def resume_ingest_retries() -> int:
    """启动时接着跑上次停服前还在等待的重查。没有记录时什么都不做，也不为此构造入库监控和它的依赖。

    配置存储起不来时直接抛出：启动 hook 不是关键项，失败会记进启动报告，不影响服务启动。
    """
    from ..stores.config_store import get_config_store

    if not await RetryJournal(get_config_store()).load():
        return 0
    return await get_ingest_monitor().resume_retries()


async def shutdown_ingest_monitor() -> None:
    """停服：取消单例里所有等待中的重查；单例从没建过时什么都不做（不为停服去构造依赖）。"""
    if _ingest_monitor is not None:
        await _ingest_monitor.shutdown_retries()

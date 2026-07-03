"""增量扫描状态存储

记录扫描时间戳和文件状态，支持增量扫描功能。

Validates: Requirements 16.1, 16.2, 16.3, 16.4, 16.5, 16.6
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Set

from core.data_paths import resolve_file_with_data_fallback
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

DEFAULT_INCREMENTAL_PATH = "/data/dedup/incremental.json"


def get_default_incremental_path() -> Path:
    configured_dir = str(os.getenv("DEDUP_DATA_DIR", "") or "").strip()
    raw_path = Path(configured_dir) / "incremental.json" if configured_dir else Path(DEFAULT_INCREMENTAL_PATH)
    resolved, _used_fallback = resolve_file_with_data_fallback(raw_path, fallback_name="dedup/incremental.json")
    return resolved


@dataclass
class FileState:
    """文件状态记录"""

    file_id: str
    path: str
    size: int
    sha1: Optional[str] = None
    mtime: Optional[str] = None  # 文件修改时间 ISO 8601
    scan_time: Optional[str] = None  # 扫描时间 ISO 8601
    status: Literal["new", "modified", "existing", "deleted"] = "new"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FileState":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ScanState:
    """扫描状态记录"""

    target: str  # "115", "emby", "all"
    last_scan_time: Optional[str] = None  # 上次扫描时间 ISO 8601
    last_scan_task_id: Optional[str] = None  # 上次扫描任务 ID
    total_files: int = 0  # 上次扫描的文件总数
    file_states: Dict[str, FileState] = field(default_factory=dict)  # file_id -> FileState

    def to_dict(self) -> Dict[str, Any]:
        result = {
            "target": self.target,
            "last_scan_time": self.last_scan_time,
            "last_scan_task_id": self.last_scan_task_id,
            "total_files": self.total_files,
            "file_states": {k: v.to_dict() for k, v in self.file_states.items()},
        }
        return result

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScanState":
        data = data.copy()
        file_states_data = data.pop("file_states", {})
        result = cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        result.file_states = {k: FileState.from_dict(v) for k, v in file_states_data.items()}
        return result

    @classmethod
    def from_json(cls, json_str: str) -> "ScanState":
        return cls.from_dict(json.loads(json_str))


def _clone_scan_state(state: ScanState) -> ScanState:
    return ScanState.from_dict(state.to_dict())


@dataclass
class IncrementalScanResult:
    """增量扫描结果"""

    new_files: List[str] = field(default_factory=list)  # 新增文件 ID 列表
    modified_files: List[str] = field(default_factory=list)  # 修改文件 ID 列表
    existing_files: List[str] = field(default_factory=list)  # 已存在文件 ID 列表
    deleted_files: List[str] = field(default_factory=list)  # 已删除文件 ID 列表

    @property
    def total_new(self) -> int:
        return len(self.new_files)

    @property
    def total_modified(self) -> int:
        return len(self.modified_files)

    @property
    def total_existing(self) -> int:
        return len(self.existing_files)

    @property
    def total_deleted(self) -> int:
        return len(self.deleted_files)

    @property
    def total_changed(self) -> int:
        """需要重新处理的文件数（新增 + 修改）"""
        return self.total_new + self.total_modified

    def to_dict(self) -> Dict[str, Any]:
        return {
            "new_files": self.new_files,
            "modified_files": self.modified_files,
            "existing_files": self.existing_files,
            "deleted_files": self.deleted_files,
            "total_new": self.total_new,
            "total_modified": self.total_modified,
            "total_existing": self.total_existing,
            "total_deleted": self.total_deleted,
            "total_changed": self.total_changed,
        }


class IncrementalStore:
    """增量扫描状态存储

    功能：
    - 记录每次扫描的时间戳
    - 存储文件状态（路径、大小、修改时间、SHA1）
    - 比较文件变化，标记为新增/修改/已存在/已删除
    - 持久化存储到文件
    """

    def __init__(self, storage_path: Optional[str] = None):
        """初始化增量扫描存储

        Args:
            storage_path: 存储文件路径（可选）
        """
        self._storage_path = Path(storage_path) if storage_path else None
        self._states: Dict[str, ScanState] = {}  # target -> ScanState
        self._loaded = False

    async def get_last_scan_time(self, target: str) -> Optional[str]:
        """获取上次扫描时间

        Args:
            target: 扫描目标 ("115", "emby", "all")

        Returns:
            上次扫描时间（ISO 8601 格式），无记录返回 None
        """
        await self._ensure_loaded()
        state = self._states.get(target)
        return state.last_scan_time if state else None

    async def get_scan_state(self, target: str) -> Optional[ScanState]:
        """获取扫描状态

        Args:
            target: 扫描目标

        Returns:
            扫描状态，无记录返回 None
        """
        await self._ensure_loaded()
        state = self._states.get(target)
        return _clone_scan_state(state) if state is not None else None

    async def compare_files(
        self,
        target: str,
        current_files: List[Dict[str, Any]],
    ) -> IncrementalScanResult:
        """比较文件变化

        Args:
            target: 扫描目标
            current_files: 当前文件列表，每个文件需包含：
                - file_id: 文件 ID
                - path: 文件路径
                - size: 文件大小
                - sha1: SHA1 哈希（可选）
                - mtime: 修改时间（可选）

        Returns:
            增量扫描结果
        """
        await self._ensure_loaded()

        result = IncrementalScanResult()
        state = self._states.get(target)

        if state is None:
            # 首次扫描，所有文件都是新增
            result.new_files = [f["file_id"] for f in current_files]
            return result

        # 构建当前文件 ID 集合
        current_ids: Set[str] = set()

        for f in current_files:
            file_id = f["file_id"]
            current_ids.add(file_id)

            old_state = state.file_states.get(file_id)

            if old_state is None:
                # 新文件
                result.new_files.append(file_id)
            else:
                # 检查是否修改
                is_modified = self._is_file_modified(old_state, f)
                if is_modified:
                    result.modified_files.append(file_id)
                else:
                    result.existing_files.append(file_id)

        # 检查已删除的文件
        for file_id in state.file_states:
            if file_id not in current_ids:
                result.deleted_files.append(file_id)

        return result

    def _is_file_modified(
        self,
        old_state: FileState,
        new_file: Dict[str, Any],
    ) -> bool:
        """检查文件是否被修改

        比较策略：
        1. 如果有 SHA1，优先比较 SHA1
        2. 否则比较大小和修改时间

        Args:
            old_state: 旧文件状态
            new_file: 新文件信息

        Returns:
            是否被修改
        """
        # 比较 SHA1
        old_sha1 = old_state.sha1
        new_sha1 = new_file.get("sha1")

        if old_sha1 and new_sha1:
            return old_sha1 != new_sha1

        # 比较大小
        if old_state.size != new_file.get("size", 0):
            return True

        # 比较修改时间
        old_mtime = old_state.mtime
        new_mtime = new_file.get("mtime")

        if old_mtime and new_mtime and old_mtime != new_mtime:
            return True

        return False

    async def update_scan_state(
        self,
        target: str,
        task_id: str,
        files: List[Dict[str, Any]],
        scan_time: Optional[str] = None,
    ) -> None:
        """更新扫描状态

        Args:
            target: 扫描目标
            task_id: 任务 ID
            files: 文件列表
            scan_time: 扫描时间（可选，默认当前时间）
        """
        await self._ensure_loaded()

        if scan_time is None:
            # IMPORTANT:
            # Tests compare scan_time against naive `datetime.now()` values.
            # To avoid naive/aware mismatches and timezone-dependent failures
            # across CI environments, persist a *naive* ISO timestamp.
            #
            # Keep microsecond precision so `before_time <= scan_time <= after_time`
            # remains stable on fast filesystems.
            scan_time = datetime.now().isoformat(timespec="microseconds")

        # 构建文件状态
        file_states: Dict[str, FileState] = {}
        for f in files:
            file_id = f["file_id"]
            file_states[file_id] = FileState(
                file_id=file_id,
                path=f.get("path", ""),
                size=f.get("size", 0),
                sha1=f.get("sha1"),
                mtime=f.get("mtime"),
                scan_time=scan_time,
                status="existing",
            )

        previous_state = self._states.get(target)
        had_previous_state = target in self._states
        self._states[target] = ScanState(
            target=target,
            last_scan_time=scan_time,
            last_scan_task_id=task_id,
            total_files=len(files),
            file_states=file_states,
        )

        try:
            await self._save()
        except Exception:
            if had_previous_state:
                self._states[target] = previous_state  # type: ignore[assignment]
            else:
                self._states.pop(target, None)
            raise

    async def mark_file_status(
        self,
        target: str,
        file_id: str,
        status: Literal["new", "modified", "existing", "deleted"],
    ) -> None:
        """标记文件状态

        Args:
            target: 扫描目标
            file_id: 文件 ID
            status: 状态
        """
        await self._ensure_loaded()

        state = self._states.get(target)
        if state is None:
            return

        file_state = state.file_states.get(file_id)
        if file_state:
            previous_status = file_state.status
            file_state.status = status
            try:
                await self._save()
            except Exception:
                file_state.status = previous_status
                raise

    async def clear_state(self, target: str) -> bool:
        """清除扫描状态

        Args:
            target: 扫描目标

        Returns:
            是否成功清除
        """
        await self._ensure_loaded()

        if target in self._states:
            previous_state = self._states.pop(target)
            try:
                await self._save()
            except Exception:
                self._states[target] = previous_state
                raise
            return True
        return False

    async def clear_all(self) -> int:
        """清除所有扫描状态

        Returns:
            清除的状态数量
        """
        await self._ensure_loaded()

        count = len(self._states)
        previous_states = dict(self._states)
        self._states.clear()
        try:
            await self._save()
        except Exception:
            self._states = previous_states
            raise
        return count

    async def _ensure_loaded(self) -> None:
        """确保数据已加载"""
        if not self._loaded:
            await self._load()

    async def _load(self) -> None:
        """从文件加载数据"""
        if not self._storage_path or not self._storage_path.exists():
            self._loaded = True
            return

        try:
            content = await asyncio.to_thread(self._storage_path.read_text, encoding="utf-8")
            data = json.loads(content)

            loaded_states: Dict[str, ScanState] = {}
            for target, state_data in data.items():
                loaded_states[target] = ScanState.from_dict(state_data)

            self._states = loaded_states
            self._loaded = True

        except Exception as e:
            self._loaded = False
            self._states.clear()
            biz.warn_once(
                "⚠️ 加载增量扫描状态失败：已中止使用损坏状态。建议：请检查状态文件内容或删除后重试。",
                exc=e,
            )
            raise

    async def _save(self) -> None:
        """保存数据到文件"""
        if not self._storage_path:
            return

        try:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)

            data = {target: state.to_dict() for target, state in self._states.items()}
            content = json.dumps(data, ensure_ascii=False, indent=2)
            await asyncio.to_thread(self._storage_path.write_text, content, encoding="utf-8")

        except Exception as e:
            biz.warn_once(
                "⚠️ 保存增量扫描状态失败：本次进度未落盘，调用方应中止当前状态更新。建议：请检查目录权限或磁盘状态后重试。",
                exc=e,
            )
            raise

    def clear_cache(self) -> None:
        """清除缓存，强制下次重新加载"""
        self._loaded = False
        self._states.clear()


# 全局单例
_incremental_store: Optional[IncrementalStore] = None


def get_incremental_store(storage_path: Optional[str] = None) -> IncrementalStore:
    """获取增量扫描存储单例

    Args:
        storage_path: 存储文件路径（可选）

    Returns:
        增量扫描存储实例
    """
    global _incremental_store
    if _incremental_store is None:
        resolved_path = storage_path or str(get_default_incremental_path())
        _incremental_store = IncrementalStore(resolved_path)
    return _incremental_store

"""增量扫描属性测试

Property 37: 增量扫描时间戳正确性
Property 38: 增量扫描状态持久化

Validates: Requirements 16.3, 16.6
"""

from __future__ import annotations

import asyncio
import json
import tempfile
from datetime import datetime, timedelta
from core.time_utils import parse_iso_datetime_utc
from pathlib import Path
from typing import Any, Dict, List

from hypothesis import given, settings, strategies as st

from services.dedup.stores.incremental_store import (
    FileState,
    ScanState,
    IncrementalScanResult,
    IncrementalStore,
)


def run_async(coro):
    """运行异步协程的辅助函数"""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ============================================================================
# 策略定义
# ============================================================================

@st.composite
def file_id_strategy(draw):
    """生成文件 ID"""
    return draw(st.text(
        alphabet="abcdefghijklmnopqrstuvwxyz0123456789",
        min_size=8,
        max_size=32,
    ))


@st.composite
def file_path_strategy(draw):
    """生成文件路径"""
    parts = draw(st.lists(
        st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-", min_size=1, max_size=20),
        min_size=1,
        max_size=5,
    ))
    ext = draw(st.sampled_from([".mkv", ".mp4", ".avi", ".ts"]))
    return "/".join(parts) + ext


@st.composite
def sha1_strategy(draw):
    """生成 SHA1 哈希"""
    return draw(st.text(alphabet="0123456789abcdef", min_size=40, max_size=40))


@st.composite
def iso_datetime_strategy(draw):
    """生成 ISO 8601 日期时间字符串"""
    year = draw(st.integers(min_value=2020, max_value=2025))
    month = draw(st.integers(min_value=1, max_value=12))
    day = draw(st.integers(min_value=1, max_value=28))
    hour = draw(st.integers(min_value=0, max_value=23))
    minute = draw(st.integers(min_value=0, max_value=59))
    second = draw(st.integers(min_value=0, max_value=59))
    return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"


@st.composite
def file_state_strategy(draw):
    """生成 FileState"""
    return FileState(
        file_id=draw(file_id_strategy()),
        path=draw(file_path_strategy()),
        size=draw(st.integers(min_value=1, max_value=10_000_000_000)),
        sha1=draw(st.one_of(st.none(), sha1_strategy())),
        mtime=draw(st.one_of(st.none(), iso_datetime_strategy())),
        scan_time=draw(st.one_of(st.none(), iso_datetime_strategy())),
        status=draw(st.sampled_from(["new", "modified", "existing", "deleted"])),
    )


@st.composite
def scan_state_strategy(draw):
    """生成 ScanState"""
    target = draw(st.sampled_from(["115", "emby", "all"]))
    file_states_list = draw(st.lists(file_state_strategy(), min_size=0, max_size=10))
    file_states = {fs.file_id: fs for fs in file_states_list}
    
    return ScanState(
        target=target,
        last_scan_time=draw(st.one_of(st.none(), iso_datetime_strategy())),
        last_scan_task_id=draw(st.one_of(st.none(), file_id_strategy())),
        total_files=len(file_states),
        file_states=file_states,
    )


@st.composite
def file_info_strategy(draw):
    """生成文件信息字典（用于 compare_files）"""
    return {
        "file_id": draw(file_id_strategy()),
        "path": draw(file_path_strategy()),
        "size": draw(st.integers(min_value=1, max_value=10_000_000_000)),
        "sha1": draw(st.one_of(st.none(), sha1_strategy())),
        "mtime": draw(st.one_of(st.none(), iso_datetime_strategy())),
    }


# ============================================================================
# Property 37: 增量扫描时间戳正确性
# ============================================================================

class TestIncrementalScanTimestamp:
    """Property 37: 增量扫描时间戳正确性
    
    Validates: Requirements 16.3
    """

    @given(
        target=st.sampled_from(["115", "emby", "all"]),
        task_id=file_id_strategy(),
        files=st.lists(file_info_strategy(), min_size=1, max_size=20),
    )
    @settings(max_examples=100)
    def test_scan_time_recorded_after_update(
        self,
        target: str,
        task_id: str,
        files: List[Dict[str, Any]],
    ):
        """更新扫描状态后，扫描时间应被正确记录
        
        **Validates: Requirements 16.3**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                store = IncrementalStore(str(storage_path))
                
                # 确保文件 ID 唯一
                unique_files = []
                seen_ids = set()
                for f in files:
                    if f["file_id"] not in seen_ids:
                        seen_ids.add(f["file_id"])
                        unique_files.append(f)
                
                if not unique_files:
                    return  # 跳过空列表
                
                # 记录更新前的时间
                before_time = datetime.now()
                
                # 更新扫描状态
                await store.update_scan_state(
                    target=target,
                    task_id=task_id,
                    files=unique_files,
                )
                
                # 记录更新后的时间
                after_time = datetime.now()
                
                # 获取扫描状态
                state = await store.get_scan_state(target)
                
                # 验证扫描时间被记录
                assert state is not None
                assert state.last_scan_time is not None
                
                # 验证扫描时间在合理范围内
                scan_time = parse_iso_datetime_utc(state.last_scan_time)
                assert before_time <= scan_time <= after_time
                
                # 验证任务 ID 被记录
                assert state.last_scan_task_id == task_id
        
        run_async(run_test())
    
    @given(
        target=st.sampled_from(["115", "emby", "all"]),
    )
    @settings(max_examples=50)
    def test_no_scan_time_for_new_target(self, target: str):
        """新目标应该没有扫描时间记录
        
        **Validates: Requirements 16.3**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                store = IncrementalStore(str(storage_path))
                
                # 获取上次扫描时间
                last_scan_time = await store.get_last_scan_time(target)
                
                # 新目标应该没有扫描时间
                assert last_scan_time is None
        
        run_async(run_test())
    
    @given(
        target=st.sampled_from(["115", "emby", "all"]),
        task_id=file_id_strategy(),
        files=st.lists(file_info_strategy(), min_size=1, max_size=10),
        custom_time=iso_datetime_strategy(),
    )
    @settings(max_examples=100)
    def test_custom_scan_time_respected(
        self,
        target: str,
        task_id: str,
        files: List[Dict[str, Any]],
        custom_time: str,
    ):
        """自定义扫描时间应被正确使用
        
        **Validates: Requirements 16.3**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                store = IncrementalStore(str(storage_path))
                
                # 确保文件 ID 唯一
                unique_files = []
                seen_ids = set()
                for f in files:
                    if f["file_id"] not in seen_ids:
                        seen_ids.add(f["file_id"])
                        unique_files.append(f)
                
                if not unique_files:
                    return
                
                # 使用自定义扫描时间更新状态
                await store.update_scan_state(
                    target=target,
                    task_id=task_id,
                    files=unique_files,
                    scan_time=custom_time,
                )
                
                # 获取扫描状态
                state = await store.get_scan_state(target)
                
                # 验证自定义时间被使用
                assert state is not None
                assert state.last_scan_time == custom_time
        
        run_async(run_test())


# ============================================================================
# Property 38: 增量扫描状态持久化
# ============================================================================

class TestIncrementalScanPersistence:
    """Property 38: 增量扫描状态持久化
    
    Validates: Requirements 16.6
    """
    
    @given(
        target=st.sampled_from(["115", "emby", "all"]),
        task_id=file_id_strategy(),
        files=st.lists(file_info_strategy(), min_size=1, max_size=20),
    )
    @settings(max_examples=100)
    def test_state_persisted_to_file(
        self,
        target: str,
        task_id: str,
        files: List[Dict[str, Any]],
    ):
        """扫描状态应被持久化到文件
        
        **Validates: Requirements 16.6**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                store = IncrementalStore(str(storage_path))
                
                # 确保文件 ID 唯一
                unique_files = []
                seen_ids = set()
                for f in files:
                    if f["file_id"] not in seen_ids:
                        seen_ids.add(f["file_id"])
                        unique_files.append(f)
                
                if not unique_files:
                    return
                
                # 更新扫描状态
                await store.update_scan_state(
                    target=target,
                    task_id=task_id,
                    files=unique_files,
                )
                
                # 验证文件已创建
                assert storage_path.exists()
                
                # 验证文件内容是有效的 JSON
                content = await asyncio.to_thread(storage_path.read_text, encoding="utf-8")
                data = json.loads(content)
                
                # 验证目标存在于数据中
                assert target in data
                assert data[target]["last_scan_task_id"] == task_id
                assert data[target]["total_files"] == len(unique_files)
        
        run_async(run_test())
    
    @given(
        target=st.sampled_from(["115", "emby", "all"]),
        task_id=file_id_strategy(),
        files=st.lists(file_info_strategy(), min_size=1, max_size=10),
    )
    @settings(max_examples=100)
    def test_state_survives_reload(
        self,
        target: str,
        task_id: str,
        files: List[Dict[str, Any]],
    ):
        """扫描状态应在重新加载后保持不变
        
        **Validates: Requirements 16.6**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                
                # 确保文件 ID 唯一
                unique_files = []
                seen_ids = set()
                for f in files:
                    if f["file_id"] not in seen_ids:
                        seen_ids.add(f["file_id"])
                        unique_files.append(f)
                
                if not unique_files:
                    return
                
                # 第一个实例：保存状态
                store1 = IncrementalStore(str(storage_path))
                await store1.update_scan_state(
                    target=target,
                    task_id=task_id,
                    files=unique_files,
                )
                
                state1 = await store1.get_scan_state(target)
                
                # 第二个实例：加载状态
                store2 = IncrementalStore(str(storage_path))
                state2 = await store2.get_scan_state(target)
                
                # 验证状态一致
                assert state2 is not None
                assert state2.target == state1.target
                assert state2.last_scan_time == state1.last_scan_time
                assert state2.last_scan_task_id == state1.last_scan_task_id
                assert state2.total_files == state1.total_files
                assert len(state2.file_states) == len(state1.file_states)
        
        run_async(run_test())

    @given(
        target=st.sampled_from(["115", "emby", "all"]),
        task_id=file_id_strategy(),
        files=st.lists(file_info_strategy(), min_size=1, max_size=10),
    )
    @settings(max_examples=100)
    def test_clear_state_removes_data(
        self,
        target: str,
        task_id: str,
        files: List[Dict[str, Any]],
    ):
        """清除状态应移除数据
        
        **Validates: Requirements 16.6**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                store = IncrementalStore(str(storage_path))
                
                # 确保文件 ID 唯一
                unique_files = []
                seen_ids = set()
                for f in files:
                    if f["file_id"] not in seen_ids:
                        seen_ids.add(f["file_id"])
                        unique_files.append(f)
                
                if not unique_files:
                    return
                
                # 保存状态
                await store.update_scan_state(
                    target=target,
                    task_id=task_id,
                    files=unique_files,
                )
                
                # 验证状态存在
                state = await store.get_scan_state(target)
                assert state is not None
                
                # 清除状态
                result = await store.clear_state(target)
                assert result is True
                
                # 验证状态已清除
                state = await store.get_scan_state(target)
                assert state is None
        
        run_async(run_test())


# ============================================================================
# 增量扫描比较测试
# ============================================================================

class TestIncrementalScanComparison:
    """增量扫描文件比较测试
    
    Validates: Requirements 16.1, 16.2, 16.4, 16.5
    """
    
    @given(
        target=st.sampled_from(["115", "emby", "all"]),
        files=st.lists(file_info_strategy(), min_size=1, max_size=20),
    )
    @settings(max_examples=100)
    def test_first_scan_all_new(
        self,
        target: str,
        files: List[Dict[str, Any]],
    ):
        """首次扫描时所有文件应标记为新增
        
        **Validates: Requirements 16.1**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                store = IncrementalStore(str(storage_path))
                
                # 确保文件 ID 唯一
                unique_files = []
                seen_ids = set()
                for f in files:
                    if f["file_id"] not in seen_ids:
                        seen_ids.add(f["file_id"])
                        unique_files.append(f)
                
                if not unique_files:
                    return
                
                # 首次扫描比较
                result = await store.compare_files(target, unique_files)
                
                # 所有文件应标记为新增
                assert len(result.new_files) == len(unique_files)
                assert len(result.modified_files) == 0
                assert len(result.existing_files) == 0
                assert len(result.deleted_files) == 0
        
        run_async(run_test())
    
    @given(
        target=st.sampled_from(["115", "emby", "all"]),
        task_id=file_id_strategy(),
        files=st.lists(file_info_strategy(), min_size=1, max_size=10),
    )
    @settings(max_examples=100)
    def test_unchanged_files_marked_existing(
        self,
        target: str,
        task_id: str,
        files: List[Dict[str, Any]],
    ):
        """未修改的文件应标记为已存在
        
        **Validates: Requirements 16.2**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                store = IncrementalStore(str(storage_path))
                
                # 确保文件 ID 唯一
                unique_files = []
                seen_ids = set()
                for f in files:
                    if f["file_id"] not in seen_ids:
                        seen_ids.add(f["file_id"])
                        unique_files.append(f)
                
                if not unique_files:
                    return
                
                # 第一次扫描并保存状态
                await store.update_scan_state(
                    target=target,
                    task_id=task_id,
                    files=unique_files,
                )
                
                # 第二次扫描（相同文件）
                result = await store.compare_files(target, unique_files)
                
                # 所有文件应标记为已存在
                assert len(result.new_files) == 0
                assert len(result.modified_files) == 0
                assert len(result.existing_files) == len(unique_files)
                assert len(result.deleted_files) == 0
        
        run_async(run_test())
    
    @given(
        target=st.sampled_from(["115", "emby", "all"]),
        task_id=file_id_strategy(),
        files=st.lists(file_info_strategy(), min_size=2, max_size=10),
    )
    @settings(max_examples=100)
    def test_new_files_detected(
        self,
        target: str,
        task_id: str,
        files: List[Dict[str, Any]],
    ):
        """新增文件应被正确检测
        
        **Validates: Requirements 16.4**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                store = IncrementalStore(str(storage_path))
                
                # 确保文件 ID 唯一
                unique_files = []
                seen_ids = set()
                for f in files:
                    if f["file_id"] not in seen_ids:
                        seen_ids.add(f["file_id"])
                        unique_files.append(f)
                
                if len(unique_files) < 2:
                    return
                
                # 第一次扫描只包含部分文件
                first_batch = unique_files[:len(unique_files)//2]
                await store.update_scan_state(
                    target=target,
                    task_id=task_id,
                    files=first_batch,
                )
                
                # 第二次扫描包含所有文件
                result = await store.compare_files(target, unique_files)
                
                # 新文件应被检测到
                new_ids = set(result.new_files)
                first_ids = {f["file_id"] for f in first_batch}
                
                for f in unique_files:
                    if f["file_id"] not in first_ids:
                        assert f["file_id"] in new_ids
        
        run_async(run_test())
    
    @given(
        target=st.sampled_from(["115", "emby", "all"]),
        task_id=file_id_strategy(),
        files=st.lists(file_info_strategy(), min_size=2, max_size=10),
    )
    @settings(max_examples=100)
    def test_deleted_files_detected(
        self,
        target: str,
        task_id: str,
        files: List[Dict[str, Any]],
    ):
        """已删除文件应被正确检测
        
        **Validates: Requirements 16.5**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                store = IncrementalStore(str(storage_path))
                
                # 确保文件 ID 唯一
                unique_files = []
                seen_ids = set()
                for f in files:
                    if f["file_id"] not in seen_ids:
                        seen_ids.add(f["file_id"])
                        unique_files.append(f)
                
                if len(unique_files) < 2:
                    return
                
                # 第一次扫描包含所有文件
                await store.update_scan_state(
                    target=target,
                    task_id=task_id,
                    files=unique_files,
                )
                
                # 第二次扫描只包含部分文件
                second_batch = unique_files[:len(unique_files)//2]
                result = await store.compare_files(target, second_batch)
                
                # 删除的文件应被检测到
                deleted_ids = set(result.deleted_files)
                second_ids = {f["file_id"] for f in second_batch}
                
                for f in unique_files:
                    if f["file_id"] not in second_ids:
                        assert f["file_id"] in deleted_ids
        
        run_async(run_test())
    
    @given(
        target=st.sampled_from(["115", "emby", "all"]),
        task_id=file_id_strategy(),
        file_info=file_info_strategy(),
    )
    @settings(max_examples=100)
    def test_modified_files_detected_by_size(
        self,
        target: str,
        task_id: str,
        file_info: Dict[str, Any],
    ):
        """通过大小变化检测修改的文件
        
        **Validates: Requirements 16.4**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                store = IncrementalStore(str(storage_path))
                
                # 第一次扫描
                await store.update_scan_state(
                    target=target,
                    task_id=task_id,
                    files=[file_info],
                )
                
                # 修改文件大小
                modified_file = file_info.copy()
                modified_file["size"] = file_info["size"] + 1000
                modified_file["sha1"] = None  # 清除 SHA1 以测试大小比较
                
                # 第二次扫描
                result = await store.compare_files(target, [modified_file])
                
                # 文件应被标记为修改
                assert file_info["file_id"] in result.modified_files
        
        run_async(run_test())
    
    @given(
        target=st.sampled_from(["115", "emby", "all"]),
        task_id=file_id_strategy(),
        file_info=file_info_strategy(),
        new_sha1=sha1_strategy(),
    )
    @settings(max_examples=100)
    def test_modified_files_detected_by_sha1(
        self,
        target: str,
        task_id: str,
        file_info: Dict[str, Any],
        new_sha1: str,
    ):
        """通过 SHA1 变化检测修改的文件
        
        **Validates: Requirements 16.4**
        """
        async def run_test():
            with tempfile.TemporaryDirectory() as tmpdir:
                storage_path = Path(tmpdir) / "incremental.json"
                store = IncrementalStore(str(storage_path))
                
                # 确保原始文件有 SHA1
                original_file = file_info.copy()
                original_sha1 = "a" * 40
                original_file["sha1"] = original_sha1
                
                # 第一次扫描
                await store.update_scan_state(
                    target=target,
                    task_id=task_id,
                    files=[original_file],
                )
                
                # 修改文件 SHA1（确保不同）
                modified_file = original_file.copy()
                modified_file["sha1"] = new_sha1 if new_sha1 != original_sha1 else "b" * 40
                
                # 第二次扫描
                result = await store.compare_files(target, [modified_file])
                
                # 文件应被标记为修改
                assert file_info["file_id"] in result.modified_files
        
        run_async(run_test())


# ============================================================================
# 数据模型序列化测试
# ============================================================================

class TestIncrementalModels:
    """增量扫描数据模型测试"""
    
    @given(file_state=file_state_strategy())
    @settings(max_examples=100)
    def test_file_state_round_trip(self, file_state: FileState):
        """FileState 序列化 Round-Trip"""
        data = file_state.to_dict()
        restored = FileState.from_dict(data)
        
        assert restored.file_id == file_state.file_id
        assert restored.path == file_state.path
        assert restored.size == file_state.size
        assert restored.sha1 == file_state.sha1
        assert restored.mtime == file_state.mtime
        assert restored.scan_time == file_state.scan_time
        assert restored.status == file_state.status
    
    @given(scan_state=scan_state_strategy())
    @settings(max_examples=100)
    def test_scan_state_round_trip(self, scan_state: ScanState):
        """ScanState 序列化 Round-Trip"""
        json_str = scan_state.to_json()
        restored = ScanState.from_json(json_str)
        
        assert restored.target == scan_state.target
        assert restored.last_scan_time == scan_state.last_scan_time
        assert restored.last_scan_task_id == scan_state.last_scan_task_id
        assert restored.total_files == scan_state.total_files
        assert len(restored.file_states) == len(scan_state.file_states)
    
    @given(
        new_files=st.lists(file_id_strategy(), min_size=0, max_size=10),
        modified_files=st.lists(file_id_strategy(), min_size=0, max_size=10),
        existing_files=st.lists(file_id_strategy(), min_size=0, max_size=10),
        deleted_files=st.lists(file_id_strategy(), min_size=0, max_size=10),
    )
    @settings(max_examples=100)
    def test_incremental_result_properties(
        self,
        new_files: List[str],
        modified_files: List[str],
        existing_files: List[str],
        deleted_files: List[str],
    ):
        """IncrementalScanResult 属性计算正确性"""
        result = IncrementalScanResult(
            new_files=new_files,
            modified_files=modified_files,
            existing_files=existing_files,
            deleted_files=deleted_files,
        )
        
        assert result.total_new == len(new_files)
        assert result.total_modified == len(modified_files)
        assert result.total_existing == len(existing_files)
        assert result.total_deleted == len(deleted_files)
        assert result.total_changed == len(new_files) + len(modified_files)

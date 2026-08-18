"""单文件操作属性测试

Property 52: 单文件推荐更新正确性

Validates: Requirements 23.1, 23.5
"""

from __future__ import annotations

import asyncio
from typing import List, Optional

from hypothesis import given, settings
from hypothesis import strategies as st

from services.dedup.models import DuplicateGroup, MediaFile
from services.dedup.services.file_ops import (
    FileOpsService,
)
from services.dedup.stores.task_store import TaskStore

# =============================================================================
# Test Helpers
# =============================================================================


def run_async(coro):
    """运行异步函数的辅助方法"""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def create_test_file(
    file_id: str,
    path: str,
    size: int = 1000,
    quality_score: float = 50.0,
    is_recommended: bool = False,
) -> MediaFile:
    """创建测试用媒体文件"""
    return MediaFile(
        file_id=file_id,
        path=path,
        name=path.split("/")[-1] if "/" in path else path,
        size=size,
        sha1=f"sha1_{file_id}",
        pick_code=f"pick_{file_id}",
        quality_score=quality_score,
        is_recommended=is_recommended,
        is_adult=False,
        data_source="115",
    )


def create_test_group(
    group_id: str,
    files: List[MediaFile],
    recommended_file_id: Optional[str] = None,
) -> DuplicateGroup:
    """创建测试用重复组"""
    if not files:
        files = [
            create_test_file(f"{group_id}_f1", f"/path/{group_id}/file1.mkv", 1000, 80.0, True),
            create_test_file(f"{group_id}_f2", f"/path/{group_id}/file2.mkv", 1000, 40.0, False),
        ]

    if recommended_file_id is None:
        recommended_file_id = files[0].file_id

    # 设置推荐状态
    for f in files:
        f.is_recommended = f.file_id == recommended_file_id

    total_size = sum(f.size for f in files)
    recommended_file = next((f for f in files if f.file_id == recommended_file_id), files[0])
    reclaimable_size = total_size - recommended_file.size

    return DuplicateGroup(
        group_id=group_id,
        media_title=f"Test Media {group_id}",
        media_id=f"tmdb:{group_id}",
        media_type="movie",
        match_type="exact",
        file_count=len(files),
        total_size=total_size,
        reclaimable_size=reclaimable_size,
        files=files,
        recommended_file_id=recommended_file_id,
        best_score=max(f.quality_score for f in files),
        worst_score=min(f.quality_score for f in files),
        is_exact_duplicate=True,
    )


class MockTaskStore(TaskStore):
    """模拟任务存储"""

    def __init__(self, groups: List[DuplicateGroup] = None):
        super().__init__()
        self._mock_groups = groups or []
        self._mock_task_id = "mock_task_123"

    async def get_results(self, task_id: str) -> Optional[List[DuplicateGroup]]:
        return self._mock_groups

    async def get_latest_completed_task(self):
        from services.dedup.models import ScanTaskStatus

        return ScanTaskStatus(
            task_id=self._mock_task_id,
            status="completed",
            progress=100.0,
            scanned_count=100,
            total_count=100,
        )


# =============================================================================
# Strategies
# =============================================================================


@st.composite
def file_strategy(draw, file_id_prefix: str = "file"):
    """生成随机媒体文件"""
    file_id = f"{file_id_prefix}_{draw(st.integers(min_value=1, max_value=1000))}"
    size = draw(st.integers(min_value=100, max_value=10000000))
    score = draw(st.floats(min_value=0.0, max_value=100.0, allow_nan=False))

    return create_test_file(
        file_id=file_id,
        path=f"/media/{file_id}.mkv",
        size=size,
        quality_score=score,
        is_recommended=False,
    )


@st.composite
def group_with_files_strategy(draw, min_files: int = 2, max_files: int = 5):
    """生成带有多个文件的重复组"""
    group_id = f"group_{draw(st.integers(min_value=1, max_value=1000))}"
    file_count = draw(st.integers(min_value=min_files, max_value=max_files))

    files = []
    for i in range(file_count):
        file_id = f"{group_id}_f{i}"
        size = draw(st.integers(min_value=100, max_value=10000000))
        score = draw(st.floats(min_value=0.0, max_value=100.0, allow_nan=False))
        files.append(
            create_test_file(
                file_id=file_id,
                path=f"/media/{group_id}/file{i}.mkv",
                size=size,
                quality_score=score,
            )
        )

    # 随机选择一个作为推荐
    recommended_idx = draw(st.integers(min_value=0, max_value=len(files) - 1))
    recommended_file_id = files[recommended_idx].file_id

    return create_test_group(group_id, files, recommended_file_id)


# =============================================================================
# Property 52: 单文件推荐更新正确性
# =============================================================================


class TestSetRecommendedCorrectness:
    """Property 52: 单文件推荐更新正确性

    Validates: Requirements 23.1, 23.5
    """

    @given(group=group_with_files_strategy(min_files=2, max_files=5))
    @settings(max_examples=100)
    def test_set_recommended_updates_group(self, group: DuplicateGroup):
        """设置推荐版本后，组的推荐文件 ID 更新

        **Validates: Requirements 23.1**
        """
        # 选择一个非推荐文件
        non_recommended = [f for f in group.files if not f.is_recommended]
        if not non_recommended:
            return  # 所有文件都是推荐的，跳过

        target_file = non_recommended[0]
        old_recommended_id = group.recommended_file_id

        # 创建服务
        mock_store = MockTaskStore([group])
        service = FileOpsService(task_store=mock_store)

        # 执行设置推荐
        result = run_async(service.set_recommended(target_file.file_id))

        # 验证结果
        assert result.success
        assert result.file_id == target_file.file_id
        assert result.group_id == group.group_id
        assert result.old_recommended_id == old_recommended_id

        # 验证组状态更新
        assert group.recommended_file_id == target_file.file_id
        assert target_file.is_recommended

        # 验证旧推荐文件不再是推荐
        old_recommended = next((f for f in group.files if f.file_id == old_recommended_id), None)
        if old_recommended and old_recommended.file_id != target_file.file_id:
            assert not old_recommended.is_recommended

    @given(group=group_with_files_strategy(min_files=2, max_files=5))
    @settings(max_examples=100)
    def test_set_recommended_recalculates_reclaimable_size(self, group: DuplicateGroup):
        """设置推荐版本后，可释放空间重新计算

        **Validates: Requirements 23.5**
        """
        # 选择一个非推荐文件
        non_recommended = [f for f in group.files if not f.is_recommended]
        if not non_recommended:
            return

        target_file = non_recommended[0]
        total_size = sum(f.size for f in group.files)
        expected_reclaimable = total_size - target_file.size

        # 创建服务
        mock_store = MockTaskStore([group])
        service = FileOpsService(task_store=mock_store)

        # 执行设置推荐
        result = run_async(service.set_recommended(target_file.file_id))

        # 验证可释放空间
        assert result.success
        assert result.new_reclaimable_size == expected_reclaimable
        assert group.reclaimable_size == expected_reclaimable

    @given(group=group_with_files_strategy(min_files=2, max_files=5))
    @settings(max_examples=50)
    def test_set_recommended_idempotent(self, group: DuplicateGroup):
        """对已推荐文件再次设置推荐是幂等的"""
        recommended_file = next(f for f in group.files if f.is_recommended)

        # 创建服务
        mock_store = MockTaskStore([group])
        service = FileOpsService(task_store=mock_store)

        # 执行设置推荐（对已推荐文件）
        result = run_async(service.set_recommended(recommended_file.file_id))

        # 验证结果
        assert result.success
        assert result.file_id == recommended_file.file_id
        assert "已是推荐版本" in result.message

    @given(group=group_with_files_strategy(min_files=2, max_files=5))
    @settings(max_examples=50)
    def test_set_recommended_only_one_recommended(self, group: DuplicateGroup):
        """设置推荐后，组内只有一个推荐文件"""
        # 选择一个非推荐文件
        non_recommended = [f for f in group.files if not f.is_recommended]
        if not non_recommended:
            return

        target_file = non_recommended[0]

        # 创建服务
        mock_store = MockTaskStore([group])
        service = FileOpsService(task_store=mock_store)

        # 执行设置推荐
        result = run_async(service.set_recommended(target_file.file_id))

        # 验证只有一个推荐文件
        assert result.success
        recommended_count = sum(1 for f in group.files if f.is_recommended)
        assert recommended_count == 1

        # 验证推荐的是目标文件
        recommended_file = next(f for f in group.files if f.is_recommended)
        assert recommended_file.file_id == target_file.file_id


# =============================================================================
# File Detail Tests
# =============================================================================


class TestFileDetailCorrectness:
    """文件详情获取正确性测试"""

    @given(group=group_with_files_strategy(min_files=2, max_files=5))
    @settings(max_examples=50)
    def test_get_file_detail_returns_correct_info(self, group: DuplicateGroup):
        """获取文件详情返回正确信息"""
        target_file = group.files[0]

        # 创建服务
        mock_store = MockTaskStore([group])
        service = FileOpsService(task_store=mock_store)

        # 获取详情
        detail = run_async(service.get_file_detail(target_file.file_id))

        # 验证基本信息
        assert detail is not None
        assert detail.file_id == target_file.file_id
        assert detail.path == target_file.path
        assert detail.name == target_file.name
        assert detail.size == target_file.size
        assert detail.is_recommended == target_file.is_recommended

        # 验证组信息
        assert detail.group_id == group.group_id
        assert detail.group_title == group.media_title

    @given(group=group_with_files_strategy(min_files=2, max_files=5))
    @settings(max_examples=50)
    def test_get_file_detail_not_found(self, group: DuplicateGroup):
        """获取不存在的文件返回 None"""
        # 创建服务
        mock_store = MockTaskStore([group])
        service = FileOpsService(task_store=mock_store)

        # 获取不存在的文件
        detail = run_async(service.get_file_detail("nonexistent_file_id"))

        assert detail is None


# =============================================================================
# Clean File Tests
# =============================================================================


class TestCleanFileCorrectness:
    """清理单个文件正确性测试"""

    @given(group=group_with_files_strategy(min_files=2, max_files=5))
    @settings(max_examples=50)
    def test_legacy_clean_non_recommended_file_fails_closed(self, group: DuplicateGroup):
        """Legacy single-file clean is disabled for every file."""
        # 选择一个非推荐文件
        non_recommended = [f for f in group.files if not f.is_recommended]
        if not non_recommended:
            return

        target_file = non_recommended[0]

        # 创建服务
        mock_store = MockTaskStore([group])
        service = FileOpsService(task_store=mock_store)

        # 执行清理
        result = run_async(service.clean_file(target_file.file_id, "move"))

        # 验证结果
        assert not result.success
        assert result.file_id == target_file.file_id
        assert result.action == "move"
        assert result.released_size == 0
        assert result.error_code == "legacy_clean_disabled"

    @given(group=group_with_files_strategy(min_files=2, max_files=5))
    @settings(max_examples=50)
    def test_legacy_clean_recommended_file_fails_closed(self, group: DuplicateGroup):
        """Recommended files cannot bypass the frozen clean-plan flow."""
        recommended_file = next(f for f in group.files if f.is_recommended)

        # 创建服务
        mock_store = MockTaskStore([group])
        service = FileOpsService(task_store=mock_store)

        # 尝试清理推荐文件
        result = run_async(service.clean_file(recommended_file.file_id, "delete"))

        # 验证失败
        assert not result.success
        assert result.error_code == "legacy_clean_disabled"

    @given(
        group=group_with_files_strategy(min_files=2, max_files=5),
        action=st.sampled_from(["move", "trash", "delete"]),
    )
    @settings(max_examples=50)
    def test_clean_file_with_different_actions(self, group: DuplicateGroup, action: str):
        """缺少 115 操作客户端时，不同清理方式都不能假成功"""
        # 选择一个非推荐文件
        non_recommended = [f for f in group.files if not f.is_recommended]
        if not non_recommended:
            return

        target_file = non_recommended[0]

        # 创建服务
        mock_store = MockTaskStore([group])
        service = FileOpsService(task_store=mock_store)

        # 执行清理
        result = run_async(service.clean_file(target_file.file_id, action))

        # 验证结果
        assert not result.success
        assert result.action == action
        assert result.released_size == 0
        assert result.error_code == "legacy_clean_disabled"

    def test_legacy_move_never_reaches_ops(self, monkeypatch):
        """Legacy move cannot reach Cloud115 even when an ops client exists."""
        group = create_test_group(
            "test_group",
            [
                create_test_file("f1", "/path/f1.mkv", 1000, 80.0, True),
                create_test_file("f2", "/path/f2.mkv", 1000, 40.0, False),
            ],
        )

        class _Ops:
            async def move_files_batch(self, *_args, **_kwargs):
                raise AssertionError("缺少 target_dir 时不应调用真实移动")

        from services.dedup import bootstrap

        monkeypatch.setattr(bootstrap, "get_cloud115_file_ops", lambda: _Ops())
        service = FileOpsService(task_store=MockTaskStore([group]))

        result = run_async(service.clean_file("f2", "move", target_dir=None))

        assert not result.success
        assert result.released_size == 0
        assert result.error_code == "legacy_clean_disabled"

    def test_legacy_clean_invalid_action_is_still_disabled(self):
        """Legacy action parsing cannot reopen the destructive path."""
        group = create_test_group(
            "test_group",
            [
                create_test_file("f1", "/path/f1.mkv", 1000, 80.0, True),
                create_test_file("f2", "/path/f2.mkv", 1000, 40.0, False),
            ],
        )

        # 创建服务
        mock_store = MockTaskStore([group])
        service = FileOpsService(task_store=mock_store)

        # 尝试使用无效的清理方式
        result = run_async(service.clean_file("f2", "invalid_action"))

        # 验证失败
        assert not result.success
        assert result.error_code == "legacy_clean_disabled"

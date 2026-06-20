"""操作日志属性测试

Property 32: 操作日志完整性
Property 33: 撤销操作可行性
Property 34: 撤销操作正确性
Validates: Requirements 14.1, 14.4, 14.5
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import uuid
import warnings
from typing import List

from hypothesis import given, settings
from hypothesis import strategies as st

from core.db.pool_manager import remove_async_pool
from services.dedup.models import OperationFile, OperationLogEntry, UndoResult
from services.dedup.stores.operation_log import OperationLogStore

# ============================================================================
# Helper Functions
# ============================================================================


def run_async(coro):
    """运行异步协程"""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def make_operation_file(
    file_id: str = None,
    path: str = "/media/test.mkv",
    name: str = "test.mkv",
    size: int = 1024 * 1024 * 100,
) -> OperationFile:
    """创建测试用操作文件"""
    return OperationFile(
        file_id=file_id or str(uuid.uuid4()),
        path=path,
        name=name,
        size=size,
        original_path=path,
        target_path="",
    )


def create_temp_db() -> str:
    """创建临时数据库文件"""
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return path


def cleanup_temp_db(db_path: str, store: OperationLogStore | None = None) -> None:
    """Best-effort cleanup for temp DBs used in tests.

    OperationLogStore.close() is async. If not awaited, connections/pools can leak,
    making subsequent property tests extremely slow (and /tmp tmpfs can fill up).
    """
    try:
        if store is not None:
            run_async(store.close())
        # Remove the async pool keyed by db_path to avoid global pool growth.
        run_async(remove_async_pool(db_path, close=True))
    except Exception as exc:
        warnings.warn(f"cleanup_temp_db failed: {exc}", RuntimeWarning, stacklevel=2)
    try:
        os.unlink(db_path)
    except FileNotFoundError:
        pass


# ============================================================================
# Strategies
# ============================================================================


def operation_file_strategy() -> st.SearchStrategy[OperationFile]:
    """生成 OperationFile 对象的策略"""
    return st.builds(
        OperationFile,
        file_id=st.uuids().map(str),
        path=st.text(
            alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789_-/"),
            min_size=5,
            max_size=50,
        ).map(lambda x: f"/media/{x}.mkv"),
        name=st.text(
            alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789_-"),
            min_size=1,
            max_size=30,
        ).map(lambda x: f"{x}.mkv"),
        size=st.integers(min_value=1, max_value=10_000_000_000),
        original_path=st.text(
            alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789_-/"),
            min_size=5,
            max_size=50,
        ).map(lambda x: f"/media/{x}.mkv"),
        target_path=st.just(""),
    )


# ============================================================================
# Property 32: 操作日志完整性
# ============================================================================


class TestProperty32OperationLogCompleteness:
    """Property 32: 操作日志完整性

    *For any* 清理操作，日志应记录所有必要信息（时间、操作类型、文件列表、执行结果）。

    **Validates: Requirements 14.1**
    """

    def test_log_entry_has_all_required_fields(self):
        """日志条目应包含所有必要字段

        **Validates: Requirements 14.1**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            files = [make_operation_file() for _ in range(3)]

            entry = run_async(
                store.log_operation(
                    op_type="trash",
                    files=files,
                    status="success",
                )
            )

            # 验证必要字段
            assert entry.op_id
            assert entry.op_type == "trash"
            assert entry.created_at
            assert entry.file_count == 3
            assert entry.total_size == sum(f.size for f in files)
            assert entry.status == "success"
            assert len(entry.files) == 3

        finally:
            cleanup_temp_db(db_path, store)

    @given(st.sampled_from(["move", "trash", "delete"]))
    @settings(max_examples=30)
    def test_log_records_operation_type(self, op_type: str):
        """日志应正确记录操作类型

        **Validates: Requirements 14.1**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            files = [make_operation_file()]

            entry = run_async(
                store.log_operation(
                    op_type=op_type,
                    files=files,
                )
            )

            assert entry.op_type == op_type

            # 验证可撤销性
            if op_type == "delete":
                assert entry.can_undo is False
            else:
                assert entry.can_undo is True

        finally:
            cleanup_temp_db(db_path, store)

    @given(st.lists(operation_file_strategy(), min_size=1, max_size=10))
    @settings(max_examples=50, deadline=None)
    def test_log_records_all_files(self, files: List[OperationFile]):
        """日志应记录所有涉及的文件

        **Validates: Requirements 14.1**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            entry = run_async(
                store.log_operation(
                    op_type="trash",
                    files=files,
                )
            )

            assert entry.file_count == len(files)
            assert len(entry.files) == len(files)

            # 验证文件信息完整
            for i, f in enumerate(entry.files):
                assert f.file_id == files[i].file_id
                assert f.path == files[i].path
                assert f.name == files[i].name
                assert f.size == files[i].size

        finally:
            cleanup_temp_db(db_path, store)

    def test_log_persists_to_database(self):
        """日志应持久化到数据库

        **Validates: Requirements 14.1**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            # 创建日志
            store1 = OperationLogStore(db_path=db_path)
            files = [make_operation_file()]
            entry = run_async(
                store1.log_operation(
                    op_type="trash",
                    files=files,
                )
            )
            run_async(store1.close())

            # 重新打开数据库验证
            store2 = OperationLogStore(db_path=db_path)
            retrieved = run_async(store2.get_log(entry.op_id))

            assert retrieved is not None
            assert retrieved.op_id == entry.op_id
            assert retrieved.op_type == entry.op_type
            assert retrieved.file_count == entry.file_count

            run_async(store2.close())
        finally:
            cleanup_temp_db(db_path, store)

    @given(st.integers(min_value=1, max_value=5))
    @settings(max_examples=20)
    def test_get_logs_pagination(self, page_size: int):
        """日志查询应支持分页

        **Validates: Requirements 14.1**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            # 创建多条日志
            total_logs = 10
            for _i in range(total_logs):
                files = [make_operation_file()]
                run_async(
                    store.log_operation(
                        op_type="trash",
                        files=files,
                    )
                )

            # 测试分页
            logs, total = run_async(store.get_logs(page=1, page_size=page_size))

            assert total == total_logs
            assert len(logs) == min(page_size, total_logs)

        finally:
            cleanup_temp_db(db_path, store)


# ============================================================================
# Property 33: 撤销操作可行性
# ============================================================================


class TestProperty33UndoFeasibility:
    """Property 33: 撤销操作可行性

    *For any* move 或 trash 操作，应支持撤销；delete 操作不支持撤销。

    **Validates: Requirements 14.4**
    """

    def test_move_operation_is_undoable(self):
        """move 操作应可撤销

        **Validates: Requirements 14.4**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            files = [make_operation_file()]
            entry = run_async(
                store.log_operation(
                    op_type="move",
                    files=files,
                )
            )

            assert entry.can_undo is True

        finally:
            cleanup_temp_db(db_path, store)

    def test_trash_operation_is_undoable(self):
        """trash 操作应可撤销

        **Validates: Requirements 14.4**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            files = [make_operation_file()]
            entry = run_async(
                store.log_operation(
                    op_type="trash",
                    files=files,
                )
            )

            assert entry.can_undo is True

        finally:
            cleanup_temp_db(db_path, store)

    def test_delete_operation_is_not_undoable(self):
        """delete 操作不应可撤销

        **Validates: Requirements 14.4**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            files = [make_operation_file()]
            entry = run_async(
                store.log_operation(
                    op_type="delete",
                    files=files,
                )
            )

            assert entry.can_undo is False

        finally:
            cleanup_temp_db(db_path, store)

    def test_undo_delete_returns_error(self):
        """撤销 delete 操作应返回错误

        **Validates: Requirements 14.4**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            files = [make_operation_file()]
            entry = run_async(
                store.log_operation(
                    op_type="delete",
                    files=files,
                )
            )

            result = run_async(store.undo_operation(entry.op_id))

            assert result.success is False
            assert "不支持撤销" in result.error_message

        finally:
            cleanup_temp_db(db_path, store)

    def test_undo_nonexistent_operation_returns_error(self):
        """撤销不存在的操作应返回错误

        **Validates: Requirements 14.4**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            result = run_async(store.undo_operation("nonexistent-id"))

            assert result.success is False
            assert "不存在" in result.error_message

        finally:
            cleanup_temp_db(db_path, store)


# ============================================================================
# Property 34: 撤销操作正确性
# ============================================================================


class TestProperty34UndoCorrectness:
    """Property 34: 撤销操作正确性

    *For any* 可撤销的操作，撤销后文件应恢复到原位置。

    **Validates: Requirements 14.5**
    """

    def test_undo_restores_files(self):
        """撤销应恢复文件

        **Validates: Requirements 14.5**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            # 使用模拟客户端追踪恢复操作
            restore_calls = []

            class MockCloud115Ops:
                async def restore_from_trash(self, file_id: str) -> bool:
                    restore_calls.append(file_id)
                    return True

            store = OperationLogStore(
                db_path=db_path,
                cloud115_ops=MockCloud115Ops(),
            )

            files = [make_operation_file() for _ in range(3)]
            entry = run_async(
                store.log_operation(
                    op_type="trash",
                    files=files,
                )
            )

            result = run_async(store.undo_operation(entry.op_id))

            assert result.success is True
            assert result.restored_count == 3
            assert len(restore_calls) == 3

        finally:
            cleanup_temp_db(db_path, store)

    def test_undo_move_uses_target_cid_from_logged_target_path(self):
        """move 撤销应使用日志里的 target_path CID，而不是路径 dirname

        **Validates: Requirements 14.5**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            move_calls: list[tuple[str, int | str]] = []

            class MockCloud115Ops:
                async def move_file(self, file_id: str, target_cid: int) -> bool:
                    move_calls.append((file_id, target_cid))
                    return True

            store = OperationLogStore(
                db_path=db_path,
                cloud115_ops=MockCloud115Ops(),
            )

            files = [
                OperationFile(
                    file_id="f1",
                    path="/trash/a.mkv",
                    name="a.mkv",
                    size=1024,
                    original_path="/movies/a.mkv",
                    target_path="123",
                )
            ]
            entry = run_async(
                store.log_operation(
                    op_type="move",
                    files=files,
                )
            )

            result = run_async(store.undo_operation(entry.op_id))

            assert result.success is True
            assert move_calls == [("f1", 123)]

        finally:
            cleanup_temp_db(db_path, store)

    def test_undo_marks_operation_as_undone(self):
        """撤销后应标记操作为已撤销

        **Validates: Requirements 14.5**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:

            class MockCloud115Ops:
                async def restore_from_trash(self, file_id: str) -> bool:
                    return True

            store = OperationLogStore(
                db_path=db_path,
                cloud115_ops=MockCloud115Ops(),
            )

            files = [make_operation_file()]
            entry = run_async(
                store.log_operation(
                    op_type="trash",
                    files=files,
                )
            )

            run_async(store.undo_operation(entry.op_id))

            # 重新获取日志
            updated = run_async(store.get_log(entry.op_id))

            assert updated.undone_at != ""
            assert updated.can_undo is False

        finally:
            cleanup_temp_db(db_path, store)

    def test_cannot_undo_twice(self):
        """不能重复撤销

        **Validates: Requirements 14.5**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:

            class MockCloud115Ops:
                async def restore_from_trash(self, file_id: str) -> bool:
                    return True

            store = OperationLogStore(
                db_path=db_path,
                cloud115_ops=MockCloud115Ops(),
            )

            files = [make_operation_file()]
            entry = run_async(
                store.log_operation(
                    op_type="trash",
                    files=files,
                )
            )

            # 第一次撤销
            result1 = run_async(store.undo_operation(entry.op_id))
            assert result1.success is True

            # 第二次撤销应失败
            result2 = run_async(store.undo_operation(entry.op_id))
            assert result2.success is False
            assert "已被撤销" in result2.error_message

        finally:
            cleanup_temp_db(db_path, store)

    def test_failed_undo_without_client_remains_retryable(self):
        """缺少真实客户端导致撤销失败时，应保留后续重试机会"""
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            files = [make_operation_file()]
            entry = run_async(
                store.log_operation(
                    op_type="trash",
                    files=files,
                )
            )

            result = run_async(store.undo_operation(entry.op_id))
            updated = run_async(store.get_log(entry.op_id))

            assert result.success is False
            assert result.restored_count == 0
            assert result.failed_count == 1
            assert updated.undone_at == ""
            assert updated.can_undo is True

        finally:
            cleanup_temp_db(db_path, store)

    def test_undo_handles_partial_failure(self):
        """撤销应处理部分失败

        **Validates: Requirements 14.5**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            # 模拟部分失败
            call_count = [0]

            class MockCloud115Ops:
                async def restore_from_trash(self, file_id: str) -> bool:
                    call_count[0] += 1
                    # 第二个文件失败
                    return call_count[0] != 2

            store = OperationLogStore(
                db_path=db_path,
                cloud115_ops=MockCloud115Ops(),
            )

            files = [make_operation_file() for _ in range(3)]
            entry = run_async(
                store.log_operation(
                    op_type="trash",
                    files=files,
                )
            )

            result = run_async(store.undo_operation(entry.op_id))

            assert result.success is False
            assert result.restored_count == 2
            assert result.failed_count == 1
            assert "部分文件恢复失败" in result.error_message

        finally:
            cleanup_temp_db(db_path, store)

    @given(st.lists(operation_file_strategy(), min_size=1, max_size=5))
    @settings(max_examples=30, deadline=None)
    def test_undo_restores_correct_file_count(self, files: List[OperationFile]):
        """撤销应恢复正确数量的文件

        **Validates: Requirements 14.5**
        """
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            entry = run_async(
                store.log_operation(
                    op_type="trash",
                    files=files,
                )
            )

            result = run_async(store.undo_operation(entry.op_id))

            # 缺少真实 115 客户端时，撤销恢复不能模拟成功
            assert result.success is False
            assert result.restored_count == 0
            assert result.failed_count == len(files)
            assert "部分文件恢复失败" in result.error_message

        finally:
            cleanup_temp_db(db_path, store)


# ============================================================================
# Additional Tests
# ============================================================================


class TestOperationLogBasics:
    """操作日志基础测试"""

    def test_cleanup_old_logs(self):
        """应清理旧日志"""
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            # 创建日志
            files = [make_operation_file()]
            run_async(
                store.log_operation(
                    op_type="trash",
                    files=files,
                )
            )

            # 清理（0天保留 = 全部清理）
            deleted = run_async(store.cleanup_old_logs(days=0))

            assert deleted == 1

            # 验证已清理
            logs, total = run_async(store.get_logs())
            assert total == 0

        finally:
            cleanup_temp_db(db_path, store)

    def test_get_stats(self):
        """应返回统计信息"""
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            # 创建不同类型的日志
            files = [make_operation_file(size=1024 * 1024 * 100)]
            run_async(store.log_operation(op_type="trash", files=files))
            run_async(store.log_operation(op_type="move", files=files))
            run_async(store.log_operation(op_type="delete", files=files))

            stats = run_async(store.get_stats())

            assert stats["total"] == 3
            assert "trash" in stats["by_type"]
            assert "move" in stats["by_type"]
            assert "delete" in stats["by_type"]
            # move 和 trash 可撤销，delete 不可撤销
            assert stats["undoable"] == 2

        finally:
            cleanup_temp_db(db_path, store)

    def test_filter_by_op_type(self):
        """应支持按操作类型筛选"""
        db_path = create_temp_db()
        store: OperationLogStore | None = None
        try:
            store = OperationLogStore(db_path=db_path)

            files = [make_operation_file()]
            run_async(store.log_operation(op_type="trash", files=files))
            run_async(store.log_operation(op_type="trash", files=files))
            run_async(store.log_operation(op_type="move", files=files))

            # 筛选 trash
            logs, total = run_async(store.get_logs(op_type="trash"))

            assert total == 2
            assert all(log.op_type == "trash" for log in logs)

        finally:
            cleanup_temp_db(db_path, store)

    def test_operation_log_entry_serialization(self):
        """OperationLogEntry 序列化测试"""
        files = [make_operation_file() for _ in range(2)]
        entry = OperationLogEntry(
            op_id=str(uuid.uuid4()),
            op_type="trash",
            files=files,
        )

        # 序列化
        json_str = entry.to_json()

        # 反序列化
        restored = OperationLogEntry.from_json(json_str)

        assert restored.op_id == entry.op_id
        assert restored.op_type == entry.op_type
        assert restored.file_count == entry.file_count
        assert len(restored.files) == len(entry.files)

    def test_undo_result_serialization(self):
        """UndoResult 序列化测试"""
        result = UndoResult(
            op_id=str(uuid.uuid4()),
            success=True,
            restored_count=5,
            failed_count=0,
        )

        # 序列化
        json_str = result.to_json()

        # 反序列化
        restored = UndoResult.from_json(json_str)

        assert restored.op_id == result.op_id
        assert restored.success == result.success
        assert restored.restored_count == result.restored_count

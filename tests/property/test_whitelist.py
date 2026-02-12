"""白名单管理器属性测试

Property 29: 白名单保护正确性
Property 30: 白名单持久化 Round-Trip
"""

from __future__ import annotations

import asyncio
import uuid
from typing import List

import pytest
from hypothesis import given, settings, strategies as st, assume

from services.dedup.services.whitelist import WhitelistManager, get_whitelist_manager
from services.dedup.models import MediaFile, WhitelistItem, WhitelistData


# ============================================================================
# Helper Functions
# ============================================================================

def run_async(coro):
    """运行异步协程
    
    使用新创建的事件循环来避免与 pytest-asyncio 冲突
    """
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ============================================================================
# Strategies
# ============================================================================

def path_strategy() -> st.SearchStrategy[str]:
    """生成合理路径的策略"""
    return st.text(
        alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789_-"),
        min_size=1,
        max_size=50,
    ).map(lambda x: f"/media/{x}")


def media_file_strategy(
    path: st.SearchStrategy[str] = path_strategy(),
) -> st.SearchStrategy[MediaFile]:
    """生成 MediaFile 对象的策略"""
    return st.builds(
        MediaFile,
        file_id=st.uuids().map(str),
        path=path,
        name=st.text(min_size=1, max_size=50).map(lambda x: f"{x}.mkv"),
        size=st.integers(min_value=1, max_value=10_000_000_000),
    )


def whitelist_item_strategy() -> st.SearchStrategy[WhitelistItem]:
    """生成 WhitelistItem 对象的策略"""
    return st.builds(
        WhitelistItem,
        item_id=st.uuids().map(str),
        item_type=st.sampled_from(["file", "directory"]),
        path=path_strategy(),
        reason=st.text(max_size=100),
        added_at=st.just("2024-01-01T00:00:00"),
        added_by=st.sampled_from(["user", "auto"]),
    )


# ============================================================================
# Property 29: 白名单保护正确性
# ============================================================================

class TestProperty29WhitelistProtection:
    """Property 29: 白名单保护正确性
    
    *For any* 清理操作，白名单中的文件应被跳过，不执行任何清理动作。
    
    **Validates: Requirements 12.5, 12.6**
    """
    
    @given(st.text(
        alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789"),
        min_size=1,
        max_size=50,
    ))
    @settings(max_examples=100)
    def test_file_in_whitelist_is_protected(self, filename: str):
        """白名单中的文件应被标记为受保护
        
        **Validates: Requirements 12.5**
        """
        manager = WhitelistManager()
        path = f"/media/{filename}.mkv"
        
        # 添加文件到白名单
        run_async(manager.add_file(
            file_id=str(uuid.uuid4()),
            path=path,
            reason="test",
        ))
        
        # 检查是否受保护
        file = MediaFile(
            file_id=str(uuid.uuid4()),
            path=path,
            name=f"{filename}.mkv",
            size=1000,
        )
        
        is_protected = run_async(manager.is_protected(file))
        assert is_protected, f"File at '{path}' should be protected"
    
    @given(st.text(
        alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789"),
        min_size=1,
        max_size=50,
    ))
    @settings(max_examples=100)
    def test_file_under_protected_directory_is_protected(self, subpath: str):
        """受保护目录下的文件应被标记为受保护
        
        **Validates: Requirements 12.6**
        """
        manager = WhitelistManager()
        dir_path = "/media/protected"
        
        # 添加目录到白名单
        run_async(manager.add_directory(path=dir_path, reason="test"))
        
        # 检查目录下的文件是否受保护
        file_path = f"{dir_path}/{subpath}.mkv"
        file = MediaFile(
            file_id=str(uuid.uuid4()),
            path=file_path,
            name=f"{subpath}.mkv",
            size=1000,
        )
        
        is_protected = run_async(manager.is_protected(file))
        assert is_protected, f"File at '{file_path}' under protected directory should be protected"
    
    @given(st.lists(media_file_strategy(), min_size=1, max_size=10))
    @settings(max_examples=50)
    def test_filter_protected_separates_files_correctly(
        self,
        files: List[MediaFile],
    ):
        """filter_protected 应正确分离受保护和未保护的文件
        
        **Validates: Requirements 12.5, 12.6**
        """
        assume(len(files) >= 1)
        
        manager = WhitelistManager()
        
        # 将一半文件添加到白名单
        protected_paths = set()
        for i, file in enumerate(files):
            if i % 2 == 0:
                run_async(manager.add_file(
                    file_id=file.file_id,
                    path=file.path,
                    reason="test",
                ))
                protected_paths.add(file.path)
        
        # 分离文件
        unprotected, protected = run_async(manager.filter_protected(files))
        
        # 验证分离结果
        for file in protected:
            assert file.path in protected_paths, (
                f"File at '{file.path}' should be in protected list"
            )
        
        for file in unprotected:
            assert file.path not in protected_paths, (
                f"File at '{file.path}' should not be in protected list"
            )
        
        # 验证总数
        assert len(protected) + len(unprotected) == len(files), (
            "Total count should match original file count"
        )
    
    @given(st.text(
        alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789"),
        min_size=1,
        max_size=50,
    ))
    @settings(max_examples=50)
    def test_file_not_in_whitelist_is_not_protected(self, filename: str):
        """不在白名单中的文件不应被标记为受保护
        
        **Validates: Requirements 12.5**
        """
        manager = WhitelistManager()
        path = f"/media/{filename}.mkv"
        
        # 不添加到白名单
        file = MediaFile(
            file_id=str(uuid.uuid4()),
            path=path,
            name=f"{filename}.mkv",
            size=1000,
        )
        
        is_protected = run_async(manager.is_protected(file))
        assert not is_protected, f"File at '{path}' should not be protected"


# ============================================================================
# Property 30: 白名单持久化 Round-Trip
# ============================================================================

class TestProperty30WhitelistPersistence:
    """Property 30: 白名单持久化 Round-Trip
    
    *For any* 有效的白名单项，添加后再查询应能正确返回该项。
    
    **Validates: Requirements 12.7**
    """
    
    @given(
        st.text(
            alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789"),
            min_size=1,
            max_size=50,
        ),
        st.text(max_size=100),
    )
    @settings(max_examples=100)
    def test_add_file_then_query_returns_same_item(
        self,
        filename: str,
        reason: str,
    ):
        """添加文件后查询应返回相同的条目
        
        **Validates: Requirements 12.7**
        """
        manager = WhitelistManager()
        path = f"/media/{filename}.mkv"
        file_id = str(uuid.uuid4())
        
        # 添加文件
        item = run_async(manager.add_file(
            file_id=file_id,
            path=path,
            reason=reason,
        ))
        
        # 查询
        retrieved = run_async(manager.get_item(item.item_id))
        
        assert retrieved is not None, "Item should be retrievable"
        assert retrieved.item_id == item.item_id
        assert retrieved.item_type == "file"
        assert retrieved.path == path
        assert retrieved.reason == reason
    
    @given(
        st.text(
            alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789"),
            min_size=1,
            max_size=50,
        ),
        st.text(max_size=100),
    )
    @settings(max_examples=100)
    def test_add_directory_then_query_returns_same_item(
        self,
        dirname: str,
        reason: str,
    ):
        """添加目录后查询应返回相同的条目
        
        **Validates: Requirements 12.7**
        """
        manager = WhitelistManager()
        path = f"/media/{dirname}"
        
        # 添加目录
        item = run_async(manager.add_directory(path=path, reason=reason))
        
        # 查询
        retrieved = run_async(manager.get_item(item.item_id))
        
        assert retrieved is not None, "Item should be retrievable"
        assert retrieved.item_id == item.item_id
        assert retrieved.item_type == "directory"
        # 目录路径会被标准化（添加尾部 /）
        assert retrieved.path == path.rstrip("/") + "/"
        assert retrieved.reason == reason
    
    @given(st.lists(whitelist_item_strategy(), min_size=1, max_size=10))
    @settings(max_examples=50)
    def test_whitelist_data_serialization_roundtrip(
        self,
        items: List[WhitelistItem],
    ):
        """WhitelistData 序列化后反序列化应等价
        
        **Validates: Requirements 12.7**
        """
        data = WhitelistData(items=items)
        
        # 序列化
        json_str = data.to_json()
        
        # 反序列化
        restored = WhitelistData.from_json(json_str)
        
        # 验证
        assert len(restored.items) == len(data.items)
        for orig, rest in zip(data.items, restored.items):
            assert orig.item_id == rest.item_id
            assert orig.item_type == rest.item_type
            assert orig.path == rest.path
            assert orig.reason == rest.reason
    
    @given(st.text(
        alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789"),
        min_size=1,
        max_size=50,
    ))
    @settings(max_examples=50)
    def test_remove_item_then_query_returns_none(self, filename: str):
        """移除条目后查询应返回 None
        
        **Validates: Requirements 12.7**
        """
        manager = WhitelistManager()
        path = f"/media/{filename}.mkv"
        
        # 添加文件
        item = run_async(manager.add_file(
            file_id=str(uuid.uuid4()),
            path=path,
            reason="test",
        ))
        
        # 移除
        result = run_async(manager.remove(item.item_id))
        assert result, "Remove should succeed"
        
        # 查询
        retrieved = run_async(manager.get_item(item.item_id))
        assert retrieved is None, "Item should not be retrievable after removal"
    
    @given(st.text(
        alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789"),
        min_size=1,
        max_size=50,
    ))
    @settings(max_examples=50)
    def test_list_all_contains_added_items(self, filename: str):
        """list_all 应包含所有添加的条目
        
        **Validates: Requirements 12.7**
        """
        manager = WhitelistManager()
        
        # 添加文件
        file_path = f"/media/{filename}.mkv"
        file_item = run_async(manager.add_file(
            file_id=str(uuid.uuid4()),
            path=file_path,
            reason="test file",
        ))
        
        # 添加目录
        dir_path = f"/media/{filename}_dir"
        dir_item = run_async(manager.add_directory(path=dir_path, reason="test dir"))
        
        # 列出所有
        data = run_async(manager.list_all())
        
        # 验证
        item_ids = {item.item_id for item in data.items}
        assert file_item.item_id in item_ids, "File item should be in list"
        assert dir_item.item_id in item_ids, "Directory item should be in list"


# ============================================================================
# Additional Tests
# ============================================================================

class TestWhitelistManagerBasics:
    """白名单管理器基础测试"""
    
    def test_duplicate_file_returns_existing_item(self):
        """重复添加相同文件应返回已存在的条目"""
        manager = WhitelistManager()
        path = "/media/test.mkv"
        
        item1 = run_async(manager.add_file(
            file_id=str(uuid.uuid4()),
            path=path,
            reason="first",
        ))
        
        item2 = run_async(manager.add_file(
            file_id=str(uuid.uuid4()),
            path=path,
            reason="second",
        ))
        
        assert item1.item_id == item2.item_id, "Should return same item"
    
    def test_duplicate_directory_returns_existing_item(self):
        """重复添加相同目录应返回已存在的条目"""
        manager = WhitelistManager()
        path = "/media/test_dir"
        
        item1 = run_async(manager.add_directory(path=path, reason="first"))
        item2 = run_async(manager.add_directory(path=path, reason="second"))
        
        assert item1.item_id == item2.item_id, "Should return same item"
    
    def test_remove_nonexistent_item_returns_false(self):
        """移除不存在的条目应返回 False"""
        manager = WhitelistManager()
        
        result = run_async(manager.remove("nonexistent-id"))
        assert not result, "Remove should return False for nonexistent item"
    
    def test_clear_all_removes_all_items(self):
        """clear_all 应移除所有条目"""
        manager = WhitelistManager()
        
        # 添加一些条目
        run_async(manager.add_file(
            file_id=str(uuid.uuid4()),
            path="/media/file1.mkv",
            reason="test",
        ))
        run_async(manager.add_directory(path="/media/dir1", reason="test"))
        
        # 清空
        count = run_async(manager.clear_all())
        assert count == 2, "Should return count of removed items"
        
        # 验证
        data = run_async(manager.list_all())
        assert len(data.items) == 0, "Should have no items after clear"
    
    def test_get_files_returns_only_files(self):
        """get_files 应只返回文件类型的条目"""
        manager = WhitelistManager()
        
        run_async(manager.add_file(
            file_id=str(uuid.uuid4()),
            path="/media/file.mkv",
            reason="test",
        ))
        run_async(manager.add_directory(path="/media/dir", reason="test"))
        
        files = run_async(manager.get_files())
        assert len(files) == 1
        assert all(item.item_type == "file" for item in files)
    
    def test_get_directories_returns_only_directories(self):
        """get_directories 应只返回目录类型的条目"""
        manager = WhitelistManager()
        
        run_async(manager.add_file(
            file_id=str(uuid.uuid4()),
            path="/media/file.mkv",
            reason="test",
        ))
        run_async(manager.add_directory(path="/media/dir", reason="test"))
        
        dirs = run_async(manager.get_directories())
        assert len(dirs) == 1
        assert all(item.item_type == "directory" for item in dirs)
    
    def test_get_whitelist_manager_singleton(self):
        """全局单例应返回相同实例"""
        manager1 = get_whitelist_manager()
        manager2 = get_whitelist_manager()
        assert manager1 is manager2

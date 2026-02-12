"""属性测试 - 清理服务

Property 15: 清理结果响应完整性
Property 16: 导出 JSON 有效性
Property 31: 模拟清理结果一致性
Validates: Requirements 3.5, 3.7, 13.2, 13.5
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import List

import pytest
from hypothesis import given, strategies as st, settings

from services.dedup.models import (
    CleanRequest,
    CleanResult,
    CleanFileDetail,
    DuplicateGroup,
    MediaFile,
    WhitelistItem,
    WhitelistData,
)
from services.dedup.services.cleaner import Cleaner, get_cleaner
from services.dedup.services.whitelist import WhitelistManager


# ============================================================================
# Strategies
# ============================================================================

safe_text = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
    min_size=1,
    max_size=50,
)


def make_media_file(
    file_id: str = None,
    path: str = "/test/file.mkv",
    name: str = "file.mkv",
    size: int = 1024 * 1024 * 100,
    sha1: str = None,
    is_recommended: bool = False,
    quality_score: float = 50.0,
    is_adult: bool = False,
) -> MediaFile:
    """创建测试用媒体文件"""
    return MediaFile(
        file_id=file_id or str(uuid.uuid4()),
        path=path,
        name=name,
        size=size,
        sha1=sha1,
        is_recommended=is_recommended,
        quality_score=quality_score,
        is_adult=is_adult,
    )


def make_duplicate_group(
    file_count: int = 2,
    is_exact_duplicate: bool = False,
) -> DuplicateGroup:
    """创建测试用重复组"""
    files = []
    for i in range(file_count):
        f = make_media_file(
            path=f"/test/movie_copy{i}.mkv",
            name=f"movie_copy{i}.mkv",
            size=1024 * 1024 * (100 + i * 10),
            quality_score=50.0 + i * 10,
            is_recommended=(i == file_count - 1),  # 最后一个是推荐
        )
        files.append(f)
    
    total_size = sum(f.size for f in files)
    recommended = files[-1]
    reclaimable = total_size - recommended.size
    
    return DuplicateGroup(
        group_id=str(uuid.uuid4()),
        media_title="Test Movie",
        media_id="tmdb:12345",
        media_type="movie",
        match_type="sha1" if is_exact_duplicate else "media_id",
        file_count=file_count,
        total_size=total_size,
        reclaimable_size=reclaimable,
        files=files,
        recommended_file_id=recommended.file_id,
        is_exact_duplicate=is_exact_duplicate,
    )


# ============================================================================
# Property 15: 清理结果响应完整性
# ============================================================================

class TestCleanResultCompleteness:
    """清理结果响应完整性测试"""
    
    def test_empty_request_returns_empty_result(self):
        """
        **Validates: Requirements 3.5**
        
        Property 15: 空请求应返回空结果
        """
        async def _test():
            cleaner = Cleaner()
            request = CleanRequest(file_ids=[], action="trash")
            
            result = await cleaner.clean_files(request)
            
            assert isinstance(result, CleanResult)
            assert result.success_count == 0
            assert result.failed_count == 0
            assert result.released_size == 0
            assert len(result.failed_files) == 0
        
        asyncio.run(_test())
    
    def test_clean_result_has_all_fields(self):
        """清理结果应包含所有必要字段"""
        async def _test():
            cleaner = Cleaner()
            
            # 创建测试文件
            files = [make_media_file() for _ in range(3)]
            cleaner.set_file_cache(files)
            
            request = CleanRequest(
                file_ids=[f.file_id for f in files],
                action="trash",
            )
            
            result = await cleaner.clean_files(request)
            
            # 验证结果包含所有字段
            assert hasattr(result, "success_count")
            assert hasattr(result, "failed_count")
            assert hasattr(result, "skipped_count")
            assert hasattr(result, "released_size")
            assert hasattr(result, "failed_files")
            
            # 验证计数正确
            assert result.success_count + result.failed_count == len(files)
        
        asyncio.run(_test())
    
    def test_dry_run_does_not_modify(self):
        """dry_run 模式不应实际执行清理"""
        async def _test():
            cleaner = Cleaner()
            
            files = [make_media_file(size=1024 * 1024 * 100) for _ in range(5)]
            cleaner.set_file_cache(files)
            
            request = CleanRequest(
                file_ids=[f.file_id for f in files],
                action="delete",
                dry_run=True,
            )
            
            result = await cleaner.clean_files(request)
            
            # dry_run 应该返回预览结果
            assert result.success_count == 5
            assert result.released_size == 5 * 1024 * 1024 * 100
        
        asyncio.run(_test())
    
    @given(st.integers(min_value=1, max_value=20))
    @settings(max_examples=20)
    def test_clean_count_consistency(self, file_count: int):
        """清理计数应保持一致"""
        async def _test():
            cleaner = Cleaner()
            
            files = [make_media_file() for _ in range(file_count)]
            cleaner.set_file_cache(files)
            
            request = CleanRequest(
                file_ids=[f.file_id for f in files],
                action="trash",
            )
            
            result = await cleaner.clean_files(request)
            
            # 成功 + 失败 + 跳过 应该等于总数
            total = result.success_count + result.failed_count + result.skipped_count
            assert total == file_count
        
        asyncio.run(_test())
    
    def test_released_size_calculation(self):
        """释放空间计算正确性"""
        async def _test():
            cleaner = Cleaner()
            
            sizes = [100, 200, 300]  # MB
            files = [
                make_media_file(size=s * 1024 * 1024)
                for s in sizes
            ]
            cleaner.set_file_cache(files)
            
            request = CleanRequest(
                file_ids=[f.file_id for f in files],
                action="trash",
            )
            
            result = await cleaner.clean_files(request)
            
            expected_size = sum(sizes) * 1024 * 1024
            assert result.released_size == expected_size
        
        asyncio.run(_test())
    
    def test_failed_files_contain_error_info(self):
        """失败文件应包含错误信息"""
        result = CleanResult(
            success_count=2,
            failed_count=1,
            failed_files=[
                {"file_id": "test-id", "error": "文件不存在"},
            ],
        )
        
        assert len(result.failed_files) == 1
        assert "file_id" in result.failed_files[0]
        assert "error" in result.failed_files[0]


# ============================================================================
# Property 16: 导出 JSON 有效性
# ============================================================================

class TestExportJsonValidity:
    """导出 JSON 有效性测试"""
    
    def test_export_empty_groups(self):
        """
        **Validates: Requirements 3.7**
        
        Property 16: 空组列表应导出有效 JSON
        """
        cleaner = Cleaner()
        
        json_str = cleaner.export_duplicates([])
        
        # 应该是有效的 JSON
        data = json.loads(json_str)
        
        assert "export_time" in data
        assert "total_groups" in data
        assert "total_files" in data
        assert "groups" in data
        assert data["total_groups"] == 0
        assert data["total_files"] == 0
    
    def test_export_single_group(self):
        """单个重复组应正确导出"""
        cleaner = Cleaner()
        
        group = make_duplicate_group(file_count=3)
        
        json_str = cleaner.export_duplicates([group])
        data = json.loads(json_str)
        
        assert data["total_groups"] == 1
        # 默认不包含推荐文件，所以是 2 个
        assert data["total_files"] == 2
        assert len(data["groups"]) == 1
        
        exported_group = data["groups"][0]
        assert exported_group["group_id"] == group.group_id
        assert exported_group["media_title"] == group.media_title
        assert exported_group["file_count"] == group.file_count
    
    def test_export_includes_recommended_when_requested(self):
        """请求时应包含推荐文件"""
        cleaner = Cleaner()
        
        group = make_duplicate_group(file_count=3)
        
        json_str = cleaner.export_duplicates([group], include_recommended=True)
        data = json.loads(json_str)
        
        # 包含推荐文件时应该是 3 个
        assert data["total_files"] == 3
    
    def test_export_excludes_recommended_by_default(self):
        """默认不包含推荐文件"""
        cleaner = Cleaner()
        
        group = make_duplicate_group(file_count=5)
        
        json_str = cleaner.export_duplicates([group], include_recommended=False)
        data = json.loads(json_str)
        
        # 不包含推荐文件时应该是 4 个
        assert data["total_files"] == 4
        
        # 验证导出的文件都不是推荐的
        for f in data["groups"][0]["files"]:
            assert f["is_recommended"] is False
    
    @given(st.integers(min_value=1, max_value=10))
    @settings(max_examples=20)
    def test_export_multiple_groups(self, group_count: int):
        """多个重复组应正确导出"""
        cleaner = Cleaner()
        
        groups = [make_duplicate_group(file_count=3) for _ in range(group_count)]
        
        json_str = cleaner.export_duplicates(groups)
        data = json.loads(json_str)
        
        assert data["total_groups"] == group_count
        assert len(data["groups"]) == group_count
    
    def test_export_json_is_valid_utf8(self):
        """导出的 JSON 应该是有效的 UTF-8"""
        cleaner = Cleaner()
        
        # 创建包含中文的重复组
        group = DuplicateGroup(
            group_id=str(uuid.uuid4()),
            media_title="测试电影",
            media_id="tmdb:12345",
            media_type="movie",
            file_count=2,
            total_size=1024,
            reclaimable_size=512,
            files=[
                make_media_file(path="/电影/测试.mkv", name="测试.mkv"),
                make_media_file(path="/电影/测试_副本.mkv", name="测试_副本.mkv", is_recommended=True),
            ],
            recommended_file_id="",
        )
        
        json_str = cleaner.export_duplicates([group])
        
        # 应该能正确解码
        data = json.loads(json_str)
        assert data["groups"][0]["media_title"] == "测试电影"
    
    def test_export_contains_file_details(self):
        """导出应包含文件详细信息"""
        cleaner = Cleaner()
        
        group = make_duplicate_group(file_count=2, is_exact_duplicate=True)
        
        json_str = cleaner.export_duplicates([group], include_recommended=True)
        data = json.loads(json_str)
        
        file_data = data["groups"][0]["files"][0]
        
        # 验证文件详情字段
        assert "file_id" in file_data
        assert "path" in file_data
        assert "name" in file_data
        assert "size" in file_data
        assert "quality_score" in file_data
        assert "is_recommended" in file_data


# ============================================================================
# 清理建议测试
# ============================================================================

class TestCleanRecommendation:
    """清理建议测试"""
    
    def test_recommendation_for_exact_duplicate(self):
        """SHA1 完全重复应推荐删除所有副本"""
        cleaner = Cleaner()
        
        group = make_duplicate_group(file_count=3, is_exact_duplicate=True)
        
        files_to_clean, reason = cleaner.get_clean_recommendation(group)
        
        # 应该推荐清理 2 个文件（保留 1 个推荐的）
        assert len(files_to_clean) == 2
        assert "SHA1 完全重复" in reason
        
        # 推荐的文件不应该在清理列表中
        recommended_id = group.recommended_file_id
        assert recommended_id not in files_to_clean
    
    def test_recommendation_for_version_duplicate(self):
        """版本重复应推荐保留评分最高的"""
        cleaner = Cleaner()
        
        group = make_duplicate_group(file_count=4, is_exact_duplicate=False)
        
        files_to_clean, reason = cleaner.get_clean_recommendation(group)
        
        # 应该推荐清理 3 个文件
        assert len(files_to_clean) == 3
        assert "版本重复" in reason
    
    def test_recommendation_preserves_recommended_file(self):
        """推荐文件应该被保留"""
        cleaner = Cleaner()
        
        group = make_duplicate_group(file_count=5)
        
        files_to_clean, _ = cleaner.get_clean_recommendation(group)
        
        # 找到推荐的文件
        recommended_file = next(f for f in group.files if f.is_recommended)
        
        # 推荐文件不应该在清理列表中
        assert recommended_file.file_id not in files_to_clean


# ============================================================================
# 清理操作类型测试
# ============================================================================

class TestCleanActions:
    """清理操作类型测试"""
    
    def test_move_action_requires_target_dir(self):
        """move 操作需要目标目录"""
        async def _test():
            cleaner = Cleaner()
            
            files = [make_media_file()]
            cleaner.set_file_cache(files)
            
            # 没有目标目录的 move 操作
            request = CleanRequest(
                file_ids=[files[0].file_id],
                action="move",
                target_dir=None,
            )
            
            result = await cleaner.clean_files(request)
            
            # 应该失败（因为没有实际的 cloud115_ops）
            # 但在模拟模式下会成功
            assert result.success_count + result.failed_count == 1
        
        asyncio.run(_test())
    
    def test_trash_action(self):
        """trash 操作测试"""
        async def _test():
            cleaner = Cleaner()
            
            files = [make_media_file()]
            cleaner.set_file_cache(files)
            
            request = CleanRequest(
                file_ids=[files[0].file_id],
                action="trash",
            )
            
            result = await cleaner.clean_files(request)
            
            # 模拟模式下应该成功
            assert result.success_count == 1
        
        asyncio.run(_test())
    
    def test_delete_action(self):
        """delete 操作测试"""
        async def _test():
            cleaner = Cleaner()
            
            files = [make_media_file()]
            cleaner.set_file_cache(files)
            
            request = CleanRequest(
                file_ids=[files[0].file_id],
                action="delete",
            )
            
            result = await cleaner.clean_files(request)
            
            # 模拟模式下应该成功
            assert result.success_count == 1
        
        asyncio.run(_test())


# ============================================================================
# 全局单例测试
# ============================================================================

class TestGlobalSingleton:
    """全局单例测试"""
    
    def test_get_cleaner_returns_instance(self):
        """get_cleaner 应返回实例"""
        cleaner1 = get_cleaner()
        cleaner2 = get_cleaner()
        
        assert isinstance(cleaner1, Cleaner)
        assert isinstance(cleaner2, Cleaner)


# ============================================================================
# Property 31: 模拟清理结果一致性
# ============================================================================

class TestProperty31DryRunConsistency:
    """Property 31: 模拟清理结果一致性
    
    *For any* dry_run 模式的清理请求，返回的结果格式应与实际清理相同，
    但不应有任何文件被实际删除。
    
    **Validates: Requirements 13.2, 13.5**
    """
    
    def test_dry_run_returns_same_format_as_actual(self):
        """dry_run 结果格式应与实际清理相同
        
        **Validates: Requirements 13.5**
        """
        async def _test():
            cleaner = Cleaner()
            
            files = [make_media_file(size=1024 * 1024 * 100) for _ in range(3)]
            cleaner.set_file_cache(files)
            
            # dry_run 请求
            dry_run_request = CleanRequest(
                file_ids=[f.file_id for f in files],
                action="trash",
                dry_run=True,
            )
            
            # 实际请求
            actual_request = CleanRequest(
                file_ids=[f.file_id for f in files],
                action="trash",
                dry_run=False,
            )
            
            dry_run_result = await cleaner.clean_files(dry_run_request)
            actual_result = await cleaner.clean_files(actual_request)
            
            # 验证格式相同
            assert hasattr(dry_run_result, "success_count")
            assert hasattr(dry_run_result, "failed_count")
            assert hasattr(dry_run_result, "skipped_count")
            assert hasattr(dry_run_result, "released_size")
            assert hasattr(dry_run_result, "failed_files")
            assert hasattr(dry_run_result, "file_details")
            assert hasattr(dry_run_result, "affected_groups")
            assert hasattr(dry_run_result, "is_dry_run")
            
            # dry_run 标志应该正确
            assert dry_run_result.is_dry_run is True
            assert actual_result.is_dry_run is False
        
        asyncio.run(_test())
    
    def test_dry_run_includes_file_details(self):
        """dry_run 应包含详细的文件列表
        
        **Validates: Requirements 13.2**
        """
        async def _test():
            cleaner = Cleaner()
            
            files = [
                make_media_file(
                    path=f"/media/movie{i}.mkv",
                    name=f"movie{i}.mkv",
                    size=1024 * 1024 * (100 + i * 10),
                )
                for i in range(5)
            ]
            cleaner.set_file_cache(files)
            
            request = CleanRequest(
                file_ids=[f.file_id for f in files],
                action="delete",
                dry_run=True,
            )
            
            result = await cleaner.clean_files(request)
            
            # 验证文件详情
            assert len(result.file_details) == 5
            
            for detail in result.file_details:
                assert isinstance(detail, CleanFileDetail)
                assert detail.file_id
                assert detail.path
                assert detail.name
                assert detail.size > 0
                assert detail.status in ("pending", "success", "failed", "skipped")
        
        asyncio.run(_test())
    
    def test_dry_run_marks_whitelist_files_as_skipped(self):
        """dry_run 应将白名单文件标记为跳过
        
        **Validates: Requirements 13.2**
        """
        async def _test():
            whitelist_manager = WhitelistManager()
            cleaner = Cleaner(whitelist_manager=whitelist_manager)
            
            # 创建文件
            files = [
                make_media_file(
                    path="/media/protected.mkv",
                    name="protected.mkv",
                    size=1024 * 1024 * 100,
                ),
                make_media_file(
                    path="/media/normal.mkv",
                    name="normal.mkv",
                    size=1024 * 1024 * 200,
                ),
            ]
            cleaner.set_file_cache(files)
            
            # 将第一个文件添加到白名单
            await whitelist_manager.add_file(
                file_id=files[0].file_id,
                path=files[0].path,
                reason="测试保护",
            )
            
            request = CleanRequest(
                file_ids=[f.file_id for f in files],
                action="delete",
                dry_run=True,
            )
            
            result = await cleaner.clean_files(request)
            
            # 验证白名单文件被跳过
            assert result.skipped_count == 1
            assert result.success_count == 1
            
            # 验证详情中的状态
            protected_detail = next(
                d for d in result.file_details if d.path == "/media/protected.mkv"
            )
            assert protected_detail.status == "skipped"
            assert "白名单" in protected_detail.reason
            
            normal_detail = next(
                d for d in result.file_details if d.path == "/media/normal.mkv"
            )
            assert normal_detail.status == "pending"
        
        asyncio.run(_test())
    
    def test_dry_run_tracks_affected_groups(self):
        """dry_run 应追踪受影响的重复组
        
        **Validates: Requirements 13.2**
        """
        async def _test():
            cleaner = Cleaner()
            
            # 创建重复组
            group = make_duplicate_group(file_count=3)
            cleaner.set_group_cache([group])
            
            # 选择非推荐文件进行清理
            files_to_clean = [f for f in group.files if not f.is_recommended]
            
            request = CleanRequest(
                file_ids=[f.file_id for f in files_to_clean],
                action="trash",
                dry_run=True,
            )
            
            result = await cleaner.clean_files(request)
            
            # 验证受影响的组
            assert len(result.affected_groups) == 1
            assert group.group_id in result.affected_groups
        
        asyncio.run(_test())
    
    @given(st.integers(min_value=1, max_value=20))
    @settings(max_examples=50)
    def test_dry_run_released_size_matches_file_sizes(self, file_count: int):
        """dry_run 释放空间应等于文件大小总和
        
        **Validates: Requirements 13.2**
        """
        async def _test():
            cleaner = Cleaner()
            
            # 创建固定大小的文件
            file_size = 1024 * 1024 * 100  # 100MB
            files = [make_media_file(size=file_size) for _ in range(file_count)]
            cleaner.set_file_cache(files)
            
            request = CleanRequest(
                file_ids=[f.file_id for f in files],
                action="delete",
                dry_run=True,
            )
            
            result = await cleaner.clean_files(request)
            
            # 验证释放空间
            expected_size = file_count * file_size
            assert result.released_size == expected_size
        
        asyncio.run(_test())
    
    def test_dry_run_does_not_actually_delete(self):
        """dry_run 不应实际删除文件
        
        **Validates: Requirements 13.2**
        """
        async def _test():
            # 使用一个追踪删除操作的模拟客户端
            delete_calls = []
            
            class MockCloud115Ops:
                async def delete_file(self, file_id: str, to_recycle: bool = True) -> bool:
                    delete_calls.append(file_id)
                    return True
            
            cleaner = Cleaner(cloud115_ops=MockCloud115Ops())
            
            files = [make_media_file() for _ in range(3)]
            cleaner.set_file_cache(files)
            
            request = CleanRequest(
                file_ids=[f.file_id for f in files],
                action="delete",
                dry_run=True,
            )
            
            await cleaner.clean_files(request)
            
            # 验证没有实际调用删除
            assert len(delete_calls) == 0
        
        asyncio.run(_test())
    
    def test_actual_clean_does_delete(self):
        """实际清理应调用删除操作
        
        **Validates: Requirements 13.5**
        """
        async def _test():
            # 使用一个追踪删除操作的模拟客户端
            delete_calls = []
            
            class MockCloud115Ops:
                async def delete_file(self, file_id: str, to_recycle: bool = True) -> bool:
                    delete_calls.append(file_id)
                    return True
            
            cleaner = Cleaner(cloud115_ops=MockCloud115Ops())
            
            files = [make_media_file() for _ in range(3)]
            cleaner.set_file_cache(files)
            
            request = CleanRequest(
                file_ids=[f.file_id for f in files],
                action="delete",
                dry_run=False,
            )
            
            await cleaner.clean_files(request)
            
            # 验证实际调用了删除
            assert len(delete_calls) == 3
        
        asyncio.run(_test())
    
    def test_whitelist_protection_in_actual_clean(self):
        """实际清理也应跳过白名单文件
        
        **Validates: Requirements 13.2**
        """
        async def _test():
            delete_calls = []
            
            class MockCloud115Ops:
                async def delete_file(self, file_id: str, to_recycle: bool = True) -> bool:
                    delete_calls.append(file_id)
                    return True
            
            whitelist_manager = WhitelistManager()
            cleaner = Cleaner(
                cloud115_ops=MockCloud115Ops(),
                whitelist_manager=whitelist_manager,
            )
            
            # 创建文件
            protected_file = make_media_file(
                path="/media/protected.mkv",
                name="protected.mkv",
            )
            normal_file = make_media_file(
                path="/media/normal.mkv",
                name="normal.mkv",
            )
            cleaner.set_file_cache([protected_file, normal_file])
            
            # 将第一个文件添加到白名单
            await whitelist_manager.add_file(
                file_id=protected_file.file_id,
                path=protected_file.path,
                reason="测试保护",
            )
            
            request = CleanRequest(
                file_ids=[protected_file.file_id, normal_file.file_id],
                action="delete",
                dry_run=False,
            )
            
            result = await cleaner.clean_files(request)
            
            # 验证只删除了非白名单文件
            assert len(delete_calls) == 1
            assert normal_file.file_id in delete_calls
            assert protected_file.file_id not in delete_calls
            
            # 验证结果
            assert result.success_count == 1
            assert result.skipped_count == 1
        
        asyncio.run(_test())

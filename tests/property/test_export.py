"""导出格式属性测试

Property 55: CSV 导出编码正确性
Validates: Requirements 26.4
"""

from __future__ import annotations

import csv
import io
import json
from typing import List

import pytest
from hypothesis import given, strategies as st, settings, assume, HealthCheck

from services.dedup.models import DuplicateGroup, MediaFile, ScoreBreakdown
from services.dedup.utils.export import (
    ExportHelper,
    export_to_json,
    export_to_csv,
    UTF8_BOM,
)


# =============================================================================
# Strategies
# =============================================================================

@st.composite
def media_file_strategy(draw):
    """生成媒体文件"""
    file_id = draw(st.text(
        alphabet=st.characters(whitelist_categories=("L", "N")),
        min_size=1,
        max_size=20,
    ))
    path = draw(st.text(
        alphabet=st.characters(whitelist_categories=("L", "N", "P")),
        min_size=1,
        max_size=100,
    ))
    name = draw(st.text(
        alphabet=st.characters(whitelist_categories=("L", "N", "P")),
        min_size=1,
        max_size=50,
    ))
    size = draw(st.integers(min_value=0, max_value=10**12))
    sha1 = draw(st.text(
        alphabet="0123456789abcdef",
        min_size=40,
        max_size=40,
    ))
    resolution = draw(st.sampled_from(["4K", "1080p", "720p", "480p", None]))
    codec = draw(st.sampled_from(["HEVC", "AVC", "AV1", None]))
    source = draw(st.sampled_from(["REMUX", "BluRay", "WEB-DL", None]))
    quality_score = draw(st.floats(min_value=0.0, max_value=100.0, allow_nan=False))
    is_recommended = draw(st.booleans())
    is_adult = draw(st.booleans())
    
    return MediaFile(
        file_id=file_id,
        path=path,
        name=name,
        size=size,
        sha1=sha1,
        resolution=resolution,
        codec=codec,
        source=source,
        quality_score=round(quality_score, 2),
        is_recommended=is_recommended,
        is_adult=is_adult,
    )


@st.composite
def duplicate_group_strategy(draw):
    """生成重复组"""
    group_id = draw(st.text(
        alphabet=st.characters(whitelist_categories=("L", "N")),
        min_size=1,
        max_size=20,
    ))
    media_title = draw(st.text(
        alphabet=st.characters(whitelist_categories=("L", "N", "P", "Z")),
        min_size=1,
        max_size=50,
    ))
    media_id = draw(st.text(
        alphabet=st.characters(whitelist_categories=("L", "N")),
        min_size=1,
        max_size=20,
    ))
    media_type = draw(st.sampled_from(["movie", "series", "adult"]))
    match_type = draw(st.sampled_from(["sha1", "media_id", "similarity"]))
    
    # 生成文件列表
    files = draw(st.lists(media_file_strategy(), min_size=2, max_size=5))
    
    # 确保至少有一个推荐文件
    if files and not any(f.is_recommended for f in files):
        files[0] = MediaFile(
            file_id=files[0].file_id,
            path=files[0].path,
            name=files[0].name,
            size=files[0].size,
            sha1=files[0].sha1,
            resolution=files[0].resolution,
            codec=files[0].codec,
            source=files[0].source,
            quality_score=files[0].quality_score,
            is_recommended=True,
            is_adult=files[0].is_adult,
        )
    
    total_size = sum(f.size for f in files)
    reclaimable_size = sum(f.size for f in files if not f.is_recommended)
    recommended_file_id = next((f.file_id for f in files if f.is_recommended), None)
    
    return DuplicateGroup(
        group_id=group_id,
        media_title=media_title,
        media_id=media_id,
        media_type=media_type,
        match_type=match_type,
        files=files,
        file_count=len(files),
        total_size=total_size,
        reclaimable_size=reclaimable_size,
        recommended_file_id=recommended_file_id,
        is_exact_duplicate=match_type == "sha1",
    )


# =============================================================================
# Property 55: CSV 导出编码正确性
# =============================================================================

class TestCSVExportEncodingCorrectness:
    """Property 55: CSV 导出编码正确性
    
    For any CSV 导出，应使用 UTF-8 with BOM 编码。
    
    **Validates: Requirements 26.4**
    """
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
    def test_csv_has_utf8_bom(self, groups: List[DuplicateGroup]):
        """CSV 导出应包含 UTF-8 BOM
        
        **Validates: Requirements 26.4**
        """
        csv_content = export_to_csv(groups, with_bom=True)
        
        # 验证以 BOM 开头
        assert csv_content.startswith(UTF8_BOM)
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
    def test_csv_without_bom_option(self, groups: List[DuplicateGroup]):
        """CSV 导出可选择不包含 BOM
        
        **Validates: Requirements 26.4**
        """
        csv_content = export_to_csv(groups, with_bom=False)
        
        # 验证不以 BOM 开头
        assert not csv_content.startswith(UTF8_BOM)
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
    def test_csv_is_valid_utf8(self, groups: List[DuplicateGroup]):
        """CSV 导出应为有效的 UTF-8 编码
        
        **Validates: Requirements 26.4**
        """
        csv_content = export_to_csv(groups, with_bom=True)
        
        # 验证可以编码为 UTF-8 字节
        csv_bytes = csv_content.encode("utf-8")
        assert isinstance(csv_bytes, bytes)
        
        # 验证可以解码回字符串
        decoded = csv_bytes.decode("utf-8")
        assert decoded == csv_content
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
    def test_csv_can_be_parsed(self, groups: List[DuplicateGroup]):
        """CSV 导出应可被正确解析
        
        **Validates: Requirements 26.4**
        """
        csv_content = export_to_csv(groups, with_bom=True)
        
        # 去除 BOM 后解析
        content_without_bom = csv_content.lstrip(UTF8_BOM)
        
        reader = csv.reader(io.StringIO(content_without_bom))
        rows = list(reader)
        
        # 验证至少有表头行
        assert len(rows) >= 1
        
        # 验证表头不为空
        headers = rows[0]
        assert len(headers) > 0


class TestCSVExportContent:
    """CSV 导出内容测试
    
    **Validates: Requirements 26.1, 26.2**
    """
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
    def test_csv_has_headers(self, groups: List[DuplicateGroup]):
        """CSV 导出应包含表头
        
        **Validates: Requirements 26.1**
        """
        csv_content = export_to_csv(groups, with_bom=False)
        
        reader = csv.reader(io.StringIO(csv_content))
        rows = list(reader)
        
        # 验证有表头
        assert len(rows) >= 1
        headers = rows[0]
        assert len(headers) > 0
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
    def test_csv_chinese_headers(self, groups: List[DuplicateGroup]):
        """CSV 导出可使用中文表头
        
        **Validates: Requirements 26.1**
        """
        csv_content = export_to_csv(
            groups,
            with_bom=False,
            use_chinese_headers=True,
        )
        
        reader = csv.reader(io.StringIO(csv_content))
        rows = list(reader)
        headers = rows[0]
        
        # 验证包含中文表头
        chinese_headers = ["重复组ID", "媒体标题", "文件路径", "文件名"]
        has_chinese = any(h in headers for h in chinese_headers)
        assert has_chinese
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
    def test_csv_english_headers(self, groups: List[DuplicateGroup]):
        """CSV 导出可使用英文表头
        
        **Validates: Requirements 26.1**
        """
        csv_content = export_to_csv(
            groups,
            with_bom=False,
            use_chinese_headers=False,
        )
        
        reader = csv.reader(io.StringIO(csv_content))
        rows = list(reader)
        headers = rows[0]
        
        # 验证包含英文表头
        english_headers = ["group_id", "media_title", "path", "name"]
        has_english = any(h in headers for h in english_headers)
        assert has_english
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50)
    def test_csv_excludes_recommended_by_default(self, groups: List[DuplicateGroup]):
        """CSV 导出默认不包含推荐文件
        
        **Validates: Requirements 26.2**
        """
        csv_content = export_to_csv(
            groups,
            with_bom=False,
            include_recommended=False,
        )
        
        reader = csv.reader(io.StringIO(csv_content))
        rows = list(reader)
        
        # 计算非推荐文件数量
        non_recommended_count = sum(
            1 for g in groups for f in g.files if not f.is_recommended
        )
        
        # 数据行数应等于非推荐文件数量（不含表头）
        data_rows = len(rows) - 1
        assert data_rows == non_recommended_count
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50)
    def test_csv_includes_recommended_when_requested(self, groups: List[DuplicateGroup]):
        """CSV 导出可包含推荐文件
        
        **Validates: Requirements 26.2**
        """
        csv_content = export_to_csv(
            groups,
            with_bom=False,
            include_recommended=True,
        )
        
        reader = csv.reader(io.StringIO(csv_content))
        rows = list(reader)
        
        # 计算所有文件数量
        total_files = sum(len(g.files) for g in groups)
        
        # 数据行数应等于所有文件数量（不含表头）
        data_rows = len(rows) - 1
        assert data_rows == total_files


class TestJSONExport:
    """JSON 导出测试
    
    **Validates: Requirements 26.1**
    """
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
    def test_json_is_valid(self, groups: List[DuplicateGroup]):
        """JSON 导出应为有效的 JSON
        
        **Validates: Requirements 26.1**
        """
        json_content = export_to_json(groups)
        
        # 验证可以解析
        data = json.loads(json_content)
        assert isinstance(data, dict)
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
    def test_json_has_required_fields(self, groups: List[DuplicateGroup]):
        """JSON 导出应包含必需字段
        
        **Validates: Requirements 26.1**
        """
        json_content = export_to_json(groups)
        data = json.loads(json_content)
        
        # 验证必需字段
        assert "export_time" in data
        assert "total_groups" in data
        assert "total_files" in data
        assert "total_reclaimable_size" in data
        assert "groups" in data
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=3))
    @settings(max_examples=50, suppress_health_check=[HealthCheck.too_slow])
    def test_json_group_count_matches(self, groups: List[DuplicateGroup]):
        """JSON 导出组数量应匹配
        
        **Validates: Requirements 26.1**
        """
        json_content = export_to_json(groups)
        data = json.loads(json_content)
        
        assert data["total_groups"] == len(groups)
        assert len(data["groups"]) == len(groups)


class TestExportHelper:
    """ExportHelper 类测试"""
    
    def test_default_fields(self):
        """默认字段列表"""
        helper = ExportHelper()
        assert len(helper._fields) > 0
        assert "file_id" in helper._fields
        assert "path" in helper._fields
        assert "name" in helper._fields
    
    def test_custom_fields(self):
        """自定义字段列表"""
        custom_fields = ["file_id", "name", "size"]
        helper = ExportHelper(fields=custom_fields)
        assert helper._fields == custom_fields
    
    @given(groups=st.lists(duplicate_group_strategy(), min_size=1, max_size=2))
    @settings(max_examples=30, suppress_health_check=[HealthCheck.too_slow])
    def test_export_bytes(self, groups: List[DuplicateGroup]):
        """导出为字节"""
        helper = ExportHelper()
        csv_bytes = helper.export_csv_bytes(groups, with_bom=True)
        
        assert isinstance(csv_bytes, bytes)
        
        # 验证 BOM 字节
        assert csv_bytes.startswith(b"\xef\xbb\xbf")


class TestExportEdgeCases:
    """导出边界情况测试"""
    
    def test_empty_groups_json(self):
        """空组列表 JSON 导出"""
        json_content = export_to_json([])
        data = json.loads(json_content)
        
        assert data["total_groups"] == 0
        assert data["total_files"] == 0
        assert data["groups"] == []
    
    def test_empty_groups_csv(self):
        """空组列表 CSV 导出"""
        csv_content = export_to_csv([], with_bom=False)
        
        reader = csv.reader(io.StringIO(csv_content))
        rows = list(reader)
        
        # 应只有表头行
        assert len(rows) == 1
    
    def test_chinese_content_in_csv(self):
        """CSV 中的中文内容"""
        file = MediaFile(
            file_id="test1",
            path="/电影/测试电影.mkv",
            name="测试电影.mkv",
            size=1000,
            sha1="a" * 40,
            quality_score=80.0,
            is_recommended=False,
            is_adult=False,
        )
        
        group = DuplicateGroup(
            group_id="g1",
            media_title="测试电影",
            media_id="tmdb:12345",
            media_type="movie",
            match_type="media_id",
            files=[file],
            file_count=1,
            total_size=1000,
            reclaimable_size=1000,
        )
        
        csv_content = export_to_csv([group], with_bom=True)
        
        # 验证中文内容存在
        assert "测试电影" in csv_content
        assert "电影" in csv_content

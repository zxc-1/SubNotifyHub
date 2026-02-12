"""导出工具

支持 JSON 和 CSV 格式导出重复文件列表。
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..models import DuplicateGroup, MediaFile


# UTF-8 BOM 字节
UTF8_BOM = "\ufeff"


class ExportHelper:
    """导出工具类
    
    功能：
    - JSON 格式导出
    - CSV 格式导出（UTF-8 with BOM）
    - 字段选择功能
    """
    
    # 默认导出字段
    DEFAULT_FIELDS = [
        "group_id",
        "media_title",
        "media_id",
        "media_type",
        "match_type",
        "file_id",
        "path",
        "name",
        "size",
        "sha1",
        "resolution",
        "codec",
        "source",
        "quality_score",
        "is_recommended",
        "is_adult",
    ]
    
    # 字段中文名映射
    FIELD_NAMES = {
        "group_id": "重复组ID",
        "media_title": "媒体标题",
        "media_id": "媒体ID",
        "media_type": "媒体类型",
        "match_type": "匹配类型",
        "is_exact_duplicate": "完全重复",
        "file_id": "文件ID",
        "path": "文件路径",
        "name": "文件名",
        "size": "文件大小",
        "sha1": "SHA1",
        "resolution": "分辨率",
        "codec": "编码",
        "source": "来源",
        "quality_score": "质量评分",
        "is_recommended": "推荐保留",
        "is_adult": "成人内容",
        "subtitle_type": "字幕类型",
        "mosaic_status": "马赛克状态",
        "studio": "片商",
        "hdr_type": "HDR类型",
        "audio_format": "音频格式",
        "release_group": "发布组",
    }
    
    def __init__(
        self,
        fields: Optional[List[str]] = None,
        include_recommended: bool = False,
        use_chinese_headers: bool = True,
    ) -> None:
        """初始化导出工具
        
        Args:
            fields: 要导出的字段列表，None 表示使用默认字段
            include_recommended: 是否包含推荐保留的文件
            use_chinese_headers: CSV 是否使用中文表头
        """
        self._fields = fields or self.DEFAULT_FIELDS
        self._include_recommended = include_recommended
        self._use_chinese_headers = use_chinese_headers
    
    def export_json(
        self,
        groups: List[DuplicateGroup],
        indent: int = 2,
    ) -> str:
        """导出为 JSON 格式
        
        Args:
            groups: 重复组列表
            indent: JSON 缩进
            
        Returns:
            JSON 字符串
        """
        export_data = self._build_export_data(groups)
        return json.dumps(export_data, ensure_ascii=False, indent=indent)
    
    def export_csv(
        self,
        groups: List[DuplicateGroup],
        with_bom: bool = True,
    ) -> str:
        """导出为 CSV 格式（UTF-8 with BOM）
        
        Args:
            groups: 重复组列表
            with_bom: 是否添加 UTF-8 BOM（Excel 兼容）
            
        Returns:
            CSV 字符串
        """
        rows = self._build_csv_rows(groups)
        
        output = io.StringIO()
        
        # 添加 BOM
        if with_bom:
            output.write(UTF8_BOM)
        
        # 写入 CSV
        writer = csv.writer(output, quoting=csv.QUOTE_MINIMAL)
        
        # 写入表头
        headers = self._get_csv_headers()
        writer.writerow(headers)
        
        # 写入数据行
        for row in rows:
            writer.writerow(row)
        
        return output.getvalue()
    
    def export_csv_bytes(
        self,
        groups: List[DuplicateGroup],
        with_bom: bool = True,
    ) -> bytes:
        """导出为 CSV 字节（用于文件下载）
        
        Args:
            groups: 重复组列表
            with_bom: 是否添加 UTF-8 BOM
            
        Returns:
            UTF-8 编码的字节
        """
        csv_str = self.export_csv(groups, with_bom=with_bom)
        return csv_str.encode("utf-8")
    
    def _build_export_data(self, groups: List[DuplicateGroup]) -> Dict[str, Any]:
        """构建导出数据结构
        
        Args:
            groups: 重复组列表
            
        Returns:
            导出数据字典
        """
        export_data = {
            "export_time": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "total_groups": len(groups),
            "total_files": 0,
            "total_reclaimable_size": 0,
            "groups": [],
        }
        
        for group in groups:
            group_data = {
                "group_id": group.group_id,
                "media_title": group.media_title,
                "media_id": group.media_id,
                "media_type": group.media_type,
                "match_type": group.match_type,
                "is_exact_duplicate": group.is_exact_duplicate,
                "file_count": group.file_count,
                "total_size": group.total_size,
                "reclaimable_size": group.reclaimable_size,
                "recommended_file_id": group.recommended_file_id,
                "files": [],
            }
            
            for f in group.files:
                # 跳过推荐保留的文件（除非明确要求包含）
                if not self._include_recommended and f.is_recommended:
                    continue
                
                file_data = self._build_file_data(f)
                group_data["files"].append(file_data)
                export_data["total_files"] += 1
            
            export_data["total_reclaimable_size"] += group.reclaimable_size
            export_data["groups"].append(group_data)
        
        return export_data
    
    def _build_file_data(self, f: MediaFile) -> Dict[str, Any]:
        """构建文件数据
        
        Args:
            f: 媒体文件
            
        Returns:
            文件数据字典
        """
        return {
            "file_id": f.file_id,
            "path": f.path,
            "name": f.name,
            "size": f.size,
            "sha1": f.sha1,
            "resolution": f.resolution,
            "codec": f.codec,
            "source": f.source,
            "quality_score": f.quality_score,
            "is_recommended": f.is_recommended,
            "is_adult": f.is_adult,
            "subtitle_type": getattr(f, "subtitle_type", None),
            "mosaic_status": getattr(f, "mosaic_status", None),
            "studio": getattr(f, "studio", None),
            "hdr_type": getattr(f, "hdr_type", None),
            "audio_format": getattr(f, "audio_format", None),
            "release_group": getattr(f, "release_group", None),
        }
    
    def _build_csv_rows(self, groups: List[DuplicateGroup]) -> List[List[Any]]:
        """构建 CSV 数据行
        
        Args:
            groups: 重复组列表
            
        Returns:
            数据行列表
        """
        rows = []
        
        for group in groups:
            for f in group.files:
                # 跳过推荐保留的文件（除非明确要求包含）
                if not self._include_recommended and f.is_recommended:
                    continue
                
                row = []
                for field in self._fields:
                    value = self._get_field_value(group, f, field)
                    row.append(value)
                
                rows.append(row)
        
        return rows
    
    def _get_field_value(
        self,
        group: DuplicateGroup,
        file: MediaFile,
        field: str,
    ) -> Any:
        """获取字段值
        
        Args:
            group: 重复组
            file: 媒体文件
            field: 字段名
            
        Returns:
            字段值
        """
        # 组级字段
        group_fields = {
            "group_id": group.group_id,
            "media_title": group.media_title,
            "media_id": group.media_id,
            "media_type": group.media_type,
            "match_type": group.match_type,
            "is_exact_duplicate": group.is_exact_duplicate,
        }
        
        if field in group_fields:
            return group_fields[field]
        
        # 文件级字段
        return getattr(file, field, "")
    
    def _get_csv_headers(self) -> List[str]:
        """获取 CSV 表头
        
        Returns:
            表头列表
        """
        if self._use_chinese_headers:
            return [self.FIELD_NAMES.get(f, f) for f in self._fields]
        return self._fields


# 便捷函数

def export_to_json(
    groups: List[DuplicateGroup],
    include_recommended: bool = False,
    indent: int = 2,
) -> str:
    """导出为 JSON 格式
    
    Args:
        groups: 重复组列表
        include_recommended: 是否包含推荐保留的文件
        indent: JSON 缩进
        
    Returns:
        JSON 字符串
    """
    helper = ExportHelper(include_recommended=include_recommended)
    return helper.export_json(groups, indent=indent)


def export_to_csv(
    groups: List[DuplicateGroup],
    include_recommended: bool = False,
    with_bom: bool = True,
    fields: Optional[List[str]] = None,
    use_chinese_headers: bool = True,
) -> str:
    """导出为 CSV 格式
    
    Args:
        groups: 重复组列表
        include_recommended: 是否包含推荐保留的文件
        with_bom: 是否添加 UTF-8 BOM
        fields: 要导出的字段列表
        use_chinese_headers: 是否使用中文表头
        
    Returns:
        CSV 字符串
    """
    helper = ExportHelper(
        fields=fields,
        include_recommended=include_recommended,
        use_chinese_headers=use_chinese_headers,
    )
    return helper.export_csv(groups, with_bom=with_bom)


# 全局单例
_export_helper: Optional[ExportHelper] = None


def get_export_helper() -> ExportHelper:
    """获取全局导出工具实例"""
    global _export_helper
    if _export_helper is None:
        _export_helper = ExportHelper()
    return _export_helper

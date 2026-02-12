"""质量评分器 - 媒体文件质量评分

根据分辨率、编码、来源、字幕等属性计算文件质量分数。
支持正常影视和成人影视两种评分策略，权重可配置。
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from core.exceptions.base import ValidationError

from ..models import (
    MediaFile,
    DuplicateGroup,
    ScoreBreakdown,
    ScoringConfig,
    NormalScoringWeights,
    AdultScoringWeights,
)


# ============================================================================
# 评分映射表
# ============================================================================

# 分辨率评分比例 (满分时的得分比例)
RESOLUTION_RATIOS = {
    "4K": 1.0,
    "2160p": 1.0,
    "1080p": 0.73,  # 22/30
    "720p": 0.4,    # 12/30
    "480p": 0.17,   # 5/30
    "SD": 0.1,
}

# 编码评分比例
CODEC_RATIOS = {
    "AV1": 1.0,
    "HEVC": 0.9,    # 18/20
    "H265": 0.9,
    "x265": 0.9,
    "AVC": 0.6,     # 12/20
    "H264": 0.6,
    "x264": 0.6,
    "VP9": 0.5,
}

# 来源评分比例
SOURCE_RATIOS = {
    "REMUX": 1.0,
    "BDREMUX": 1.0,
    "BluRay": 0.8,   # 16/20
    "Blu-ray": 0.8,
    "WEB-DL": 0.7,   # 14/20
    "WEBDL": 0.7,
    "WEBRip": 0.5,
    "HDTV": 0.4,
    "DVDRip": 0.3,
    "DVDR": 0.3,
    "CAM": 0.1,
    "TS": 0.15,
}

# HDR 评分比例
HDR_RATIOS = {
    "DolbyVision": 1.0,
    "Dolby Vision": 1.0,
    "DV": 1.0,
    "HDR10+": 0.9,
    "HDR10Plus": 0.9,
    "HDR10": 0.8,
    "HDR": 0.7,
    "SDR": 0.0,
}

# 音轨评分比例
AUDIO_RATIOS = {
    "TrueHD.Atmos": 1.0,
    "TrueHD Atmos": 1.0,
    "Atmos": 0.95,
    "DTS-HD.MA": 0.9,
    "DTS-HD MA": 0.9,
    "DTS-X": 0.9,
    "TrueHD": 0.85,
    "DTS-HD": 0.8,
    "FLAC": 0.7,
    "DTS": 0.6,
    "AC3": 0.5,
    "EAC3": 0.55,
    "AAC": 0.4,
}

# 成人内容 - 字幕评分比例
SUBTITLE_RATIOS = {
    "中字内嵌": 1.0,
    "中字外挂": 0.88,  # 22/25
    "中字": 0.8,       # 20/25
    "无字幕": 0.0,
}

# 成人内容 - 马赛克评分比例
MOSAIC_RATIOS = {
    "无码": 1.0,
    "破解": 0.9,
    "流出": 0.9,
    "薄码": 0.5,
    "有码": 0.0,
}

# 成人内容 - 片商评分比例
STUDIO_RATIOS = {
    "S1": 1.0,
    "MOODYZ": 0.9,
    "Prestige": 0.85,
    "IDEA POCKET": 0.85,
    "SOD": 0.8,
    "PREMIUM": 0.75,
    "Attackers": 0.7,
    "MADONNA": 0.7,
    "FC2": 0.3,
}

# 成人内容 - 特殊标签评分
SPECIAL_TAG_SCORES = {
    "VR": 8,
    "4K修复": 6,
    "AI修复": 5,
    "60fps": 4,
    "高帧率": 4,
}


# ============================================================================
# 辅助函数 - 标准化
# ============================================================================

def _normalize_resolution(resolution: Optional[str]) -> Optional[str]:
    """标准化分辨率字符串"""
    if not resolution:
        return None
    res = resolution.upper().strip()
    if "2160" in res or "4K" in res or "UHD" in res:
        return "4K"
    if "1080" in res:
        return "1080p"
    if "720" in res:
        return "720p"
    if "480" in res or "SD" in res:
        return "480p"
    return res


def _normalize_codec(codec: Optional[str]) -> Optional[str]:
    """标准化编码字符串"""
    if not codec:
        return None
    c = codec.upper().strip()
    if "265" in c or "HEVC" in c:
        return "HEVC"
    if "264" in c or "AVC" in c:
        return "AVC"
    if "VP9" in c:
        return "VP9"
    if "AV1" in c:
        return "AV1"
    return c


def _normalize_source(source: Optional[str]) -> Optional[str]:
    """标准化来源字符串"""
    if not source:
        return None
    s = source.upper().strip()
    if "REMUX" in s:
        return "REMUX"
    if "BLURAY" in s or "BLU-RAY" in s or "BD" in s:
        return "BluRay"
    if "WEB-DL" in s or "WEBDL" in s:
        return "WEB-DL"
    if "WEBRIP" in s:
        return "WEBRip"
    if "HDTV" in s:
        return "HDTV"
    if "DVDRIP" in s or "DVDR" in s:
        return "DVDRip"
    return s


def _normalize_hdr(hdr: Optional[str]) -> Optional[str]:
    """标准化 HDR 类型"""
    if not hdr:
        return None
    h = hdr.upper().strip()
    if "DOLBY" in h or "DV" in h:
        return "DolbyVision"
    if "HDR10+" in h or "HDR10PLUS" in h:
        return "HDR10+"
    if "HDR10" in h:
        return "HDR10"
    if "HDR" in h:
        return "HDR"
    if "SDR" in h:
        return "SDR"
    return h


def _normalize_audio(audio: Optional[str]) -> Optional[str]:
    """标准化音轨格式"""
    if not audio:
        return None
    a = audio.upper().strip()
    if "ATMOS" in a:
        if "TRUEHD" in a:
            return "TrueHD.Atmos"
        return "Atmos"
    if "TRUEHD" in a:
        return "TrueHD"
    if "DTS-X" in a or "DTSX" in a:
        return "DTS-X"
    if "DTS-HD" in a and "MA" in a:
        return "DTS-HD.MA"
    if "DTS-HD" in a:
        return "DTS-HD"
    if "DTS" in a:
        return "DTS"
    if "FLAC" in a:
        return "FLAC"
    if "EAC3" in a or "E-AC3" in a:
        return "EAC3"
    if "AC3" in a or "AC-3" in a:
        return "AC3"
    if "AAC" in a:
        return "AAC"
    return a


# ============================================================================
# 辅助函数 - 从路径检测
# ============================================================================

def _detect_resolution_from_path(path: str) -> Optional[str]:
    """从路径中检测分辨率"""
    path_upper = path.upper()
    if "2160P" in path_upper or "4K" in path_upper or "UHD" in path_upper:
        return "4K"
    if "1080P" in path_upper or "1080I" in path_upper:
        return "1080p"
    if "720P" in path_upper:
        return "720p"
    if "480P" in path_upper or "SD" in path_upper:
        return "480p"
    return None


def _detect_codec_from_path(path: str) -> Optional[str]:
    """从路径中检测编码"""
    path_upper = path.upper()
    if "X265" in path_upper or "H265" in path_upper or "HEVC" in path_upper:
        return "HEVC"
    if "X264" in path_upper or "H264" in path_upper or "AVC" in path_upper:
        return "AVC"
    if "VP9" in path_upper:
        return "VP9"
    if "AV1" in path_upper:
        return "AV1"
    return None


def _detect_source_from_path(path: str) -> Optional[str]:
    """从路径中检测来源"""
    path_upper = path.upper()
    if "REMUX" in path_upper:
        return "REMUX"
    if "BLURAY" in path_upper or "BLU-RAY" in path_upper:
        return "BluRay"
    if "WEB-DL" in path_upper or "WEBDL" in path_upper:
        return "WEB-DL"
    if "WEBRIP" in path_upper:
        return "WEBRip"
    if "HDTV" in path_upper:
        return "HDTV"
    return None


def _detect_hdr_from_path(path: str) -> Optional[str]:
    """从路径中检测 HDR 类型"""
    path_upper = path.upper()
    if "DOLBY" in path_upper and "VISION" in path_upper:
        return "DolbyVision"
    if ".DV." in path_upper or "-DV-" in path_upper:
        return "DolbyVision"
    if "HDR10+" in path_upper or "HDR10PLUS" in path_upper:
        return "HDR10+"
    if "HDR10" in path_upper:
        return "HDR10"
    if "HDR" in path_upper:
        return "HDR"
    return None


def _detect_audio_from_path(path: str) -> Optional[str]:
    """从路径中检测音轨格式"""
    path_upper = path.upper()
    if "ATMOS" in path_upper:
        return "TrueHD.Atmos" if "TRUEHD" in path_upper else "Atmos"
    if "TRUEHD" in path_upper:
        return "TrueHD"
    if "DTS-HD" in path_upper and "MA" in path_upper:
        return "DTS-HD.MA"
    if "DTS-X" in path_upper:
        return "DTS-X"
    if "DTS" in path_upper:
        return "DTS"
    if "FLAC" in path_upper:
        return "FLAC"
    return None


# ============================================================================
# 辅助函数 - 成人内容检测
# ============================================================================

def _detect_subtitle_type(path: str, name: str, has_chinese_sub: bool) -> str:
    """检测字幕类型"""
    text = (path + name).upper()
    
    # 中字内嵌标记
    if "内嵌" in text or "内封" in text or "内挂" in text:
        return "中字内嵌"
    
    # 中字外挂标记
    if "外挂" in text:
        return "中字外挂"
    
    # 通用中字标记
    markers = ["-C", ".C.", "中字", "中文", "CHI", "CHS", "CHT", "GB", "BIG5"]
    if any(m in text for m in markers) or has_chinese_sub:
        return "中字"
    
    return "无字幕"


def _detect_mosaic_status(path: str, name: str, is_uncensored: bool) -> str:
    """检测马赛克状态"""
    text = (path + name).upper()
    
    # 无码标记
    if is_uncensored:
        return "无码"
    
    uncensored_markers = ["-UC", ".UC.", "无码", "UNCENSORED", "破解", "流出"]
    if any(m in text for m in uncensored_markers):
        return "无码"
    
    # 薄码标记
    if "薄码" in text or "薄马" in text:
        return "薄码"
    
    return "有码"


def _detect_studio(path: str, name: str, studio: Optional[str]) -> Optional[str]:
    """检测片商"""
    if studio:
        return studio
    
    text = (path + name).upper()
    
    # 常见片商检测
    studios = ["S1", "MOODYZ", "PRESTIGE", "IDEA POCKET", "SOD", "PREMIUM", 
               "ATTACKERS", "MADONNA", "FC2"]
    for s in studios:
        if s in text:
            return s
    
    return None


def _detect_special_tags(path: str, name: str, tags: List[str]) -> List[str]:
    """检测特殊标签"""
    result = list(tags) if tags else []
    text = (path + name).upper()
    
    tag_markers = {
        "VR": ["VR", "虚拟现实"],
        "4K修复": ["4K修复", "4K REMASTER"],
        "AI修复": ["AI修复", "AI ENHANCED"],
        "60fps": ["60FPS", "60帧", "高帧率"],
    }
    
    for tag, markers in tag_markers.items():
        if tag not in result:
            if any(m in text for m in markers):
                result.append(tag)
    
    return result


# ============================================================================
# 质量评分器
# ============================================================================

class QualityScorer:
    """质量评分器 - 支持多维度权重评分"""
    
    def __init__(self, config: Optional[ScoringConfig] = None):
        """初始化评分器，支持自定义权重配置"""
        self.config = config or ScoringConfig()
    
    def score_normal_media(self, file: MediaFile) -> Tuple[float, Dict[str, float]]:
        """
        正常影视评分，返回 (总分, 评分明细)
        
        维度权重（默认，可配置）:
        - 分辨率: 30分 (4K=30, 1080p=22, 720p=12, 480p=5)
        - 编码: 20分 (AV1=20, HEVC=18, AVC=12)
        - 来源: 20分 (REMUX=20, BluRay=16, WEB-DL=14)
        - HDR: 10分 (DolbyVision=10, HDR10+=9, HDR10=8)
        - 音轨: 10分 (TrueHD.Atmos=10, DTS-HD.MA=9)
        - 发布组/大小: 10分
        """
        weights = self.config.normal_weights
        details: Dict[str, float] = {}
        
        # 分辨率评分
        resolution = _normalize_resolution(file.resolution)
        if not resolution:
            resolution = _detect_resolution_from_path(file.path)
        ratio = RESOLUTION_RATIOS.get(resolution, 0.3) if resolution else 0.3
        details["分辨率"] = round(weights.resolution * ratio, 1)
        
        # 编码评分
        codec = _normalize_codec(file.codec)
        if not codec:
            codec = _detect_codec_from_path(file.path)
        ratio = CODEC_RATIOS.get(codec, 0.3) if codec else 0.3
        details["编码"] = round(weights.codec * ratio, 1)
        
        # 来源评分
        source = _normalize_source(file.source)
        if not source:
            source = _detect_source_from_path(file.path)
        ratio = SOURCE_RATIOS.get(source, 0.3) if source else 0.3
        details["来源"] = round(weights.source * ratio, 1)
        
        # HDR 评分
        hdr = _normalize_hdr(file.hdr_type)
        if not hdr:
            hdr = _detect_hdr_from_path(file.path)
        ratio = HDR_RATIOS.get(hdr, 0.0) if hdr else 0.0
        details["HDR"] = round(weights.hdr * ratio, 1)
        
        # 音轨评分
        audio = _normalize_audio(file.audio_format)
        if not audio:
            audio = _detect_audio_from_path(file.path)
        ratio = AUDIO_RATIOS.get(audio, 0.3) if audio else 0.3
        details["音轨"] = round(weights.audio * ratio, 1)
        
        # 发布组/大小评分 (大于 10GB 开始加分)
        size_gb = file.size / (1024 ** 3)
        if size_gb > 30:
            ratio = 1.0
        elif size_gb > 20:
            ratio = 0.8
        elif size_gb > 10:
            ratio = 0.6
        elif size_gb > 5:
            ratio = 0.4
        else:
            ratio = 0.2
        details["大小/发布组"] = round(weights.release_group * ratio, 1)
        
        total = sum(details.values())
        return (min(100.0, total), details)
    
    def score_adult_media(self, file: MediaFile) -> Tuple[float, Dict[str, float]]:
        """
        成人影视评分，返回 (总分, 评分明细)
        
        维度权重（默认，可配置）:
        - 字幕: 25分 (中字内嵌=25, 中字外挂=22, 中字=20, 无=0)
        - 马赛克: 20分 (无码=20, 薄码=10, 有码=0)
        - 分辨率: 20分 (4K=20, 1080p=15, 720p=8)
        - 画质来源: 15分 (原盘=15, WEB-DL=12, 压制=5)
        - 片商: 10分 (S1=10, MOODYZ=9, FC2=3)
        - 特殊标签: 10分 (VR=8, 4K修复=6, 60fps=4)
        """
        weights = self.config.adult_weights
        details: Dict[str, float] = {}
        
        # 字幕评分
        subtitle_type = file.subtitle_type
        if not subtitle_type:
            subtitle_type = _detect_subtitle_type(file.path, file.name, file.has_chinese_sub)
        ratio = SUBTITLE_RATIOS.get(subtitle_type, 0.0)
        details["字幕"] = round(weights.subtitle * ratio, 1)
        
        # 马赛克评分
        mosaic = file.mosaic_status
        if not mosaic:
            mosaic = _detect_mosaic_status(file.path, file.name, file.is_uncensored)
        ratio = MOSAIC_RATIOS.get(mosaic, 0.0)
        details["马赛克"] = round(weights.mosaic * ratio, 1)
        
        # 分辨率评分 (成人内容权重不同)
        resolution = _normalize_resolution(file.resolution)
        if not resolution:
            resolution = _detect_resolution_from_path(file.path)
        if resolution == "4K":
            ratio = 1.0
        elif resolution == "1080p":
            ratio = 0.75  # 15/20
        elif resolution == "720p":
            ratio = 0.4   # 8/20
        else:
            ratio = 0.2
        details["分辨率"] = round(weights.resolution * ratio, 1)
        
        # 画质来源评分
        source = _normalize_source(file.source)
        if not source:
            source = _detect_source_from_path(file.path)
        if source in ("REMUX", "BluRay"):
            ratio = 1.0
        elif source in ("WEB-DL", "WEBDL"):
            ratio = 0.8  # 12/15
        elif source == "WEBRip":
            ratio = 0.5
        else:
            ratio = 0.33  # 5/15
        details["画质来源"] = round(weights.source * ratio, 1)
        
        # 片商评分
        studio = _detect_studio(file.path, file.name, file.studio)
        ratio = STUDIO_RATIOS.get(studio, 0.3) if studio else 0.3
        details["片商"] = round(weights.studio * ratio, 1)
        
        # 特殊标签评分
        tags = _detect_special_tags(file.path, file.name, file.special_tags)
        tag_score = sum(SPECIAL_TAG_SCORES.get(t, 0) for t in tags)
        details["特殊标签"] = min(float(weights.special_tags), tag_score)
        
        total = sum(details.values())
        return (min(100.0, total), details)
    
    def score(self, file: MediaFile) -> Tuple[float, Dict[str, float]]:
        """根据文件类型自动选择评分策略"""
        if file.is_adult:
            return self.score_adult_media(file)
        return self.score_normal_media(file)
    
    def recommend_keep(self, group: DuplicateGroup) -> MediaFile:
        """
        推荐保留的最优版本
        
        返回评分最高的文件，如果评分相同则选择文件大小最大的
        """
        if not group.files:
            raise ValueError("重复组中没有文件")
        
        # 计算每个文件的评分
        scored_files = []
        for f in group.files:
            total, _ = self.score(f)
            scored_files.append((f, total))
        
        # 按评分降序，文件大小降序排序
        scored_files.sort(key=lambda x: (x[1], x[0].size), reverse=True)
        
        return scored_files[0][0]
    
    def score_and_recommend(self, group: DuplicateGroup) -> DuplicateGroup:
        """
        为重复组中的所有文件评分并推荐保留版本
        
        返回更新后的重复组，包含评分和推荐标记
        """
        if not group.files:
            return group
        
        # 计算每个文件的评分
        scored_files = []
        for f in group.files:
            total, details = self.score(f)
            f.quality_score = total
            f.score_breakdown = ScoreBreakdown(total=total, details=details)
            
            # 填充详细分数
            if f.is_adult:
                f.score_breakdown.subtitle_score = details.get("字幕", 0.0)
                f.score_breakdown.mosaic_score = details.get("马赛克", 0.0)
                f.score_breakdown.resolution_score = details.get("分辨率", 0.0)
                f.score_breakdown.source_score = details.get("画质来源", 0.0)
                f.score_breakdown.studio_score = details.get("片商", 0.0)
                f.score_breakdown.special_tags_score = details.get("特殊标签", 0.0)
            else:
                f.score_breakdown.resolution_score = details.get("分辨率", 0.0)
                f.score_breakdown.codec_score = details.get("编码", 0.0)
                f.score_breakdown.source_score = details.get("来源", 0.0)
                f.score_breakdown.hdr_score = details.get("HDR", 0.0)
                f.score_breakdown.audio_score = details.get("音轨", 0.0)
                f.score_breakdown.release_group_score = details.get("大小/发布组", 0.0)
            
            f.is_recommended = False
            scored_files.append(f)
        
        # 找出最高分文件
        best_file = max(scored_files, key=lambda x: (x.quality_score, x.size))
        best_file.is_recommended = True
        
        # 更新重复组
        group.files = scored_files
        group.recommended_file_id = best_file.file_id
        group.best_score = max(f.quality_score for f in scored_files)
        group.worst_score = min(f.quality_score for f in scored_files)
        
        return group


# 全局单例
_scorer: Optional[QualityScorer] = None


def get_scorer(config: Optional[ScoringConfig] = None) -> QualityScorer:
    """获取评分器单例"""
    global _scorer
    if _scorer is None or config is not None:
        _scorer = QualityScorer(config)
    return _scorer

"""常量定义"""

import os

VIDEO_EXTENSIONS = frozenset(
    {
        ".mkv",
        ".mp4",
        ".avi",
        ".wmv",
        ".mov",
        ".ts",
        ".m2ts",
        ".flv",
        ".webm",
        ".rmvb",
        ".rm",
        ".bdmv",
        ".mpg",
        ".mpeg",
        ".vob",
        ".iso",
        ".m4v",
        ".3gp",
        ".ogv",
        ".divx",
        ".asf",
    }
)

# 分辨率评分映射
RESOLUTION_SCORES = {
    "4K": 30,
    "2160p": 30,
    "1080p": 22,
    "720p": 12,
    "480p": 5,
    "SD": 5,
}

# 编码评分映射
CODEC_SCORES = {
    "AV1": 20,
    "HEVC": 18,
    "H265": 18,
    "x265": 18,
    "AVC": 12,
    "H264": 12,
    "x264": 12,
    "VP9": 15,
}

# 来源评分映射
SOURCE_SCORES = {
    "REMUX": 20,
    "BluRay": 16,
    "Blu-ray": 16,
    "BDREMUX": 20,
    "WEB-DL": 14,
    "WEBDL": 14,
    "WEBRip": 10,
    "HDTV": 8,
}

# HDR 评分映射
HDR_SCORES = {
    "DolbyVision": 10,
    "HDR10+": 9,
    "HDR10": 8,
    "HLG": 6,
    "SDR": 0,
}

# 音轨评分映射
AUDIO_SCORES = {
    "TrueHD.Atmos": 10,
    "DTS-HD.MA": 9,
    "DTS:X": 9,
    "TrueHD": 8,
    "FLAC": 6,
    "DTS": 5,
    "AC3": 4,
    "EAC3": 4,
    "AAC": 3,
}

# 成人内容字幕评分
SUBTITLE_SCORES = {
    "中字内嵌": 25,
    "中字外挂": 22,
    "中字": 20,
    "日字": 5,
    "英字": 5,
    "无字幕": 0,
}

# 马赛克评分
MOSAIC_SCORES = {
    "无码": 20,
    "流出": 20,
    "破解": 18,
    "薄码": 10,
    "有码": 0,
}

# 片商评分
STUDIO_SCORES = {
    "S1": 10,
    "MOODYZ": 9,
    "Prestige": 9,
    "IDEA POCKET": 8,
    "SOD": 8,
    "东京热": 7,
    "一本道": 7,
    "FC2": 3,
}


def is_video_file(filename: str | None) -> bool:
    """判断是否为视频文件"""
    if not filename:
        return False
    ext = os.path.splitext(filename)[1].lower()
    return ext in VIDEO_EXTENSIONS

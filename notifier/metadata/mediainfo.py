from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Iterable, Optional

from core.logging import get_biz_logger
from domain.models import MediaInfo, MediaInfoAudio, MediaInfoVideo
from settings.runtime import get_settings

from ..metrics import metrics
from ..utils import _to_int

biz = get_biz_logger(__name__)


def _iter_candidates(video_path: Path) -> Iterable[Path]:
    """
    生成可能的 mediainfo JSON 路径，兼容：
    - xxx.mp4-mediainfo.json（你现在的实际命名）
    - xxx.mp4.mediainfo.json
    - xxx.mediainfo.json
    - xxx.json
    """
    # .strm 先去掉后缀，回到真实文件名
    if video_path.suffix.lower() == ".strm":
        base = video_path.with_suffix("")  # 去掉最后的 .strm
    else:
        base = video_path

    # 1) 你现在实际用的这种命名：xxx-mediainfo.json
    yield base.with_name(base.name + "-mediainfo.json")

    # 2) 原先已有的兼容写法
    yield base.with_suffix(base.suffix + ".mediainfo.json")  # xxx.mp4.mediainfo.json
    yield base.with_suffix(".mediainfo.json")  # xxx.mediainfo.json
    yield base.with_suffix(".json")  # xxx.json


def _load_mediainfo_json(path: Path):
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file)
    except Exception:
        biz.fail(
            "❌ 解析 MediaInfo 失败：无法读取或解析 mediainfo JSON 文件，将跳过技术信息提取。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议检查该 JSON 是否为合法 UTF-8/JSON，或删除损坏文件后重新生成。",
            路径=str(path),
            exc_info=True,
        )
        return None


def _video_from_emby_stream(stream: dict) -> MediaInfoVideo:
    return MediaInfoVideo(
        width=_to_int(stream.get("Width")),
        height=_to_int(stream.get("Height")),
        codec=stream.get("Codec") or stream.get("CodecTag") or stream.get("Profile"),
        bitrate=_to_int(stream.get("BitRate") or stream.get("Bitrate")),
    )


def _audio_from_emby_stream(stream: dict) -> MediaInfoAudio:
    return MediaInfoAudio(
        codec=stream.get("Codec") or stream.get("CodecTag"),
        channels=str(stream.get("Channels") or "") or None,
        language=stream.get("Language"),
    )


def _duration_from_emby_ticks(source: dict) -> Optional[int]:
    ticks = source.get("RunTimeTicks")
    if ticks is None:
        return None
    try:
        return int(ticks) // 10_000
    except Exception as e:
        biz.warn_once("⚠️ 解析 RunTimeTicks 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return None


def _parse_emby_mediainfo(data: list, path: Path) -> Optional[MediaInfo]:
    try:
        first = data[0] if data else {}
        source = first.get("MediaSourceInfo") or first.get("MediaSource") or first
        if not isinstance(source, dict):
            biz.warn(
                "⚠️ 解析 MediaInfo 已跳过：不支持的 Emby mediainfo 结构，无法提取音视频流信息。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "建议检查 Emby 导出的 JSON 格式是否变更，或升级解析逻辑。",
                路径=str(path),
            )
            return None
        return _media_info_from_emby_source(source)
    except Exception:
        biz.fail(
            "❌ 解析 MediaInfo 失败：Emby mediainfo JSON 结构解析异常，将跳过技术信息提取。"
            "建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议检查该 JSON 是否完整，或删除损坏文件后重新生成。",
            路径=str(path),
            exc_info=True,
        )
        return None


def _media_info_from_emby_source(source: dict) -> MediaInfo:
    streams = source.get("MediaStreams") or []
    video_stream = next((stream for stream in streams if isinstance(stream, dict) and stream.get("Type") == "Video"), None)
    audio_streams = [stream for stream in streams if isinstance(stream, dict) and stream.get("Type") == "Audio"]
    return MediaInfo(
        video=_video_from_emby_stream(video_stream) if video_stream else None,
        audios=[_audio_from_emby_stream(stream) for stream in audio_streams],
        duration_ms=_duration_from_emby_ticks(source),
        size_bytes=_to_int(source.get("Size")),
    )


def _video_from_legacy_track(track: dict) -> MediaInfoVideo:
    return MediaInfoVideo(
        width=_to_int(track.get("Width")),
        height=_to_int(track.get("Height")),
        codec=track.get("CodecID") or track.get("Format"),
        bitrate=_to_int(track.get("BitRate")),
    )


def _audio_from_legacy_track(track: dict) -> MediaInfoAudio:
    return MediaInfoAudio(codec=track.get("CodecID") or track.get("Format"), channels=track.get("Channel_s_"), language=track.get("Language"))


def _parse_legacy_mediainfo(data: dict) -> MediaInfo:
    video_info = None
    audio_infos: list[MediaInfoAudio] = []
    duration_ms = None
    size_bytes = None
    for track in (data.get("media") or {}).get("track") or []:
        if track.get("@type") == "General":
            duration_ms = _to_int(track.get("Duration"))
            size_bytes = _to_int(track.get("FileSize"))
        elif track.get("@type") == "Video" and not video_info:
            video_info = _video_from_legacy_track(track)
            duration_ms = duration_ms or _to_int(track.get("Duration"))
        elif track.get("@type") == "Audio":
            audio_infos.append(_audio_from_legacy_track(track))
    return MediaInfo(video=video_info, audios=audio_infos, duration_ms=duration_ms, size_bytes=size_bytes)


def _parse_mediainfo_file(path: Path) -> Optional[MediaInfo]:
    """解析 mediainfo JSON。"""
    data = _load_mediainfo_json(path)
    if isinstance(data, list):
        return _parse_emby_mediainfo(data, path)
    if isinstance(data, dict):
        return _parse_legacy_mediainfo(data)
    if data is not None:
        biz.warn(
            "⚠️ 解析 MediaInfo 已跳过：未知的 mediainfo JSON 顶层结构，无法提取技术信息。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查 JSON 是否来自受支持的来源（MediaInfo/Emby），或更新解析器。",
            路径=str(path),
        )
    return None


def _load_mediainfo_from_candidates(
    candidates: Iterable[Path],
    *,
    tried_bad: set[Path] | None = None,
) -> Optional[MediaInfo]:
    """按顺序尝试候选文件，成功即返回；等待模式下会记录解析失败的坏文件。"""
    for candidate in candidates:
        if tried_bad is not None and candidate in tried_bad:
            continue
        if not candidate.is_file():
            continue
        parsed = _parse_mediainfo_file(candidate)
        if parsed:
            biz.ok(
                "✅ MediaInfo 加载成功：已解析 mediainfo JSON 并提取技术信息。无需操作。",
                路径=str(candidate),
            )
            metrics.inc("mediainfo_loaded")
            return parsed
        if tried_bad is not None:
            tried_bad.add(candidate)
    return None


def load_mediainfo_with_wait(
    video_path: Path,
    timeout: float = None,
    interval: float = None,
) -> Optional[MediaInfo]:
    """
    在 timeout 内轮询候选 JSON，解析成功则返回 MediaInfo，否则返回 None。
    """
    timeout = timeout or get_settings().MEDIAINFO_TIMEOUT
    interval = interval or get_settings().MEDIAINFO_INTERVAL

    # 常见部署：通知服务容器未挂载媒体盘，video_path 在本机不存在。
    # 此时继续轮询等待会导致每条通知卡到超时（默认 30s）。直接跳过。
    if not video_path.exists():
        biz.warn_once(
            "⚠️ MediaInfo 已跳过：视频路径不存在，无法读取技术信息。建议：请检查容器是否挂载媒体盘或路径映射是否正确。",
            路径=str(video_path),
        )
        metrics.inc("mediainfo_skip_no_video_path")
        return None

    # 默认不在通知链路里“轮询等待” mediainfo 生成；只做一次即刻加载。
    # 需要等待轮询时，通过 MEDIAINFO_WAIT_ENABLED 显式开启。
    if not get_settings().MEDIAINFO_WAIT_ENABLED:
        candidates = list(_iter_candidates(video_path))
        if not candidates:
            biz.info(
                "ℹ️ MediaInfo 已跳过：未找到任何 mediainfo JSON 候选文件（未启用等待模式）。",
                路径=str(video_path),
            )
            metrics.inc("mediainfo_no_candidate")
            return None
        one = _load_mediainfo_from_candidates(candidates)
        if one:
            return one
        biz.info(
            "ℹ️ MediaInfo 已跳过：未找到可用的 mediainfo JSON 文件（未启用等待模式）。",
            路径=str(video_path),
        )
        metrics.inc("mediainfo_skip_no_json")
        return None
    biz.info(
        "ℹ️ MediaInfo 等待开始：将在超时窗口内轮询 mediainfo JSON 文件。",
        路径=str(video_path),
        超时秒=timeout,
        间隔秒=interval,
    )

    deadline = time.time() + timeout
    tried_bad: set[Path] = set()

    candidates = list(_iter_candidates(video_path))
    if not candidates:
        biz.info(
            "ℹ️ MediaInfo 已跳过：未找到任何 mediainfo JSON 候选文件。",
            路径=str(video_path),
        )
        metrics.inc("mediainfo_no_candidate")
        return None

    while time.time() < deadline:
        mi = _load_mediainfo_from_candidates(candidates, tried_bad=tried_bad)
        if mi:
            return mi
        time.sleep(interval)

    biz.warn(
        "⚠️ MediaInfo 等待超时：在指定时间内仍未找到可用 mediainfo JSON，将继续后续流程。"
        "建议检查 mediainfo 生成任务是否正常，或调大 MEDIAINFO_TIMEOUT/缩短生成延迟。",
        路径=str(video_path),
        超时秒=timeout,
    )
    metrics.inc("mediainfo_not_found")
    return None

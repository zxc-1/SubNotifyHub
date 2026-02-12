from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Iterable, Optional

from core.logging import get_biz_logger

from settings.runtime import get_settings
from ..models import MediaInfo, MediaInfoAudio, MediaInfoVideo
from ..utils import _to_int
from ..metrics import metrics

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
    yield base.with_suffix(".mediainfo.json")                # xxx.mediainfo.json
    yield base.with_suffix(".json")                          # xxx.json


def _parse_mediainfo_file(path: Path) -> Optional[MediaInfo]:
    """
    解析 mediainfo JSON：
    - 支持旧版 MediaInfo JSON: {"media":{"track":[...]}}
    - 支持 Emby 生成的 JSON: [{"MediaSourceInfo": {...}}]
    """
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        biz.fail("❌ 解析 Mediainfo JSON 失败", 路径=str(path), exc_info=True)
        return None

    # ---------- 1) Emby 风格：顶层是 list ----------
    if isinstance(data, list):
        try:
            first = data[0] if data else {}
            source = first.get("MediaSourceInfo") or first.get("MediaSource") or first
            if not isinstance(source, dict):
                biz.warning("⚠️ 不支持的 Emby Mediainfo 结构", 路径=str(path))
                return None

            streams = source.get("MediaStreams") or []
            video_stream = None
            audio_streams = []

            for s in streams:
                if not isinstance(s, dict):
                    continue
                if s.get("Type") == "Video" and video_stream is None:
                    video_stream = s
                elif s.get("Type") == "Audio":
                    audio_streams.append(s)

            # 视频信息
            video_info = None
            if video_stream:
                video_info = MediaInfoVideo(
                    width=_to_int(video_stream.get("Width")),
                    height=_to_int(video_stream.get("Height")),
                    codec=video_stream.get("Codec")
                    or video_stream.get("CodecTag")
                    or video_stream.get("Profile"),
                    bitrate=_to_int(
                        video_stream.get("BitRate")
                        or video_stream.get("Bitrate")
                    ),
                )

            # 音频信息
            audio_infos: list[MediaInfoAudio] = []
            for a in audio_streams:
                audio_infos.append(
                    MediaInfoAudio(
                        codec=a.get("Codec") or a.get("CodecTag"),
                        channels=str(a.get("Channels") or "") or None,
                        language=a.get("Language"),
                    )
                )

            # 大小 & 时长
            size_bytes = _to_int(source.get("Size"))
            duration_ms = None
            ticks = source.get("RunTimeTicks")
            if ticks is not None:
                try:
                    # Emby: 1 tick = 100ns = 1e-7 s -> 毫秒约等于 ticks / 10_000
                    duration_ms = int(ticks) // 10_000
                except Exception:
                    biz.detail("⚠️ 解析 RunTimeTicks 失败", exc_info=True)
                    duration_ms = None

            return MediaInfo(
                video=video_info,
                audios=audio_infos,
                duration_ms=duration_ms,
                size_bytes=size_bytes,
            )
        except Exception:
            biz.fail("❌ 解析 Emby Mediainfo JSON 失败", 路径=str(path), exc_info=True)
            return None

    # ---------- 2) 旧的 MediaInfo JSON：dict，有 "media" ----------
    if isinstance(data, dict):
        media = data.get("media") or {}
        tracks = media.get("track") or []

        video_info = None
        audio_infos: list[MediaInfoAudio] = []
        duration_ms = None
        size_bytes = None

        for t in tracks:
            if t.get("@type") == "General":
                duration_ms = _to_int(t.get("Duration"))
                size_bytes = _to_int(t.get("FileSize"))
            elif t.get("@type") == "Video" and not video_info:
                video_info = MediaInfoVideo(
                    width=_to_int(t.get("Width")),
                    height=_to_int(t.get("Height")),
                    codec=t.get("CodecID") or t.get("Format"),
                    bitrate=_to_int(t.get("BitRate")),
                )
                if not duration_ms:
                    duration_ms = _to_int(t.get("Duration"))
            elif t.get("@type") == "Audio":
                audio_infos.append(
                    MediaInfoAudio(
                        codec=t.get("CodecID") or t.get("Format"),
                        channels=t.get("Channel_s_"),
                        language=t.get("Language"),
                    )
                )

        return MediaInfo(
            video=video_info,
            audios=audio_infos,
            duration_ms=duration_ms,
            size_bytes=size_bytes,
        )

    # 既不是 list 也不是 dict
    biz.warning("⚠️ 未知的 Mediainfo JSON 结构", 路径=str(path))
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
        biz.detail("ℹ️ 跳过 mediainfo（视频路径不存在）", 路径=str(video_path))
        metrics.inc("mediainfo_skip_no_video_path")
        return None

    # 默认不在通知链路里“轮询等待” mediainfo 生成；只做一次即刻加载。
    # 需要等待轮询时，通过 MEDIAINFO_WAIT_ENABLED 显式开启。
    if not get_settings().MEDIAINFO_WAIT_ENABLED:
        candidates = list(_iter_candidates(video_path))
        if not candidates:
            biz.detail("ℹ️ 未找到任何 Mediainfo 候选 JSON", 路径=str(video_path))
            metrics.inc("mediainfo_no_candidate")
            return None
        for c in candidates:
            if not c.is_file():
                continue
            one = _parse_mediainfo_file(c)
            if one:
                biz.ok("✅ 加载 Mediainfo 成功", 路径=str(c))
                metrics.inc("mediainfo_loaded")
                return one
        biz.detail("ℹ️ 跳过 mediainfo 等待（尚无 mediainfo json）", 路径=str(video_path))
        metrics.inc("mediainfo_skip_no_json")
        return None
    biz.detail("ℹ️ mediainfo 等待开始", 路径=str(video_path), 超时秒=timeout, 间隔秒=interval)

    deadline = time.time() + timeout
    tried_bad: set[Path] = set()

    candidates = list(_iter_candidates(video_path))
    if not candidates:
        biz.detail("ℹ️ 未找到任何 Mediainfo 候选 JSON", 路径=str(video_path))
        metrics.inc("mediainfo_no_candidate")
        return None

    while time.time() < deadline:
        for c in candidates:
            if c in tried_bad:
                continue
            if not c.is_file():
                continue
            mi = _parse_mediainfo_file(c)
            if mi:
                biz.ok("✅ 加载 Mediainfo 成功", 路径=str(c))
                metrics.inc("mediainfo_loaded")
                return mi
            else:
                tried_bad.add(c)
        time.sleep(interval)

    biz.detail("ℹ️ 在指定时间内未找到有效 Mediainfo JSON", 超时秒=timeout, 路径=str(video_path))
    metrics.inc("mediainfo_not_found")
    return None

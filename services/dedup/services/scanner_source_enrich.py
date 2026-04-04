from __future__ import annotations

from typing import Any

from . import scanner as core


def enrich_media_file(file_info: Any) -> None:
    file_info.resolution = core.detect_resolution(file_info.path)
    file_info.codec = core.detect_codec(file_info.path)
    file_info.source = core.detect_source(file_info.path)
    file_info.has_chinese_sub = core.detect_chinese_sub(file_info.path)
    file_info.is_uncensored = core.detect_uncensored(file_info.path)
    file_info.media_id = core.extract_media_id_from_path(file_info.path)

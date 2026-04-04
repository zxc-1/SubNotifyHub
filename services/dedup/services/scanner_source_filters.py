from __future__ import annotations

from typing import Any

from . import scanner as core


def should_keep_115_file(options: Any, file_info: Any) -> bool:
    if options.video_only and not core.is_video_file(file_info.name):
        return False
    if options.path_filter and options.path_filter not in file_info.path:
        return False
    return True

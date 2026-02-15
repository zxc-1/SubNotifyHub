from __future__ import annotations

import os
from pathlib import Path
from typing import Optional


def _find_nfo_for_path(path: str) -> Optional[str]:
    """
    根据视频路径寻找 NFO 文件，优先级：
    1. 同名 nfo（foo.mkv -> foo.nfo / foo.NFO）
    2. 当前目录下的 movie.nfo / index.nfo（大小写兼容）
    3. 向上 1-2 级目录查找 series.nfo（适用于整季打包目录）
    """
    if not path:
        return None

    dirpath, filename = os.path.split(path)
    stem, _ext = os.path.splitext(filename)

    # 当前目录候选
    candidates = [
        os.path.join(dirpath, f"{stem}.nfo"),
        os.path.join(dirpath, f"{stem}.NFO"),
        os.path.join(dirpath, "movie.nfo"),
        os.path.join(dirpath, "MOVIE.NFO"),
        os.path.join(dirpath, "index.nfo"),
        os.path.join(dirpath, "INDEX.NFO"),
    ]

    for cand in candidates:
        if os.path.exists(cand):
            return cand

    # 向上查找 series.nfo
    try:
        p = Path(path).resolve()
    except OSError:
        return None

    cur = p.parent
    for _ in range(2):
        series_cand = cur / "series.nfo"
        series_cand_upper = cur / "SERIES.NFO"
        if series_cand.is_file():
            return str(series_cand)
        if series_cand_upper.is_file():
            return str(series_cand_upper)
        if cur.parent == cur:
            break
        cur = cur.parent

    return None


def _find_series_fanart(path: str) -> Optional[str]:
    """
    剧集 fanart 寻址：
    - 从当前文件所在目录开始，向上最多找 3 层 fanart.jpg
    - 找到第一张就返回
    """
    if not path:
        return None
    p = Path(path)
    cur = p.parent
    for _ in range(3):
        cand = cur / "fanart.jpg"
        if cand.is_file():
            return str(cand)
        # 已经到根目录了
        if cur.parent == cur:
            break
        cur = cur.parent
    return None

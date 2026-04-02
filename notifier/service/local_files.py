from __future__ import annotations

from pathlib import Path
from typing import Optional

from core.logging import get_biz_logger
from core.media_paths import resolve_media_dir

biz = get_biz_logger(__name__)


def _safe_is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def _match_same_name_nfo(media_path: Path, media_dir: Path) -> Optional[str]:
    try:
        if not media_path.is_file():
            return None
        stem = media_path.stem
        for suf in (".nfo", ".NFO"):
            cand = media_dir / f"{stem}{suf}"
            if cand.is_file():
                return str(cand)
    except OSError:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：ℹ️ NFO 同名匹配失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            路径=str(media_path),
            exc_info=True,
        )
    return None


def _match_fixed_name_nfo(media_dir: Path) -> Optional[str]:
    for cand in (
        media_dir / "movie.nfo",
        media_dir / "MOVIE.NFO",
        media_dir / "index.nfo",
        media_dir / "INDEX.NFO",
    ):
        if _safe_is_file(cand):
            return str(cand)
    return None


def _match_dir_named_nfo(media_dir: Path) -> Optional[str]:
    try:
        dname = media_dir.name
        if not dname:
            return None
        for suf in (".nfo", ".NFO"):
            cand = media_dir / f"{dname}{suf}"
            if cand.is_file():
                return str(cand)
    except OSError:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：ℹ️ NFO 目录同名匹配失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            目录=str(media_dir),
            exc_info=True,
        )
    return None


def _pick_best_globbed_nfo(media_dir: Path) -> Optional[str]:
    try:
        nf = sorted([x for x in media_dir.glob("*.nfo") if x.is_file()])
        nf += sorted([x for x in media_dir.glob("*.NFO") if x.is_file()])
    except OSError:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：ℹ️ 扫描目录 NFO 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            目录=str(media_dir),
            exc_info=True,
        )
        return None

    uniq: list[Path] = []
    seen: set[str] = set()
    for path in nf:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(path)

    if len(uniq) == 1:
        return str(uniq[0])
    if len(uniq) > 1:
        uniq.sort(key=lambda x: (-len(x.stem), x.name.lower()))
        return str(uniq[0])
    return None


def _find_series_nfo_upwards(media_dir: Path, *, max_levels: int = 2) -> Optional[str]:
    try:
        cur = media_dir
        for _ in range(max(0, int(max_levels)) + 1):
            for name in ("series.nfo", "SERIES.NFO"):
                cand = cur / name
                if cand.is_file():
                    return str(cand)
            if cur.parent == cur:
                break
            cur = cur.parent
    except OSError:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：ℹ️ 向上查找 series.nfo 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            目录=str(media_dir),
            exc_info=True,
        )
    return None


def _find_nfo_for_path(path: str) -> Optional[str]:
    """根据媒体路径寻找 NFO 文件。

    兼容两类 Emby webhook 输入：
      - 文件路径：.../foo.mkv / foo.strm
      - 目录路径：.../FOO (目录内有 FOO.nfo / 任意 *.nfo)

    优先级（从高到低）：
      1) 同名 nfo（仅当输入是文件路径：foo.mkv -> foo.nfo / foo.NFO）
      2) 目录下的 movie.nfo / index.nfo（大小写兼容）
      3) 目录下与目录名同名的 nfo（FOO.nfo / FOO.NFO）
      4) 目录下任意 *.nfo（如果只有一份，或按字母排序取第一份）
      5) 向上 1-2 级目录查找 series.nfo（适用于整季/整剧目录）

    注意：本函数必须以“媒体目录”为准，不能无条件使用 path.parent。
    否则当 path 本身是目录时，会错误地在父目录查找，导致“找不到 NFO”。
    """

    if not path:
        return None

    try:
        p = Path(str(path))
    except Exception:
        biz.fail(
            "❌ NFO 寻址失败：无法解析路径。建议检查 Emby webhook 传入的 Path 字段是否为空或包含特殊字符。",
            路径=str(path)[:300],
            exc_info=True,
        )
        return None

    md = resolve_media_dir(str(p))
    if md is None:
        return None

    return (
        _match_same_name_nfo(p, md)
        or _match_fixed_name_nfo(md)
        or _match_dir_named_nfo(md)
        or _pick_best_globbed_nfo(md)
        or _find_series_nfo_upwards(md, max_levels=2)
    )


def _find_series_fanart(path: str) -> Optional[str]:
    """剧集 fanart 寻址：

    - 从媒体目录开始（文件->父目录，目录->自身）
    - 向上最多找 3 层 fanart.jpg
    """

    if not path:
        return None

    md = resolve_media_dir(str(path))
    if md is None:
        return None

    cur = md
    for _ in range(3):
        cand = cur / "fanart.jpg"
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：ℹ️ fanart.jpg 检测失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                路径=str(cand),
                exc_info=True,
            )

        if cur.parent == cur:
            break
        cur = cur.parent

    return None

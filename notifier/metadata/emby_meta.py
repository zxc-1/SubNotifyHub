from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from core.logging import get_biz_logger
from domain.models import EmbyItem, LocalMeta

biz = get_biz_logger(__name__)


def _trim_frac_seconds(value: str) -> str:
    try:
        dot = value.find(".")
        if dot < 0:
            return value
        end = dot + 1
        while end < len(value) and value[end].isdigit():
            end += 1
        frac = value[dot + 1 : end]
        return value[: dot + 1] + frac[:6] + value[end:] if len(frac) > 6 else value
    except (ValueError, IndexError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：时间戳小数秒截断失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            stage="emby_meta",
            输入=value,
            错误=type(e).__name__,
        )
        return value


def _parse_iso_datetime(value: str) -> Optional[datetime]:
    try:
        iso = value[:-1] + "+00:00" if value.endswith("Z") else value
        if "T" not in iso:
            return None
        dt = datetime.fromisoformat(iso)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except Exception:
        biz.detail(
            "ℹ️ [ISO 时间格式解析]失败：无法解析 ISO 8601 格式的时间字符串。"
            "可能原因：时间格式不标准、时区信息缺失、或包含特殊字符。"
            "影响：将尝试使用备用格式解析，如果全部失败则返回 None",
            value=value,
        )
        return None


def _parse_known_datetime_formats(value: str) -> Optional[datetime]:
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(value, fmt)
            if fmt.endswith("Z") and value.endswith("Z"):
                return dt.replace(tzinfo=timezone.utc)
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
        except ValueError:
            continue
    return None


def _parse_premiere(date_val) -> Optional[datetime]:
    """Parse Emby/.NET datetime variants to a Python datetime."""
    if not date_val:
        return None
    if isinstance(date_val, datetime):
        return date_val

    value = str(date_val).strip()
    if not value:
        return None
    trimmed = _trim_frac_seconds(value)
    return _parse_iso_datetime(trimmed) or _parse_known_datetime_formats(trimmed)


def extract_local_meta(item: EmbyItem, library_name: Optional[str]) -> LocalMeta:
    premiere = _parse_premiere(getattr(item, "PremiereDate", None))

    # 时长：RunTimeTicks -> ms
    duration_ms: Optional[int] = None
    if getattr(item, "RunTimeTicks", None):
        try:
            duration_ms = int(item.RunTimeTicks) // 10_000
        except (ValueError, TypeError) as e:
            biz.detail(
                "ℹ️ [媒体时长转换]失败：无法将 Emby RunTimeTicks 转换为毫秒。"
                "可能原因：RunTimeTicks 值为空、非数字、或类型异常。"
                "影响：媒体时长信息将缺失，通知中不会显示时长",
                run_time_ticks=item.RunTimeTicks,
                reason=type(e).__name__,
            )
            duration_ms = None

    mpaa = getattr(item, "OfficialRating", None) or getattr(item, "CustomRating", None)

    tmdb_id = None
    imdb_id = None
    if getattr(item, "ProviderIds", None):
        tmdb_id = item.ProviderIds.get("Tmdb") or item.ProviderIds.get("TMDB")
        imdb_id = item.ProviderIds.get("Imdb") or item.ProviderIds.get("IMDB")

    # 系列 / 季 / 集信息
    series_name = getattr(item, "SeriesName", None)
    series_id = getattr(item, "SeriesId", None)
    season_number = getattr(item, "ParentIndexNumber", None)
    episode_number = getattr(item, "IndexNumber", None)

    # 入库时间：Emby Webhook 通常有 DateCreated / DateAdded 之类
    date_added_raw = getattr(item, "DateCreated", None) or getattr(item, "DateAdded", None)
    date_added = _parse_premiere(date_added_raw)

    # ---- A：从 Emby People 里提取演员 ----
    actors: List[str] = []
    people = getattr(item, "People", None)
    if isinstance(people, list):
        for p in people:
            name = ""
            p_type = ""
            if isinstance(p, dict):
                name = (p.get("Name") or "").strip()
                p_type = (p.get("Type") or "").strip().lower()
            else:
                name = (getattr(p, "Name", "") or "").strip()
                p_type = (getattr(p, "Type", "") or "").strip().lower()
            if p_type == "actor" and name:
                actors.append(name)

    # 去重但保留顺序
    seen = set()
    actors = [n for n in actors if not (n in seen or seen.add(n))]

    return LocalMeta(
        title=item.Name,
        original_title=None,
        year=getattr(item, "ProductionYear", None),
        premiere_date=premiere,
        overview=None,
        community_rating=None,
        mpaa=mpaa,
        website=None,
        genres=getattr(item, "Genres", None) or [],
        tags=getattr(item, "Tags", None) or [],
        actresses=[],
        code=None,
        library_name=library_name,
        tmdb_id=str(tmdb_id) if tmdb_id else None,
        imdb_id=str(imdb_id) if imdb_id else None,
        language=None,
        duration_ms=duration_ms,
        is_adult=False,
        media_type=item.Type,
        series_name=series_name,
        series_id=str(series_id) if series_id else None,
        episode_name=item.Name,
        season_number=season_number,
        episode_number=episode_number,
        date_added=date_added,
        actors=actors,
    )

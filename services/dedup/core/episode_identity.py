"""剧集集号识别：扫描分组、结果物化与清理预览共用。

一整部剧共用一个 tmdb id，只按 media_id 分组会把不同的集当成同一作品的多个版本，
清理时把别的集移进回收站。这里从文件名（必要时从所在目录）认出季号和集号：

- SxxExx（S01E02 / s1e2 / S01.E02 / S01 E02）
- 第N集 / 第N话 / 第N話 / 第N期（N 可以是阿拉伯数字或中文数字）
- EPnn / Enn（前面不能紧贴字母，避免 WALL-E、REMUX 这类误判）
- 季号：文件名里的 Sxx / Season x / 第x季，其次所在目录与上一层目录

认不出季号时用所在目录名区分（如「第一部 / 第二部」），同一集号在不同目录不当成同一集。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

_CN_NUMERALS = "零〇一二两三四五六七八九十百千"
_CN_DIGIT_VALUES = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT_VALUES = {"十": 10, "百": 100, "千": 1000}

_SXXEXX_RE = re.compile(r"[Ss](\d{1,3})[\s._-]*[Ee](\d{1,4})")
# 「第一集团军」这类片名里的「集团」不是集号
_CN_EPISODE_RE = re.compile(r"第\s*(\d{1,4}|[" + _CN_NUMERALS + r"]{1,6})\s*[集话話期](?!团)")
_EPISODE_RE = re.compile(r"(?<![A-Za-z])(?:EP[\s._-]*|E)(\d{1,4})(?![A-Za-z0-9])", re.IGNORECASE)
# DTS5.1 这类音轨标记前面紧贴字母，不能当成季号
_SEASON_RE = re.compile(r"(?<![A-Za-z0-9])(?:Season[\s._-]*|S)(\d{1,3})(?!\d)", re.IGNORECASE)
_CN_SEASON_RE = re.compile(r"第\s*(\d{1,3}|[" + _CN_NUMERALS + r"]{1,4})\s*季")


@dataclass(frozen=True, slots=True)
class EpisodeIdentity:
    """一集的身份：集号 + 季号；季号认不出时记下所在目录，用来区分同号的不同分季目录。"""

    episode: int
    season: int | None = None
    scope: str = ""

    @property
    def marker(self) -> str:
        """SxxExx 标记；季号认不出时为空。"""
        return f"S{self.season:02d}E{self.episode:02d}" if self.season is not None else ""

    @property
    def group_key(self) -> str:
        """分组键：键相同才可能是同一集的不同版本。"""
        return self.marker or f"E{self.episode:02d}@{self.scope}"

    def differs_from(self, other: EpisodeIdentity) -> bool:
        """能断定是另一集：集号不同，或两边季号都认得出且不同。"""
        if self.episode != other.episode:
            return True
        return self.season is not None and other.season is not None and self.season != other.season


def parse_episode_identity(path: str, name: str = "") -> EpisodeIdentity | None:
    """从路径认出集号，路径认不出时再看文件名；都认不出（电影、花絮）返回 None。"""
    identity = _identity_from_segments(_segments(path))
    if identity is None and name and name != path:
        identity = _identity_from_segments(_segments(name))
    return identity


def file_episode_identity(file_obj: Any) -> EpisodeIdentity | None:
    """文件的集号：优先本地 .strm 路径（带季目录），其次文件自己的路径 / 文件名。"""
    strm_path = _strm_path(getattr(file_obj, "provenance", None))
    if strm_path:
        identity = parse_episode_identity(strm_path)
        if identity is not None:
            return identity
    return parse_episode_identity(str(getattr(file_obj, "path", "") or ""), str(getattr(file_obj, "name", "") or ""))


def episode_group_key(file_obj: Any) -> str:
    """文件的分组键；不是剧集时为空串。"""
    identity = file_episode_identity(file_obj)
    return identity.group_key if identity is not None else ""


def _strm_path(provenance: Any) -> str:
    if isinstance(provenance, dict):
        return str(provenance.get("strm_path") or "")
    return str(getattr(provenance, "strm_path", "") or "")


def _segments(value: str) -> list[str]:
    raw = str(value or "").strip()
    if "://" in raw:
        raw = _path_from_url(raw)
    return [segment for segment in re.split(r"[\\/]", raw) if segment.strip()]


def _path_from_url(url: str) -> str:
    """MediaHelp 代理 URL 的真实文件名在 fileName= 里；其余 URL 取解码后的路径部分。"""
    try:
        split = urlsplit(url)
        file_name = parse_qs(split.query).get("fileName", [""])[0]
    except ValueError:
        return ""
    return file_name or unquote(split.path)


def _identity_from_segments(segments: list[str]) -> EpisodeIdentity | None:
    # 集号优先认文件名；文件名没有时（一集一个目录，如 Show.S01E02/video.mkv）认所在目录名。
    file_index = len(segments) - 1
    for index in (file_index, file_index - 1):
        if index < 0:
            return None
        season, episode = _season_episode(segments[index])
        if episode is not None:
            return _identity(episode, season, segments[max(0, index - 2) : index][::-1])
    return None


def _identity(episode: int, season: int | None, containers: list[str]) -> EpisodeIdentity:
    # 季号优先认文件名，其次往上两层目录（Season 1/、Season 1/Disc 1/）
    for folder in containers:
        if season is not None:
            break
        season = _season(folder)
    if season is not None:
        return EpisodeIdentity(episode=episode, season=season)
    scope = containers[0] if containers else ""
    return EpisodeIdentity(episode=episode, scope=" ".join(scope.split()).lower())


def _season_episode(text: str) -> tuple[int | None, int | None]:
    match = _SXXEXX_RE.search(text)
    if match:
        return int(match.group(1)), int(match.group(2))
    episode = _episode(text)
    if episode is None:
        return None, None
    return _season(text), episode


def _episode(text: str) -> int | None:
    match = _CN_EPISODE_RE.search(text)
    if match:
        number = _number(match.group(1))
        if number is not None:
            return number
    match = _EPISODE_RE.search(text)
    return int(match.group(1)) if match else None


def _season(text: str) -> int | None:
    match = _SEASON_RE.search(text)
    if match:
        return int(match.group(1))
    match = _CN_SEASON_RE.search(text)
    return _number(match.group(1)) if match else None


def _number(token: str) -> int | None:
    if token.isdecimal():
        return int(token)
    return _cn_number(token)


def _cn_number(token: str) -> int | None:
    """中文数字转整数：一 / 十二 / 二十三 / 一百零五。"""
    total = 0
    digit = 0
    for char in token:
        if char in _CN_DIGIT_VALUES:
            digit = _CN_DIGIT_VALUES[char]
        elif char in _CN_UNIT_VALUES:
            total += (digit or 1) * _CN_UNIT_VALUES[char]
            digit = 0
        else:
            return None
    return (total + digit) or None


__all__ = ["EpisodeIdentity", "episode_group_key", "file_episode_identity", "parse_episode_identity"]

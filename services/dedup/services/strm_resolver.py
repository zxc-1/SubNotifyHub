"""Resolve MediaHelp playback URLs back to local ``.strm`` files."""

from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable
from urllib.parse import parse_qs, quote, urlsplit

_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
_NATIVE_PLAYBACK = re.compile(r"(?:^|/)media/play/([A-Za-z0-9_-]{1,256})/?$")


def native_artifact_id(value: str) -> str | None:
    try:
        match = _NATIVE_PLAYBACK.search(urlsplit(str(value or "")).path)
    except ValueError:
        return None
    return match[1] if match else None


@dataclass(frozen=True)
class StrmMatch:
    """A local ``.strm`` file and its optional poster."""

    strm_path: str
    poster_path: str | None = None


class StrmResolver:
    """Build a short-lived filename index from playback URL to local ``.strm`` path."""

    def __init__(self, roots: Iterable[str | Path] | None = None, ttl_seconds: int = 300) -> None:
        self._roots = tuple(Path(root) for root in (roots or _default_roots()))
        self._ttl_seconds = ttl_seconds
        self._indexed_at = 0.0
        self._index: dict[str, list[StrmMatch]] = {}
        self._identity_index: dict[str, list[StrmMatch]] = {}
        self._loose_index: dict[str, list[StrmMatch]] = {}
        self._candidates: list[tuple[str, StrmMatch]] = []
        self._loose_candidates: list[tuple[str, StrmMatch]] = []
        # playback_url -> 解析结果缓存。/groups 对每组都调 resolve（索引查找/模糊扫描/海报文件探测，
        # 实测整批 ~250ms），两次扫描之间输入不变；随索引重建一起失效以免指向过期 .strm。
        self._resolve_cache: dict[str, StrmMatch | None] = {}

    @property
    def roots(self) -> tuple[Path, ...]:
        return self._roots

    def resolve(self, playback_url: str) -> StrmMatch | None:
        # 索引可能因 TTL 过期而重建，重建时清空本缓存（见 _ensure_index），故先确保索引再查缓存。
        self._ensure_index()
        identity = native_artifact_id(playback_url)
        cache_key = f"native:{identity}" if identity else str(playback_url or "")
        if cache_key in self._resolve_cache:
            return self._resolve_cache[cache_key]
        match = self._resolve_uncached(playback_url)
        self._resolve_cache[cache_key] = match
        return match

    def _resolve_uncached(self, playback_url: str) -> StrmMatch | None:
        if native_id := native_artifact_id(playback_url):
            matches = self._identity_index.get(f"native:{native_id}", ())
            return _with_poster(matches[0]) if len(matches) == 1 else None
        key = _lookup_key_from_playback_url(playback_url)
        if not key:
            return None
        identity = _playback_identity(playback_url)
        if identity:
            identity_matches = self._identity_index.get(identity)
            if identity_matches:
                return _with_poster(_prefer_path_match(identity_matches, lookup_key=key))
        loose_key = _loose_media_name_key_from_playback_url(playback_url)
        exact = self._index.get(key)
        if exact:
            return _with_poster(_prefer_path_match(exact, lookup_key=key))
        if loose_key:
            loose = self._loose_index.get(loose_key)
            if loose:
                return _with_poster(_prefer_path_match(loose, lookup_key=key))
        fuzzy = [match for candidate_key, match in self._candidates if key in candidate_key or candidate_key in key]
        if fuzzy:
            return _with_poster(_prefer_path_match(fuzzy, lookup_key=key))
        if loose_key:
            loose_fuzzy = [match for candidate_key, match in self._loose_candidates if loose_key in candidate_key or candidate_key in loose_key]
            if loose_fuzzy:
                return _with_poster(_prefer_path_match(loose_fuzzy, lookup_key=key))
        return None

    def is_allowed_poster_path(self, poster_path: str) -> bool:
        try:
            resolved = Path(poster_path).resolve(strict=True)
        except OSError:
            return False
        if resolved.suffix.lower() not in _IMAGE_EXTS:
            return False
        for root in self._roots:
            try:
                resolved.relative_to(root.resolve(strict=True))
                return True
            except (OSError, ValueError):
                continue
        return False

    def _ensure_index(self) -> None:
        now = time.monotonic()
        if self._index and now - self._indexed_at < self._ttl_seconds:
            return
        self._index = self._build_index()
        self._indexed_at = now
        # 索引重建后 .strm 集合可能已变，旧解析结果可能指向过期路径，一并失效。
        self._resolve_cache = {}

    def _build_index(self) -> dict[str, list[StrmMatch]]:
        index: dict[str, list[StrmMatch]] = {}
        identity_index: dict[str, list[StrmMatch]] = {}
        loose_index: dict[str, list[StrmMatch]] = {}
        candidates: list[tuple[str, StrmMatch]] = []
        loose_candidates: list[tuple[str, StrmMatch]] = []
        for root in self._roots:
            if not root.exists():
                continue
            for strm_path in _iter_strm_paths(root):
                raw_name = strm_path.name.removesuffix(".strm")
                key = _media_name_key(raw_name)
                if not key:
                    continue
                match = StrmMatch(strm_path=str(strm_path))
                index.setdefault(key, []).append(match)
                candidates.append((key, match))
                identity = _playback_identity(_read_strm_target(strm_path))
                if identity:
                    identity_index.setdefault(identity, []).append(match)
                loose_key = _loose_media_name_key(raw_name)
                if loose_key:
                    loose_index.setdefault(loose_key, []).append(match)
                    loose_candidates.append((loose_key, match))
        self._candidates = candidates
        self._identity_index = identity_index
        self._loose_index = loose_index
        self._loose_candidates = loose_candidates
        return index


_default_resolver: StrmResolver | None = None


def get_default_strm_resolver() -> StrmResolver:
    global _default_resolver
    roots = tuple(_default_roots())
    if _default_resolver is None or _default_resolver.roots != roots:
        _default_resolver = StrmResolver(roots=roots)
    return _default_resolver


def poster_url_for_path(poster_path: str, *, api_prefix: str = "/admin/api/dedup") -> str:
    return f"{api_prefix}/poster?path={quote(poster_path, safe='')}"


def _default_roots() -> tuple[Path, ...]:
    raw = os.getenv("DEDUP_STRM_ROOTS") or os.getenv("DEDUP_STRM_ROOT") or "/media"
    parts = [part.strip() for chunk in raw.split(os.pathsep) for part in chunk.split(",")]
    return tuple(Path(part) for part in parts if part)


def _lookup_key_from_playback_url(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        split = urlsplit(raw)
    except ValueError:
        return _media_name_key(raw)
    if split.query:
        try:
            file_name = parse_qs(split.query).get("fileName", [""])[0]
        except ValueError:
            file_name = ""
        key = _media_name_key(file_name)
        if key:
            return key
    return _media_name_key(Path(split.path or raw).name)


def _playback_identity(value: str) -> str:
    """Return a stable playback identity without retaining authorization fields."""
    if artifact := native_artifact_id(value):
        return f"native:{artifact}"
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        query = parse_qs(urlsplit(raw).query)
    except ValueError:
        return ""
    file_id = str(query.get("fileId", [""])[0] or "").strip()
    if not file_id:
        return ""
    share_code = str(query.get("shareCode", [""])[0] or "").strip()
    return f"{share_code}:{file_id}"


def _loose_media_name_key_from_playback_url(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        split = urlsplit(raw)
    except ValueError:
        return _loose_media_name_key(raw)
    if split.query:
        try:
            file_name = parse_qs(split.query).get("fileName", [""])[0]
        except ValueError:
            file_name = ""
        key = _loose_media_name_key(file_name)
        if key:
            return key
    return _loose_media_name_key(Path(split.path or raw).name)


def _media_name_key(value: str) -> str:
    name = str(value or "").strip().lower()
    name = name.removesuffix(".strm")
    name = re.sub(r"\.(?:mkv|mp4|avi|wmv|mov|flv|m4v|ts|m2ts|webm|rmvb|rm|iso|bdmv)$", "", name, flags=re.IGNORECASE)
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", name)


def _loose_media_name_key(value: str) -> str:
    name = str(value or "").strip().lower()
    name = name.removesuffix(".strm")
    name = re.sub(r"\.(?:mkv|mp4|avi|wmv|mov|flv|m4v|ts|m2ts|webm|rmvb|rm|iso|bdmv)$", "", name, flags=re.IGNORECASE)
    year_match = re.search(r"(?:19|20)\d{2}", name)
    year = year_match.group(0) if year_match else ""
    prefix = name[: year_match.start()] if year_match else name
    cjk_title = "".join(re.findall(r"[\u4e00-\u9fff]+", prefix))
    if not cjk_title and year_match:
        suffix = name[year_match.end() :]
        suffix_parts = re.findall(r"[\u4e00-\u9fff]+", suffix)
        cjk_title = suffix_parts[0] if suffix_parts else ""
    episode = _episode_marker(name)
    if cjk_title and year:
        return f"{cjk_title}{year}{episode}"
    if cjk_title:
        return f"{cjk_title}{episode}" if episode else cjk_title
    return _media_name_key(name)


def _episode_marker(value: str) -> str:
    """提取 SxxExx 集号（小写规整）。剧集整部共用剧名+年份，loose key 不带集号会把
    整部剧所有集塌到同一个 strm（_prefer_path_match 取最短路径），故必须并入集号。"""
    match = re.search(r"s(\d{1,3})[\s._-]*e(\d{1,4})", str(value or ""), flags=re.IGNORECASE)
    if not match:
        return ""
    return f"s{int(match.group(1)):02d}e{int(match.group(2)):02d}"


def _iter_strm_paths(root: Path) -> list[Path]:
    try:
        result = subprocess.run(
            ["find", str(root), "-type", "f", "-name", "*.strm"],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return list(root.rglob("*.strm"))
    if result.returncode != 0:
        return list(root.rglob("*.strm"))
    return [Path(line) for line in result.stdout.splitlines() if line.strip()]


def _read_strm_target(strm_path: Path) -> str:
    try:
        with strm_path.open("r", encoding="utf-8", errors="ignore") as handle:
            return handle.read(8192).splitlines()[0].strip()
    except (OSError, IndexError):
        return ""


def _prefer_path_match(matches: list[StrmMatch], *, lookup_key: str = "") -> StrmMatch:
    if not lookup_key:
        return min(matches, key=lambda match: len(match.strm_path))

    def _score(match: StrmMatch) -> tuple[float, int]:
        candidate_key = _media_name_key(Path(match.strm_path).name.removesuffix(".strm"))
        similarity = SequenceMatcher(None, lookup_key, candidate_key).ratio()
        return similarity, -len(match.strm_path)

    return max(matches, key=_score)


def _with_poster(match: StrmMatch) -> StrmMatch:
    if match.poster_path is not None:
        return match
    return StrmMatch(strm_path=match.strm_path, poster_path=_find_poster(Path(match.strm_path)))


def _find_poster(strm_path: Path) -> str | None:
    directory = strm_path.parent
    media_root = next((candidate for candidate in (directory, *directory.parents) if _is_media_root_directory(candidate)), None)
    directories = [directory]
    if media_root is not None and media_root != directory:
        current = directory.parent
        while True:
            directories.append(current)
            if current == media_root:
                break
            current = current.parent

    for candidate_dir in directories:
        poster = _find_poster_in_directory(candidate_dir, strm_path if candidate_dir == directory else None)
        if poster:
            return poster
    return None


def _is_media_root_directory(directory: Path) -> bool:
    return bool(re.search(r"(?:\[tmdbid=\d+\]|\{tmdb[-_]?\d+\})", directory.name, flags=re.IGNORECASE))


def _find_poster_in_directory(directory: Path, strm_path: Path | None) -> str | None:
    for ext in _IMAGE_EXTS:
        candidate = directory / f"poster{ext}"
        if candidate.exists():
            return str(candidate)
    if strm_path is not None:
        for ext in _IMAGE_EXTS:
            candidate = directory / f"{strm_path.stem}-poster{ext}"
            if candidate.exists():
                return str(candidate)
    for pattern in ("*-poster.*", "folder.*", "cover.*"):
        for candidate in sorted(directory.glob(pattern)):
            if candidate.suffix.lower() in _IMAGE_EXTS:
                return str(candidate)
    return None


__all__ = [
    "StrmMatch",
    "StrmResolver",
    "get_default_strm_resolver",
    "poster_url_for_path",
]

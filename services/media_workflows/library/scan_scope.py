"""Which folders below the root a filtered library scan reads."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.library.parser import normalized_title, tmdb_tags

_FIELDS = frozenset({"directories", "via", "paths", "titles", "tmdb_id"})
_LEADING_GROUPS = re.compile(r"^(?:\s*(?:\[[^\]]*\]|【[^】]*】))+")
_MAX_ITEMS = 4096
_MAX_DEPTH = 64


def name_key(name: str) -> str:
    return unicodedata.normalize("NFKC", name).casefold()


def _invalid() -> MediaWorkflowError:
    return MediaWorkflowError("VALIDATION_ERROR", "扫描范围格式无效")


def _names(value) -> frozenset[str]:
    if not isinstance(value, list) or len(value) > _MAX_ITEMS or not all(isinstance(item, str) and item for item in value):
        raise _invalid()
    return frozenset(value)


def _path(value) -> tuple[str, ...]:
    if not isinstance(value, list) or not value or len(value) > _MAX_DEPTH or not all(isinstance(part, str) and part for part in value):
        raise _invalid()
    return tuple(name_key(part) for part in value)


@dataclass(frozen=True, slots=True)
class ScanFilter:
    """A filtered scan lists the root, the folders on the way to selected folders, and everything below a selected folder.

    A folder is selected by id (it already holds files of the work), by its name-key path below the root (where organizing
    puts the work), or by a name that belongs to the work: a TMDB tag equal to tmdb_id or, without a tag, a name that starts
    with one of the normalized titles. A one-character title only selects a folder with exactly that name.
    """

    directories: frozenset[str]
    via: frozenset[str]
    paths: frozenset[tuple[str, ...]]
    titles: frozenset[str]
    tmdb_id: int

    @classmethod
    def parse(cls, filters) -> ScanFilter | None:
        if filters is None or filters == {}:
            return None
        if not isinstance(filters, dict) or set(filters) != _FIELDS:
            raise _invalid()
        paths, tmdb_id = filters["paths"], filters["tmdb_id"]
        if not isinstance(paths, list) or len(paths) > _MAX_ITEMS or type(tmdb_id) is not int or tmdb_id <= 0:
            raise _invalid()
        return cls(
            _names(filters["directories"]),
            _names(filters["via"]),
            frozenset(_path(path) for path in paths),
            frozenset(title for title in map(normalized_title, _names(filters["titles"])) if title),
            tmdb_id,
        )

    def as_filters(self) -> dict:
        return {
            "directories": sorted(self.directories),
            "via": sorted(self.via),
            "paths": [list(path) for path in sorted(self.paths)],
            "titles": sorted(self.titles),
            "tmdb_id": self.tmdb_id,
        }

    def related(self, name: str) -> bool:
        tags = tmdb_tags(name)
        if tags:
            return self.tmdb_id in tags
        key = normalized_title(_LEADING_GROUPS.sub("", name))
        return any(key == title or len(title) > 1 and key.startswith(title) for title in self.titles)

    def selects(self, path: tuple[str, ...], file_id: str, name: str) -> bool:
        return file_id in self.directories or path in self.paths or self.related(name)

    def leads_to(self, path: tuple[str, ...], file_id: str) -> bool:
        return file_id in self.via or any(len(target) > len(path) and target[: len(path)] == path for target in self.paths)

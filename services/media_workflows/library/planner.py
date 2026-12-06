"""Freeze account-scoped organization actions from selected analysis evidence."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from pathlib import PurePosixPath
from string import Formatter
from typing import TYPE_CHECKING

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry, JobClaim, PlanAction
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.config import OrganizationConditions, OrganizationConfig, OrganizationRule, SubscriptionQuality
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.naming import BAD_NAME as _BAD_NAME
from services.media_workflows.library.naming import INTEGER_FIELDS as _INTEGER_FIELDS  # noqa: F401
from services.media_workflows.library.naming import TEMPLATE_INPUTS, format_episode_span, render_media_filename
from services.media_workflows.library.naming import render_segment as _render
from services.media_workflows.library.naming import segment as _segment
from services.media_workflows.library.parser import VIDEO_EXTENSIONS, extension, has_explicit_episode_marker, normalized_title, parse_media_name
from services.media_workflows.library.rename_templates import PRESETS, render_filename, source_date
from services.media_workflows.library.scan_scope import name_key
from services.media_workflows.library.verification import directory_entries
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.plans import PlanStore
from services.media_workflows.stores.plans import assert_plan_fresh as assert_plan_fresh

if TYPE_CHECKING:
    from domain.media_workflows.policies import QualityPolicy
    from services.media_workflows.stores.analysis import AnalysisStore

_SEASON_TEMPLATES = {
    "season_padded": "Season {season:02d}",
    "season_simple": "Season {season}",
    "chinese_season": "第{season}季",
    "short_padded": "S{season:02d}",
    "chinese_simple": "季{season}",
}


def _condition_matches(conditions: OrganizationConditions, canonical: dict) -> list[bool]:
    matches = []
    for field in ("genre_ids", "languages", "production_countries", "origin_countries"):
        expected = getattr(conditions, field)
        if not expected:
            continue
        evidence = (canonical.get("original_language"),) if field == "languages" else canonical.get(field) or ()
        if field == "genre_ids":
            matches.append(not set(expected).isdisjoint(evidence))
        else:
            matches.append(bool({name_key(code) for code in expected} & {name_key(code) for code in evidence if isinstance(code, str)}))
    if conditions.release_years:
        year = canonical.get("year")
        matches.append(type(year) is int and any(bounds.min_year <= year <= bounds.max_year for bounds in conditions.release_years))
    if conditions.title_keywords:
        titles = [name_key(canonical.get(field) or "") for field in ("title", "original_title")]
        matches.append(any(name_key(keyword) in title for keyword in conditions.title_keywords for title in titles))
    if conditions.tmdb_keywords:
        rows = canonical.get("tmdb_keywords") or ()
        values = {value for row in rows for value in (row["id"], name_key(row["name"]))}
        matches.append(any((name_key(keyword) if isinstance(keyword, str) else keyword) in values for keyword in conditions.tmdb_keywords))
    return matches


def _rule_matches(rule: OrganizationRule, media_type: str, canonical: dict, file_size: int | None, *, check_size: bool = True) -> bool:
    title = canonical.get("title", "")
    genres = canonical.get("genre_ids") or ()
    countries = {str(country).upper() for country in canonical.get("countries") or ()}
    language = str(canonical.get("original_language") or "").lower()
    year = canonical.get("year")
    keywords = canonical.get("keywords") or ()
    searchable = name_key(" ".join([title, canonical.get("original_title") or "", *(str(keyword) for keyword in keywords)]))
    return (
        rule.media_type in {None, media_type}
        and (not rule.genre_ids or bool(set(rule.genre_ids) & set(genres)))
        and (not rule.countries or any(country.upper() in countries for country in rule.countries))
        and (not rule.languages or any(candidate.lower() == language for candidate in rule.languages))
        and (rule.min_year is None or year is not None and year >= rule.min_year)
        and (rule.max_year is None or year is not None and year <= rule.max_year)
        and (not rule.keywords or any(name_key(keyword) in searchable for keyword in rule.keywords))
        and (not check_size or rule.min_file_bytes is None or file_size is not None and file_size >= rule.min_file_bytes)
        and (not check_size or rule.max_file_bytes is None or file_size is not None and file_size <= rule.max_file_bytes)
        and all(_condition_matches(rule.include, canonical))
        and all(all(_condition_matches(condition, canonical)) for condition in rule.additional_includes)
        and not any(_condition_matches(rule.exclude, canonical))
    )


def subscription_file_filter(config: OrganizationConfig, media_type: str, canonical: dict, configured: dict) -> dict:
    rule = next(
        (
            rule
            for rule in sorted(config.rules, key=lambda rule: (-rule.priority, rule.rule_id))
            if _rule_matches(rule, media_type, canonical, None, check_size=False)
        ),
        None,
    )
    result = dict(configured)
    if rule:
        for key, value in (("min_bytes", rule.min_file_bytes), ("max_bytes", rule.max_file_bytes)):
            if result.get(key) is None:
                result[key] = value
    return result


def organization_target(config: OrganizationConfig, match: dict, *, naming: dict, rename: bool, fallback_file_template: str | None = None) -> dict:
    canonical = match["evidence"].get("canonical") or {}
    media_type = match.get("media_type")
    if match["decision"] not in {"auto", "manual"} or media_type not in {"movie", "tv"} or not match.get("tmdb_id") or not canonical.get("title"):
        raise MediaWorkflowError("ANALYSIS_REVIEW_REQUIRED", "所选文件缺少已识别的作品身份")
    episodes = sorted({(item["season"], item["episode"]) for item in match["episodes"]})
    if media_type == "tv" and (not episodes or len({season for season, _ in episodes}) != 1):
        raise MediaWorkflowError("ANALYSIS_REVIEW_REQUIRED", "整理命名需要唯一季及明确集范围")
    season = episodes[0][0] if episodes else None
    episode_numbers = [episode for _, episode in episodes]
    episode_span = format_episode_span(season, episode_numbers) if season is not None else ""
    selected_rules = naming.get("rule_ids")
    candidates = sorted(config.rules, key=lambda rule: (-rule.priority, rule.rule_id))
    rule = next(
        (
            rule
            for rule in candidates
            if (selected_rules is None or rule.rule_id in selected_rules) and _rule_matches(rule, media_type, canonical, match["metadata"].get("size"))
        ),
        None,
    )
    original = match["metadata"]["name"]
    if not PurePosixPath(original).suffix:
        raise MediaWorkflowError("ORGANIZATION_NAMING_INVALID", "整理文件需要有扩展名")
    title = _BAD_NAME.sub(" ", unicodedata.normalize("NFKC", canonical["title"])).strip(" .")
    year = canonical.get("year")
    if media_type == "tv" and config.year_strategy == "season_year":
        year = (canonical.get("season_years") or {}).get(str(season), year)
    values = {
        "title": title,
        "year": year,
        "season": season,
        "episode": episode_numbers[0] if episode_numbers else None,
        "episode_end": episode_numbers[-1] if episode_numbers else None,
        "episode_span": episode_span,
        "original_name": PurePosixPath(original).stem,
        "extension": PurePosixPath(original).suffix,
        "media_type": media_type,
        "tmdb_id": match["tmdb_id"],
        "resolution": (match["evidence"].get("quality") or {}).get("resolution"),
        "video_codec": (match["evidence"].get("quality") or {}).get("video_codec"),
    }
    quality = {**parse_media_name(original).quality, **{key: value for key, value in (match["evidence"].get("quality") or {}).items() if value is not None}}
    values.update(
        {
            "resolution": quality.get("resolution"),
            "quality": quality.get("resolution"),
            "hdr": quality.get("hdr"),
            "source": quality.get("release_source"),
            "video_codec": quality.get("video_codec"),
            "codec": quality.get("video_codec"),
            "format": quality.get("video_codec"),
            "audio": quality.get("audio_codec"),
            "audio_codec": quality.get("audio_codec"),
            "language": None,
            "subtitle": None,
            "group": None,
            "episode_title": None,
            **source_date(original),
        }
    )
    default_title = _default_title(values)
    category, folder, absolute = _rule_folders(rule, values)
    season_folder = ""
    if media_type == "tv":
        season_template = rule.season_template if rule and rule.season_template is not None else _SEASON_TEMPLATES[config.season_directory_format]
        season_folder = _render(season_template, values, optional=True)
    extension = values["extension"]
    if rename:
        pattern = rule.file_template if rule else None
        template_id = rule.file_template_id if rule else None
        named_template = next((item for item in config.templates if item.template_id == template_id and item.media_type == media_type), None)
        if named_template:
            pattern = named_template.file_template
        pattern = pattern or config.active_filenames().get(media_type) or fallback_file_template
        pattern = pattern or ("{title}.{episode_span}{extension}" if media_type == "tv" else default_title + "{extension}")
        if template_id in PRESETS and named_template is None:
            name = _render_preset(template_id, values, match)
        else:
            name = render_media_filename(pattern, values, original)
        if PurePosixPath(name).suffix.casefold() != extension.casefold():
            name = _segment(name + extension)
    else:
        name = _segment(original)
    return {
        "rule_id": rule.rule_id if rule else None,
        "relative_path": "/".join(part for part in (category, folder, season_folder, name) if part),
        "cloud_absolute": absolute,
    }


def _default_title(values: dict) -> str:
    return "{title} ({year})" if values["year"] is not None else "{title}"


def _rule_folders(rule: OrganizationRule | None, values: dict) -> tuple[str, str, bool]:
    """The category path and title folder an organized file goes to, and whether the category starts at the cloud root."""
    folder = (
        _render_legacy_title(rule.title_template, values)
        if rule and rule.title_format == "mediahelp"
        else _render(rule.title_template if rule else _default_title(values), values)
    )
    category_path = rule.category_template if rule else ""
    absolute = category_path.startswith("/")
    category_parts = category_path[1:] if absolute else category_path
    category = "/".join(_render(part, values) for part in category_parts.split("/")) if category_parts else ""
    return category, folder, absolute


_WORK_FIELDS = frozenset({"title", "year", "season", "media_type", "tmdb_id"})


def _names_the_work_only(*templates: str) -> bool:
    try:
        return all(field is None or field in _WORK_FIELDS for template in templates for _, field, _, _ in Formatter().parse(template))
    except ValueError:
        return False


def _placing_rules(config: OrganizationConfig, media_type: str, canonical: dict) -> list[OrganizationRule | None]:
    """The rules that may place a file of this work while its size is unknown, in priority order; None is the default layout."""
    rules: list[OrganizationRule | None] = []
    for rule in sorted(config.rules, key=lambda rule: (-rule.priority, rule.rule_id)):
        if _rule_matches(rule, media_type, canonical, None, check_size=False):
            rules.append(rule)
            if rule.min_file_bytes is None and rule.max_file_bytes is None:
                return rules
    return [*rules, None]


def organization_folders(
    config: OrganizationConfig, media_type: str, canonical: dict, tmdb_id: int, seasons: Iterable[int | None]
) -> frozenset[tuple[str, ...]]:
    """Name-key paths, below the target root, of the title folders organizing may put this work in.

    A rule whose folder names depend on the file (its resolution, say) or whose category starts at the cloud root is left out.
    """
    title = _BAD_NAME.sub(" ", unicodedata.normalize("NFKC", canonical.get("title") or "")).strip(" .")
    if not title:
        return frozenset()
    placing = _placing_rules(config, media_type, canonical)
    rules = [rule for rule in placing if rule is None or _names_the_work_only(rule.title_template, rule.category_template)]
    folders = set()
    for season in (set(seasons) or {None}) if media_type == "tv" else {None}:
        year = canonical.get("year")
        if media_type == "tv" and config.year_strategy == "season_year":
            year = (canonical.get("season_years") or {}).get(str(season), year)
        values = {"title": title, "year": year, "season": season, "media_type": media_type, "tmdb_id": tmdb_id, "original_name": ""}
        for rule in rules:
            try:
                category, folder, absolute = _rule_folders(rule, values)
            except MediaWorkflowError as exc:
                if exc.code != "ORGANIZATION_NAMING_INVALID":
                    raise
                continue
            if not absolute:
                folders.add(tuple(name_key(part) for part in (*category.split("/"), folder) if part))
    return frozenset(folders)


def _render_preset(template_id: str, values: dict, match: dict) -> str:
    original = match["metadata"]["name"]
    quality = {**parse_media_name(original).quality, **{key: value for key, value in (match["evidence"].get("quality") or {}).items() if value is not None}}
    legacy_values = {
        **values,
        "season": values["season"] if values["season"] is not None else 1,
        "episode": values["episode"] or 1,
        "quality": quality.get("resolution"),
        "hdr": quality.get("hdr"),
        "source": quality.get("release_source"),
        "format": quality.get("video_codec"),
        "audio": quality.get("audio_codec"),
        **source_date(original),
        "group": None,
        "extension": values["extension"].lstrip("."),
    }
    try:
        return _segment(render_filename(PRESETS[template_id], legacy_values, original))
    except ValueError:
        raise MediaWorkflowError("ORGANIZATION_NAMING_INVALID", "所选重命名模板无法生成安全的文件名") from None


def _render_legacy_title(template: str, values: dict) -> str:
    try:
        title = render_filename(template, values, values["original_name"])
    except ValueError:
        raise MediaWorkflowError("ORGANIZATION_NAMING_INVALID", "旧标题格式无法生成安全的目录名") from None
    title = re.sub(r"\s+", " ", title)
    title = re.sub(r"^[-_|]\s*|\s*[-_|]$", "", title)
    title = re.sub(r"(\s*[-_|]\s*)+", lambda match: match[0][0], title)
    return _segment(title.strip())


def validate_organization_rules(rules: list[OrganizationRule]) -> None:
    if len(rules) > 400 or len({rule.rule_id for rule in rules}) != len(rules):
        raise MediaWorkflowError("VALIDATION_ERROR", "整理规则数量超限或规则 ID 重复")
    movie = {**TEMPLATE_INPUTS, "media_type": "movie", "season": None, "episode": None, "episode_end": None, "episode_span": ""}
    for rule in rules:
        if not re.fullmatch(r"[^/\\\x00-\x1f\x7f]{1,256}", rule.rule_id) or not rule.rule_id.strip():
            raise MediaWorkflowError("VALIDATION_ERROR", "整理规则 ID 无法作为路径参数使用")
        if rule.min_year is not None and rule.max_year is not None and rule.min_year > rule.max_year:
            raise MediaWorkflowError("VALIDATION_ERROR", "整理规则的最早年份不能晚于最迟年份")
        try:
            for values in [TEMPLATE_INPUTS] if rule.media_type == "tv" else [movie] if rule.media_type == "movie" else [movie, TEMPLATE_INPUTS]:
                if rule.category_template:
                    for part in rule.category_template.removeprefix("/").split("/") if rule.category_template != "/" else []:
                        _render(part, values)
                title_renderer = _render_legacy_title if rule.title_format == "mediahelp" else _render
                title_renderer(rule.title_template, values)
                if rule.file_template is not None:
                    render_media_filename(rule.file_template, values, "Original.S01E04.mkv")
            if rule.season_template is not None:
                _render(rule.season_template, TEMPLATE_INPUTS, optional=True)
        except MediaWorkflowError:
            raise MediaWorkflowError("VALIDATION_ERROR", "整理规则含有无法渲染的模板或不安全的目录") from None


def cloud_identity(entry: CloudEntry) -> dict:
    return {
        "binding_id": entry.binding_id,
        "file_id": entry.file_id,
        "parent_id": entry.parent_id,
        "name": entry.name,
        "is_dir": entry.is_dir,
        "size": entry.size,
        "sha1": entry.sha1,
    }


async def find_named(drive: MediaDrivePort, binding_id: str, parent_id: str, name: str) -> CloudEntry | None:
    cursor = None
    seen = set()
    found = None
    while True:
        page = await drive.list_page(binding_id, parent_id, cursor, 200)
        for entry in page.entries:
            if entry.binding_id != binding_id or entry.parent_id != parent_id:
                raise MediaWorkflowError("SCAN_INCOMPLETE", "115 目录返回跨账号或跨父目录的条目")
            if name_key(entry.name) == name_key(name):
                if found is not None:
                    raise MediaWorkflowError("PATH_CONFLICT", "115 目录存在无法区分的同名条目")
                found = entry
        cursor = page.next_cursor
        if cursor is None and page.complete:
            return found
        if cursor is None or cursor in seen:
            raise MediaWorkflowError("SCAN_INCOMPLETE", "115 目录分页不完整")
        seen.add(cursor)


def source_matches(actual: CloudEntry, expected: dict, *, copy: bool = False) -> bool:
    return (
        actual.binding_id == expected["binding_id"]
        and (actual.file_id != expected["file_id"] if copy else actual.file_id == expected["file_id"])
        and not actual.is_dir
        and actual.size == expected["size"]
        and (not expected.get("sha1") or (actual.sha1 or "").casefold() == expected["sha1"].casefold())
    )


async def verify_source(drive: MediaDrivePort, expected: dict) -> CloudEntry:
    try:
        actual = await drive.stat(expected["binding_id"], expected["file_id"])
    except MediaWorkflowError as exc:
        if exc.code != "NOT_FOUND":
            raise
        raise MediaWorkflowError("PLAN_STALE", "源文件已不存在") from exc
    if not source_matches(actual, expected) or (actual.parent_id, actual.name) != (expected["parent_id"], expected["name"]):
        raise MediaWorkflowError("PLAN_STALE", "源文件身份、内容或位置已经变化")
    return actual


async def safe_target_ancestry(drive, binding, target, source):
    visited = set()
    while len(visited) < 128 and target not in visited:
        if target == source:
            return False
        if target in {"0", "-11", "/"}:
            return True
        visited.add(target)
        folder = await drive.stat(binding, target)
        if (folder.binding_id, folder.file_id, folder.is_dir) != (binding, target, True):
            return False
        target = folder.parent_id
    return False


def directory_identity(entry):
    return {key: getattr(entry, key) for key in ("binding_id", "file_id", "parent_id", "name", "is_dir")}


async def freeze_source_directories(drive, binding, source_root, target, sources):
    if source_root in {"0", "-11", "/", ""} or not await safe_target_ancestry(drive, binding, target, source_root):
        return []
    directories = {}
    for source in sources:
        parent = source["parent_id"]
        ancestors = []
        while parent not in directories:
            if parent in {"0", "-11", "/", ""} or len(ancestors) >= 128 or len(directories) >= 5000:
                return []
            entry = await drive.stat(binding, parent)
            if (entry.binding_id, entry.file_id, entry.is_dir) != (binding, parent, True) or entry.parent_id == parent:
                return []
            if any(folder["file_id"] == parent for folder in ancestors):
                return []
            ancestors.append(directory_identity(entry))
            if parent == source_root:
                break
            parent = entry.parent_id
        for ancestor in reversed(ancestors):
            directories[ancestor["file_id"]] = ancestor
    return list(directories.values())


def residue_identity(entry):
    return {**cloud_identity(entry), "modified_at_ms": entry.modified_at_ms}


async def freeze_reviewed_residue(drive, binding, root, target, sources, video_extensions):
    if not await safe_target_ancestry(drive, binding, root["file_id"], target):
        return [], []
    pending = [(root, "")]
    folders, files = [], []
    seen = {root["file_id"]}
    selected = {item["file_id"] for item in sources}
    while pending:
        folder, prefix = pending.pop()
        folders.append(folder)
        async for child in directory_entries(drive, binding, folder["file_id"]):
            if child.file_id in seen or len(seen) >= 5000 or child.file_id in {"0", "-11", "/"}:
                return [], []
            seen.add(child.file_id)
            if child.file_id in selected:
                continue
            if not child.name or child.name in {".", ".."} or any(c in child.name for c in "/\\"):
                return [], []
            relative = prefix + child.name
            if child.is_dir:
                pending.append((directory_identity(child), relative + "/"))
            else:
                if extension(child.name) in video_extensions or not child.sha1:
                    return [], []
                actual = await drive.stat(binding, child.file_id)
                if residue_identity(actual) != residue_identity(child):
                    return [], []
                files.append({**residue_identity(child), "relative_path": relative})
    if not selected.issubset(seen):
        return [], []
    return folders, sorted(files, key=lambda item: item["relative_path"])


class _ActionList:
    def __init__(self, job_id: str, drive: MediaDrivePort, binding_id: str, root_id: str) -> None:
        self.job_id = job_id
        self.drive = drive
        self.binding_id = binding_id
        self.root_id = root_id
        self.actions: list[PlanAction] = []
        self.directories: dict[tuple[str, ...], tuple[str | None, str | None]] = {(root_id,): (root_id, None)}
        self.reserved: set[tuple] = set()

    def add(self, kind: str, ref: dict, before: dict, after: dict, *dependencies: str | None) -> str:
        ordinal = len(self.actions)
        action_id = f"action_{ordinal}"
        operation_key = "organize_" + hashlib.sha256(f"{self.job_id}:{action_id}".encode()).hexdigest()
        self.actions.append(
            PlanAction(
                action_id,
                kind,
                ref,
                before,
                {"target_root_id": self.root_id, **after},
                operation_key,
                ordinal,
                tuple(dict.fromkeys(d for d in dependencies if d)),
            )
        )
        return action_id

    async def directory(self, parts: tuple[str, ...]) -> tuple[str | None, str | None]:
        normalized = (self.root_id, *(name_key(part) for part in parts))
        self.directories.setdefault((self.root_id,), (self.root_id, None))
        if normalized not in self.directories:
            parent_id, parent_action = await self.directory(parts[:-1])
            existing = await find_named(self.drive, self.binding_id, parent_id, parts[-1]) if parent_id is not None else None
            if existing is not None:
                if not existing.is_dir or existing.name != parts[-1]:
                    raise MediaWorkflowError("PATH_CONFLICT", "目标目录与已有条目冲突")
                self.directories[normalized] = (existing.file_id, None)
            else:
                action = self.add(
                    "mkdir",
                    {"binding_id": self.binding_id},
                    {"parent_id": parent_id},
                    {"parent_id": parent_id, "parent_action_id": parent_action, "name": parts[-1], "relative_path": "/".join(parts)},
                    parent_action,
                )
                self.directories[normalized] = (None, action)
        return self.directories[normalized]

    async def reserve(self, parent_id: str | None, parent_action: str | None, name: str, reusable_id: str | None = None) -> None:
        key = (parent_id, parent_action, name_key(name))
        if key in self.reserved:
            raise MediaWorkflowError("PATH_CONFLICT", "多个所选文件要求相同目标")
        if parent_id is not None:
            existing = await find_named(self.drive, self.binding_id, parent_id, name)
            if existing is not None and existing.file_id != reusable_id:
                raise MediaWorkflowError("PATH_CONFLICT", "目标位置已存在同名条目")
        self.reserved.add(key)

    async def leaf(self, match: dict, source: dict, target: dict, mode: str, *, requires: str | None = None) -> str:
        self.root_id = target["target_root_id"]
        ref = {"binding_id": self.binding_id, "file_id": source["file_id"], "match_id": match["match_id"]}
        path = PurePosixPath(target["relative_path"])
        folder, name = path.parts[:-1], path.name
        if mode == "none":
            parent_id, parent_action = source["parent_id"], None
            target["relative_path"] = PurePosixPath(match["relative_path"]).with_name(name).as_posix()
        else:
            parent_id, parent_action = await self.directory(folder)
        same_parent = parent_id == source["parent_id"]
        await self.reserve(parent_id, parent_action, name, source["file_id"] if mode != "copy" and same_parent else None)
        after = {**target, "name": name, "parent_id": parent_id, "parent_action_id": parent_action, "final": True}

        source_action = None
        working_parent, working_parent_action = source["parent_id"], None
        if mode == "copy":
            stage_name = "_mw_stage_" + hashlib.sha256(f"{self.job_id}:{match['match_id']}".encode()).hexdigest()[:20]
            await self.reserve(self.root_id, None, stage_name)
            stage = self.add(
                "mkdir",
                {"binding_id": self.binding_id},
                {"parent_id": self.root_id},
                {"parent_id": self.root_id, "name": stage_name, "staging": True},
                requires,
            )
            working_parent, working_parent_action = None, stage
            source_action = self.add(
                "copy",
                ref,
                source,
                {**target, "parent_id": None, "parent_action_id": stage, "name": source["name"], "final": False},
                stage,
                requires,
            )

        needs_move = mode == "copy" or mode == "move" and not same_parent
        if source["name"] != name:
            if needs_move and mode != "copy":
                await self.reserve(working_parent, working_parent_action, name, source["file_id"])
            source_action = self.add(
                "rename",
                ref,
                source,
                {**after, "parent_id": working_parent, "parent_action_id": working_parent_action, "source_action_id": source_action, "final": not needs_move},
                source_action,
                requires,
            )
        if needs_move:
            return self.add("move", ref, source, {**after, "source_action_id": source_action}, parent_action, source_action, requires)
        return source_action or self.add("skip", ref, source, after, requires)


def media_quality_rank(match, policy):
    from application.usecases.media_workflows.subscription_lifecycle import quality_rank

    return quality_rank(
        {**match["metadata"], "quality": match["evidence"].get("quality") or parse_media_name(match["metadata"]["name"]).quality},
        policy,
        media_type=match["media_type"],
    )


type MediaSlot = tuple[str, int, int, int]


def media_slots(match) -> set[MediaSlot]:
    identity = (match["media_type"], match["tmdb_id"])
    return {(*identity, -1, -1)} if match["media_type"] == "movie" else {(*identity, item["season"], item["episode"]) for item in match["episodes"]}


@dataclass(frozen=True)
class ExistingMediaVersion:
    identity: dict
    rank: tuple[int, ...]
    slots: set[MediaSlot]

    def summary(self) -> dict:
        return {"identity": self.identity, "rank": self.rank}


def quality_replacements(slots: set[MediaSlot], existing: list[ExistingMediaVersion], rank: tuple[int, ...], *, force: bool = False) -> tuple[bool, list[dict]]:
    covered: set[MediaSlot] = set()
    replacements = []
    for version in existing:
        if not force and version.rank >= rank:
            covered.update(version.slots)
        elif version.slots <= slots:
            replacements.append(version.identity)
    return bool(slots and slots <= covered), replacements


async def _received_media_evidence(db, entry):
    row = await db.fetchone(
        """SELECT json_extract(a.before_json,'$.before') FROM mw_plans p JOIN mw_plan_actions a USING(plan_id)
           JOIN mw_operation_receipts r ON r.operation_key=a.operation_key ||
               CASE WHEN json_type(a.after_json,'$.replacement')='object' THEN ':final-name' ELSE ':move' END
           WHERE p.kind='share_receive' AND p.binding_id=? AND a.kind='receive' AND a.state='confirmed' AND r.state='confirmed'
             AND json_extract(r.receipt_json,'$.entry.file_id')=? AND json_extract(r.receipt_json,'$.entry.parent_id')=?
             AND json_extract(r.receipt_json,'$.entry.name')=? AND json_extract(r.receipt_json,'$.entry.size') IS ?
             AND json_extract(r.receipt_json,'$.entry.sha1') IS ?
             AND json_extract(a.before_json,'$.before.decision') IN ('auto','manual')
             AND json_extract(a.before_json,'$.before.tmdb_id') IS NOT NULL
           ORDER BY p.rowid DESC LIMIT 1""",
        (entry.binding_id, entry.file_id, entry.parent_id, entry.name, entry.size, entry.sha1),
    )
    return json.loads(row[0]) if row else None


def _filename_slots(entry, filename, parsed, match, titles, years, wanted) -> set[MediaSlot] | None:
    """Infer the slots of an unindexed file from its name; None means it belongs to another title."""
    identifiers = filename.explicit_tmdb_ids or parsed.explicit_tmdb_ids
    if identifiers and set(identifiers) != {match["tmdb_id"]}:
        return None
    named_match = normalized_title(parsed.title) in titles and (parsed.year is None or parsed.year in years)
    inherited_marker = not filename.title and parsed.explicit_tmdb_id == match["tmdb_id"]
    if filename.explicit_tmdb_id != match["tmdb_id"] and not (named_match or inherited_marker):
        return None
    if match["media_type"] == "tv":
        return {("tv", match["tmdb_id"], season, episode) for season, episode in parsed.season_episodes}
    if has_explicit_episode_marker(unicodedata.normalize("NFKC", PurePosixPath(entry.name).stem)):
        return None
    return wanted


async def existing_media_versions(db, drive, binding, parent, match, policy, *, parent_names=()) -> list[ExistingMediaVersion]:
    rows = []
    wanted = media_slots(match)
    identity = (match["media_type"], match["tmdb_id"])
    canonical = match["evidence"].get("canonical") or {}
    titles = {normalized_title(title) for field in ("title", "original_title") if (title := canonical.get(field))}
    years = {canonical.get("year")}
    if match["media_type"] == "tv":
        season_years = canonical.get("season_years") or {}
        years.update(season_years.get(str(season)) for _, _, season, _ in wanted)
    async for entry in directory_entries(drive, binding, parent):
        if entry.is_dir or entry.file_id == match.get("file_id") or extension(entry.name) not in VIDEO_EXTENSIONS:
            continue
        known = await db.fetchall(
            "SELECT media_type,tmdb_id,season,episode,match_id FROM mw_episode_files WHERE binding_id=? AND file_id=?", (binding, entry.file_id)
        )
        observed = {(item["media_type"], item["tmdb_id"], item["season"], item["episode"]) for item in known}
        filename = parse_media_name(entry.name)
        parsed = parse_media_name(entry.name, parent_names) if parent_names else filename
        evidence = parsed.quality
        if known and known[0]["match_id"]:
            saved = await db.fetchone("SELECT evidence_json FROM mw_media_matches WHERE match_id=?", (known[0]["match_id"],))
            if saved:
                evidence = json.loads(saved[0]).get("quality") or evidence
        if not observed or not evidence:
            received = await _received_media_evidence(db, entry)
            if received:
                observed = observed or media_slots(received)
                evidence = evidence or received.get("quality")
        if not observed:
            observed = _filename_slots(entry, filename, parsed, match, titles, years, wanted)
            if observed is None:
                continue
        if (
            observed.isdisjoint(wanted)
            or len(wanted) == 1
            and not observed <= wanted
            or any(slot[:2] != identity for slot in observed)
            or filename.explicit_tmdb_ids
            and set(filename.explicit_tmdb_ids) != {match["tmdb_id"]}
        ):
            continue
        old = {"metadata": cloud_identity(entry), "media_type": match["media_type"], "evidence": {"quality": evidence}}
        rows.append(
            ExistingMediaVersion(
                identity={**cloud_identity(entry), "pickcode": entry.pickcode, "modified_at_ms": entry.modified_at_ms},
                rank=media_quality_rank(old, policy),
                slots=observed,
            )
        )
    return rows


async def replacement_artifacts(db, old_files):
    artifacts = []
    for entry in old_files:
        rows = await db.fetchall(
            """SELECT a.*,p.options_json,p.cloud_root_id,p.output_root FROM mw_artifacts a JOIN mw_strm_profiles p USING(profile_id)
               WHERE a.binding_id=? AND a.file_id=? AND a.state='committed'""",
            (entry["binding_id"], entry["file_id"]),
        )
        for row in rows:
            profile = {
                **json.loads(row["options_json"]),
                "profile_id": row["profile_id"],
                "binding_id": row["binding_id"],
                "cloud_root_id": row["cloud_root_id"],
                "output_root": row["output_root"],
            }
            artifacts.append(
                {
                    "profile": profile,
                    "file_id": entry["file_id"],
                    "before": {key: row[key] for key in ("artifact_id", "relative_path", "content_sha256", "revision")},
                }
            )
    return artifacts


@dataclass
class _OrganizeBuild:
    """Frozen request facts and running results while one organization plan is assembled."""

    claim: JobClaim
    binding_id: str
    target_root_id: str
    operation_mode: str
    naming: dict
    rename: bool
    config: OrganizationConfig
    policy: QualityPolicy
    forced: set
    subscription_id: str | None
    output: _ActionList
    conflicts: list = dataclass_field(default_factory=list)
    sources: list = dataclass_field(default_factory=list)
    replacements: list = dataclass_field(default_factory=list)
    primary_targets: dict = dataclass_field(default_factory=dict)
    reserved_slots: set = dataclass_field(default_factory=set)


class OrganizationPlanner:
    def __init__(self, analyses: AnalysisStore, plans: PlanStore, drive: MediaDrivePort, jobs: JobStore) -> None:
        self.analyses = analyses
        self.plans = plans
        self.drive = drive
        self.jobs = jobs

    async def _existing_versions(self, output, match, target, policy):
        folder = PurePosixPath(target["relative_path"]).parts[:-1]
        parent, _ = await output.directory(folder)
        if parent is None:
            return []
        return await existing_media_versions(self.plans.db, self.drive, output.binding_id, parent, match, policy, parent_names=folder)

    async def handle(self, execution: JobExecution) -> JobOutcome:
        request = execution.job["input"]
        plan_id = await self.build_plan(
            execution.claim,
            request["analysis_id"],
            request["analysis_revision"],
            request["selection"],
            request["target_root_id"],
            request["naming"],
            request["rename"],
            request["operation_mode"],
        )
        return JobOutcome("succeeded", {"plan_id": plan_id})

    async def build_plan(
        self,
        claim: JobClaim,
        analysis_id: str,
        analysis_revision: int,
        selection: dict,
        target_root_id: str,
        naming: dict,
        rename: bool,
        operation_mode: str,
    ) -> str:
        job = await self.jobs.execution_details(claim)
        request = job["input"]
        async with self.plans.db.transaction() as tx:
            stored_job = await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            if existing := await tx.fetchone("SELECT plan_id FROM mw_plans WHERE job_id=? AND kind='organize'", (claim.job_id,)):
                return existing["plan_id"]
            analysis = await tx.fetchone(
                """SELECT a.revision,a.state,s.snapshot_id,s.binding_id,s.root_id FROM mw_analyses a JOIN mw_snapshots s ON s.snapshot_id=a.snapshot_id
                    JOIN mw_jobs j ON j.job_id=a.job_id WHERE a.analysis_id=? AND j.owner_key=?""",
                (analysis_id, stored_job["owner_key"]),
            )
            if analysis is None or analysis["revision"] != analysis_revision or analysis["state"] != "complete":
                raise MediaWorkflowError("PLAN_STALE", "整理所用分析已变化，请重新预览")
            matches = request.get("matches")
            if matches is None:
                matches = await self.analyses.freeze_selection(analysis_id, analysis_revision, selection, tx=tx)
            config_revision = stored_job["config_revision"]
        config = OrganizationConfig.model_validate(job["config_snapshot"].get("organization", {}))
        policy = SubscriptionQuality.model_validate(job["config_snapshot"].get("subscription_defaults", {}).get("quality", {})).at_revision(config_revision)
        parent = (
            await self.plans.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=? AND kind='subscription.run'", (job["parent_job_id"],))
            if job["parent_job_id"]
            else None
        )
        parent_input = json.loads(parent[0]) if parent else {}
        if parent_subscription := parent_input.get("subscription"):
            policy = SubscriptionQuality.model_validate(parent_subscription["policy"]["quality"]).at_revision(parent_subscription["revision"])
        forced = set((parent_input.get("refetch") or {}).get("excluded_file_ids", []))
        subscription_id = parent_input.get("subscription_id")
        binding_id = analysis["binding_id"]
        await self.drive.verify_binding(binding_id)
        root = await self.drive.stat(binding_id, target_root_id)
        if (root.binding_id, root.file_id, root.is_dir) != (binding_id, target_root_id, True):
            raise MediaWorkflowError("VALIDATION_ERROR", "整理目标必须是相同绑定内的目录")

        build = _OrganizeBuild(
            claim,
            binding_id,
            target_root_id,
            operation_mode,
            naming,
            rename,
            config,
            policy,
            forced,
            subscription_id,
            _ActionList(claim.job_id, self.drive, binding_id, target_root_id),
        )
        ordered = sorted(
            matches,
            key=lambda match: (match["evidence"].get("kind") == "subtitle", tuple(-value for value in media_quality_rank(match, policy)), match["match_id"]),
        )
        await self._plan_matches(build, ordered)
        cleanup, cleanup_files, cleanup_mode = await self._source_cleanup(build, job, analysis)
        sources, replacements, conflicts, output = build.sources, build.replacements, build.conflicts, build.output
        async with self.plans.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            current = await tx.fetchone("SELECT revision FROM mw_analyses WHERE analysis_id=?", (analysis_id,))
            if current["revision"] != analysis_revision:
                raise MediaWorkflowError("PLAN_STALE", "整理所用分析已变化，请重新预览")
            return await self.plans.create_in(
                tx,
                job_id=claim.job_id,
                kind="organize",
                binding_id=binding_id,
                config_revision=config_revision,
                inputs={
                    "analysis_revision": analysis_revision,
                    "selection": selection,
                    "target_root_id": target_root_id,
                    "naming": naming,
                    "operation_mode": operation_mode,
                    "rename": rename,
                    "sources": sources,
                    "replacements": replacements,
                    "source_cleanup": cleanup,
                    "source_cleanup_mode": cleanup_mode,
                    "source_cleanup_files": cleanup_files,
                    "selected_match_ids": [match["match_id"] for match in matches],
                    "task_timeout_seconds": request.get("task_timeout_seconds"),
                },
                snapshot_id=analysis["snapshot_id"],
                analysis_id=analysis_id,
                conflicts=conflicts,
                actions=output.actions,
            )

    async def _plan_matches(self, build: _OrganizeBuild, ordered: list) -> None:
        for match in ordered:
            try:
                if match["binding_id"] != build.binding_id:
                    raise MediaWorkflowError("PLAN_STALE", "源文件不属于当前绑定")
                source = cloud_identity(await verify_source(self.drive, match["metadata"]))
                plan_match = self._plan_subtitle if match["evidence"].get("kind") == "subtitle" else self._plan_primary
                if await plan_match(build, match, source):
                    build.sources.append(source)
            except MediaWorkflowError as exc:
                if exc.code not in {"PLAN_STALE", "PATH_CONFLICT", "ORGANIZATION_NAMING_INVALID", "ANALYSIS_REVIEW_REQUIRED"}:
                    raise
                build.conflicts.append({"match_id": match["match_id"], "file_id": match["file_id"], "code": exc.code})

    async def _plan_subtitle(self, build: _OrganizeBuild, match: dict, source: dict) -> bool:
        """Place a subtitle next to its planned primary video; False means it was only recorded as skipped."""
        output = build.output
        primary = build.primary_targets.get(match["evidence"].get("companion_match_id"))
        if primary is None:
            output.add(
                "skip",
                {"binding_id": build.binding_id, "file_id": source["file_id"]},
                source,
                {"relative_path": match["relative_path"], "reason_code": "SUBTITLE_PRIMARY_UNSELECTED"},
            )
            return False
        primary_target, primary_name, action_id = primary
        after = PurePosixPath(primary_target["relative_path"])
        subtitle_name = source["name"]
        stem = PurePosixPath(primary_name).stem
        if not subtitle_name.casefold().startswith(stem.casefold() + "."):
            raise MediaWorkflowError("ANALYSIS_REVIEW_REQUIRED", "字幕名称与选择的主视频不匹配")
        name = _segment(after.stem + subtitle_name[len(stem) :]) if build.rename else _segment(subtitle_name)
        target = {**primary_target, "relative_path": after.with_name(name).as_posix()}
        await output.leaf(match, source, target, build.operation_mode, requires=action_id)
        return True

    async def _plan_primary(self, build: _OrganizeBuild, match: dict, source: dict) -> bool:
        """Plan a video into its organized target; False means it was only recorded as skipped."""
        output, binding_id, operation_mode, policy = build.output, build.binding_id, build.operation_mode, build.policy
        target = organization_target(build.config, match, naming=build.naming, rename=build.rename)
        target["target_root_id"] = "0" if target["cloud_absolute"] and operation_mode != "none" else build.target_root_id
        target_root = await self.drive.stat(binding_id, target["target_root_id"])
        if (target_root.binding_id, target_root.file_id, target_root.is_dir) != (binding_id, target["target_root_id"], True):
            raise MediaWorkflowError("PLAN_STALE", "分类目标根目录身份发生变化")
        slots = media_slots(match)
        if operation_mode != "none" and slots and slots <= build.reserved_slots:
            output.add(
                "skip",
                {"binding_id": binding_id, "file_id": source["file_id"]},
                source,
                {
                    "relative_path": target["relative_path"],
                    "reason_code": "QUALITY_BATCH_DUPLICATE",
                    "winner_rank": list(media_quality_rank(match, policy)),
                },
            )
            return False
        output.root_id = target["target_root_id"]
        previous = await self._existing_versions(output, match, target, policy) if operation_mode != "none" else []
        new_rank = media_quality_rank(match, policy)
        replaceable = [entry for entry in previous if entry.slots <= slots]
        forced_replacement = bool(replaceable and all(entry.identity["file_id"] in build.forced for entry in replaceable))
        covered, old_files = quality_replacements(slots, previous, new_rank, force=forced_replacement)
        if covered:
            output.add(
                "skip",
                {"binding_id": binding_id, "file_id": source["file_id"]},
                source,
                {
                    "relative_path": target["relative_path"],
                    "reason_code": "QUALITY_NOT_BETTER",
                    "candidate_rank": list(new_rank),
                    "existing": [entry.summary() for entry in previous],
                },
            )
            build.reserved_slots.update(slots)
            return False
        if old_files and build.forced and not forced_replacement:
            raise MediaWorkflowError("PLAN_STALE", "规范文件夹还有重找范围以外的旧版本")
        final_target = dict(target)
        path = PurePosixPath(target["relative_path"])
        if old_files and (not build.subscription_id or forced_replacement or any(old["name"] == path.name for old in old_files)):
            from services.media_workflows.subscriptions.refetch import RefetchRenames

            target = {
                **target,
                "relative_path": path.with_name(RefetchRenames.temporary_name(path.name, build.claim.job_id + match["match_id"])).as_posix(),
            }
        action_id = await output.leaf(match, source, target, operation_mode)
        if old_files:
            build.replacements.append(
                {
                    "new_action_id": action_id,
                    "match_id": match["match_id"],
                    "old_files": old_files,
                    "target": final_target,
                    "rank": list(new_rank),
                    "artifacts": await replacement_artifacts(self.plans.db, old_files),
                    "subscription_id": build.subscription_id,
                    "defer_cleanup": bool(build.subscription_id) or forced_replacement,
                }
            )
        if old_files:
            action = output.actions[-1]
            output.actions[-1] = replace(
                action,
                after={
                    **action.after,
                    "replacement": {"old_files": old_files, "destination": final_target["relative_path"], "rank": list(new_rank)},
                },
            )
        build.reserved_slots.update(slots)
        build.primary_targets[match["match_id"]] = (target, source["name"], action_id)
        return True

    async def _source_cleanup(self, build: _OrganizeBuild, job: dict, analysis) -> tuple[list | None, list, str]:
        """Freeze the source folders a move may clean up afterwards: (folders, reviewed residue files, mode)."""
        cleanup = None
        cleanup_files = []
        cleanup_mode = "empty_only"
        binding_id, target_root_id, sources, config = build.binding_id, build.target_root_id, build.sources, build.config
        if build.operation_mode == "move" and sources and not build.conflicts:
            cleanup = await freeze_source_directories(self.drive, binding_id, analysis["root_id"], target_root_id, sources)
            if (
                config.delete_source_directory
                and config.source_cleanup_mode == "reviewed_nonvideo"
                and not job["parent_job_id"]
                and job["context"]["origin"] == "admin_api"
            ):
                cleanup_mode = "reviewed_nonvideo"
                if cleanup:
                    filters = job["config_snapshot"].get("subscription_defaults", {}).get("file_filter", {})
                    video_extensions = VIDEO_EXTENSIONS.union(ext.lstrip(".").casefold() for ext in filters.get("extensions") or ())
                    cleanup, cleanup_files = await freeze_reviewed_residue(self.drive, binding_id, cleanup[0], target_root_id, sources, video_extensions)
        return cleanup, cleanup_files, cleanup_mode

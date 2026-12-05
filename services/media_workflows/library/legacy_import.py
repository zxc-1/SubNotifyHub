"""Preview sanitized legacy definitions and commit idempotently into native stores."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, InvalidOperation
from pathlib import Path
from sqlite3 import IntegrityError
from urllib.parse import parse_qs, urlsplit

from pydantic import TypeAdapter, ValidationError

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobClaim
from services.media_workflows.config import LegacyQualityScoring, ServiceUrl, ValidationBudgetOverride
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.legacy_import_report import (
    PROFILE_TARGETS,
    QUALITY_EXCLUSION_FIELDS,
    SOURCE_ALIASES,
    SUBSCRIPTION_TARGETS,
    channel_imports,
    definition_reports,
    import_warnings,
    legacy_quality_exclusions,
)
from services.media_workflows.search.normalizer import classify_resource
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.events import timestamp
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.plans import DEFAULT_TTL_MS, assert_plan_fresh
from services.media_workflows.stores.schedules import CronSchedule, ScheduleStore
from services.media_workflows.stores.secrets import SecretsStore
from services.media_workflows.stores.strm import StrmProfile, StrmStore
from services.media_workflows.stores.subscriptions import SubscriptionStore
from services.media_workflows.strm.paths import relative_parts, safe_output_path
from services.media_workflows.subscriptions.selection import normalize_selection

_OWNER = "library:default"
_PREVIEW_STEP = "legacy_preview"
_SUPPORTED_SOURCES = {"tg_public", "tg_private", "pansou", "re0", "dian115", "crawler", "manual"}
_BASE_URL = TypeAdapter(ServiceUrl)
_PLAYBACK_PARAMETERS = {"file_id": "fid", "pickcode": "pickcode", "account": "uid"}
_FORBIDDEN = {
    name.replace("_", "")
    for name in (
        "password",
        "passwd",
        "receive_code",
        "pickcode",
        "cookie",
        "cloud115_cookie",
        "token",
        "access_token",
        "refresh_token",
        "api_key",
        "api_hash",
        "app_key",
        "session",
        "session_string",
        "client_secret",
        "authorization",
        "tracker",
        "passkey",
    )
}


def _credential_field(name: str) -> bool:
    return name.casefold().replace("-", "").replace("_", "") in _FORBIDDEN


def canonical_digest(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _list(value) -> list:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return list(value) if isinstance(value, (list, tuple)) else []


def _gib(value, *, upper: bool = False) -> int | None:
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0:
            raise ValueError
        return int((amount * (2**30)).to_integral_value(rounding=ROUND_FLOOR if upper else ROUND_CEILING))
    except (InvalidOperation, ValueError) as exc:
        raise MediaWorkflowError("VALIDATION_ERROR", "旧文件大小或容量无法转换") from exc


def _sources(value, warnings: list[dict]) -> list[str] | None:
    if value is None:
        return None
    result = []
    for raw in _list(value):
        if not isinstance(raw, str):
            raise MediaWorkflowError("VALIDATION_ERROR", "旧搜索来源不合法")
        source = raw.casefold()
        if source == "nullbr":
            warnings.append({"code": "SOURCE_REMOVED", "source": "nullbr"})
            continue
        for name in SOURCE_ALIASES.get(source, (source,)):
            if name not in _SUPPORTED_SOURCES:
                warnings.append({"code": "SOURCE_UNSUPPORTED", "source": name})
            elif name not in result:
                result.append(name)
    return result


def _import_target(row: dict, binding_mapping: dict) -> tuple[str, str]:
    binding_id = binding_mapping.get(row.get("cloud_account_id"))
    if not isinstance(binding_id, str) or not binding_id or not str(row.get("root_id") or "") and row.get("root_id") != 0:
        raise MediaWorkflowError("LEGACY_MAPPING_REQUIRED", "旧订阅缺少明确的绑定或目标目录")
    if type(row.get("tmdb_id")) is not int or row["tmdb_id"] < 1 or not isinstance(row.get("title"), str) or not row["title"].strip():
        raise MediaWorkflowError("VALIDATION_ERROR", "旧订阅缺少有效媒体身份")
    variant = row.get("variant") or "default"
    if not isinstance(variant, str):
        raise MediaWorkflowError("VALIDATION_ERROR", "旧订阅版本名不合法")
    return binding_id, variant


def _check_legacy_preferences(row: dict) -> None:
    if row.get("quality_preference") not in (None, "", "auto"):
        raise MediaWorkflowError("LEGACY_QUALITY_PREFERENCE_REQUIRES_REVIEW", "旧画质偏好需要明确映射后导入")
    language = row.get("language_preference")
    if language not in (None, ""):
        if not isinstance(language, str) or re.fullmatch(r"[a-zA-Z]{2,3}(?:[-_][a-zA-Z0-9]{2,8}){0,3}", language) is None:
            raise MediaWorkflowError("VALIDATION_ERROR", "旧语言偏好格式不合法")


def _review_warnings(row: dict, warnings: list[dict]) -> None:
    if any(field in row for field in ("min_file_size", "max_file_size")):
        warnings.append({"code": "LEGACY_SIZE_UNIT_UNKNOWN"})
    mappings = row.get("episode_mapping_rules", row.get("auto_episode_mappings"))
    if mappings:
        warnings.append({"code": "EPISODE_MAPPING_REQUIRES_REVIEW", "rules": mappings})
    if row.get("manual_sources"):
        warnings.append({"code": "MANUAL_SOURCE_REBIND_REQUIRED", "count": len(row["manual_sources"])})


def _legacy_quality(row: dict, warnings: list[dict]) -> dict:
    priority = row.get("quality_priority") or {}
    if not isinstance(priority, dict):
        raise MediaWorkflowError("VALIDATION_ERROR", "旧质量评分配置格式不合法")
    exclusions = _list(row.get("excluded_keywords", row.get("exclude_keywords")))
    for field, component in QUALITY_EXCLUSION_FIELDS.items():
        labels, _ = legacy_quality_exclusions(row.get(field), component)
        exclusions.extend(labels)
        labels, requires_review = legacy_quality_exclusions(priority.get(field), component)
        exclusions.extend(labels)
        if requires_review:
            warnings.append({"code": "LEGACY_QUALITY_EXCLUSION_REQUIRES_REVIEW"})
    quality = {
        "excluded_keywords": list(dict.fromkeys(exclusions)),
        "preferred_hdr": _list(priority.get("hdr")),
        "preferred_video_codecs": _list(priority.get("video_codec", priority.get("codec"))),
    }
    if "quality_preference" in row:
        quality["min_resolution"] = None
    if priority:
        aliases = {"hdr": "hdr_priority", "codec": "codec_priority", "video_codec": "codec_priority", "resolution": "resolution_priority"}
        scoring = {aliases.get(key, key): value for key, value in priority.items() if key not in QUALITY_EXCLUSION_FIELDS}
        try:
            quality["legacy_scoring"] = LegacyQualityScoring.model_validate(scoring).model_dump(mode="json")
        except ValidationError:
            warnings.append({"code": "LEGACY_QUALITY_PRIORITY_REQUIRES_REVIEW"})
    return quality


def normalize_import_subscription(row: dict, binding_mapping: dict) -> dict:
    binding_id, variant = _import_target(row, binding_mapping)
    media_type = row.get("media_type")
    seasons = row.get("selected_seasons") or []
    selection = normalize_selection(
        media_type,
        {
            "mode": "explicit" if seasons else "all",
            "seasons": seasons,
            "include_specials": bool(row.get("include_specials")),
            "episode_ranges": row.get("episode_ranges", row.get("season_ranges")) or {},
        },
    )
    warnings = []
    _check_legacy_preferences(row)
    _review_warnings(row, warnings)
    extensions = ["." + item.lower().lstrip(".") for item in _list(row.get("video_extensions"))]
    minimum, maximum = _gib(row.get("min_file_size_gb")), _gib(row.get("max_file_size_gb"), upper=True)
    if minimum is not None and maximum is not None and minimum > maximum:
        raise MediaWorkflowError("VALIDATION_ERROR", "旧文件大小上下限不一致")
    capacity = _gib(row.get("min_free_space_gb"))
    quality = _legacy_quality(row, warnings)
    keywords = list(dict.fromkeys(_list(row.get("search_keywords"))))
    if len(keywords) > 5 or any(not isinstance(keyword, str) or len(keyword) > 100 for keyword in keywords):
        raise MediaWorkflowError("VALIDATION_ERROR", "旧订阅搜索关键词超过原生边界")
    budget = {
        name: row[field]
        for field, name in {
            "max_validate_links": "max_attempted",
            "max_valid_links": "max_valid_discovered",
            "validate_interval": "interval_seconds",
        }.items()
        if field in row
    }
    _validation_budget(budget)
    policy = {
        "file_filter": {
            "extensions": list(dict.fromkeys(extensions)) if row.get("video_extensions") is not None else None,
            "min_bytes": minimum,
            "max_bytes": maximum,
        },
        "space_guard": {"enabled": capacity is not None, "min_free_bytes": capacity or 0},
        "quality": quality,
        "search_keywords": keywords,
        "search_sources": _sources(row.get("search_sources"), warnings),
        "enable_rapid": False,
    }
    return {
        "media_type": media_type,
        "tmdb_id": row["tmdb_id"],
        "title": row["title"],
        "display_name": row.get("custom_name"),
        "variant": variant,
        "selection": selection,
        "policy": policy,
        "target": {"binding_id": binding_id, "root_id": str(row["root_id"])},
        "lifecycle": "paused",
        "schedule": {"enabled": False, "cron": "0 */6 * * *", "timezone": "Asia/Shanghai"},
        "warnings": warnings,
        "validation_budget": budget,
    }


def _validation_budget(value: dict) -> dict:
    try:
        return ValidationBudgetOverride.model_validate(value).model_dump(exclude_none=True)
    except ValidationError:
        raise MediaWorkflowError("VALIDATION_ERROR", "旧订阅验链预算不合法") from None


def _utc_points(clock: CronSchedule, start_ms: int) -> tuple[list[int], bool]:
    points = []
    for _ in range(6):
        point = clock.next_after(start_ms)
        if point is None:
            return points, True
        points.append(point)
        start_ms = point
    return points, False


def compare_legacy_cron(
    expression: str,
    timezone: str | None,
    *,
    start_ms: int,
    native_expression: str | None = None,
    native_timezone: str | None = None,
    native_tick_seconds: int = 5,
) -> dict:
    result = {
        "original_cron": expression,
        "original_timezone": timezone,
        "native_cron": native_expression or expression,
        "native_timezone": native_timezone or timezone,
        "equivalent": False,
        "original_utc": [],
        "native_utc": [],
        "exhausted": False,
    }
    if not timezone:
        return {**result, "reason": "LEGACY_TIMEZONE_REQUIRED"}
    try:
        legacy, legacy_done = _utc_points(CronSchedule(expression, timezone), start_ms)
        supported, supported_done = _utc_points(CronSchedule(result["native_cron"], result["native_timezone"]), start_ms)
    except MediaWorkflowError:
        return {**result, "reason": "LEGACY_CRON_INVALID"}
    equal = legacy[:5] == supported[:5] and (len(legacy) >= 5 or legacy_done == supported_done)
    precision = all(right - left >= native_tick_seconds * 1000 for left, right in zip(legacy, legacy[1:], strict=False))
    reason = "LEGACY_CRON_DIFFERENT" if not equal else "LEGACY_CRON_PRECISION" if not precision else "NO_FUTURE_OCCURRENCES" if not legacy else None
    return {
        **result,
        "equivalent": equal and precision,
        "original_utc": [timestamp(point) for point in legacy[:5]],
        "native_utc": [timestamp(point) for point in supported[:5]],
        "exhausted": legacy_done and supported_done,
        "reason": reason,
    }


def validate_legacy_payload(payload: dict) -> None:
    if not isinstance(payload.get("source_instance_id"), str) or not payload["source_instance_id"].strip():
        raise MediaWorkflowError("VALIDATION_ERROR", "必须指定旧来源实例")
    try:
        if len(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()) > 5 * 1024 * 1024:
            raise MediaWorkflowError("VALIDATION_ERROR", "导入预览最大 5 MiB")
    except (ValueError, TypeError, RecursionError) as exc:
        raise MediaWorkflowError("VALIDATION_ERROR", "旧导出格式不合法") from exc
    rows = [payload.get(key, []) for key in ("subscriptions", "strm_profiles", "legacy_artifacts", "tg_channels")]
    if any(not isinstance(section, list) or any(not isinstance(row, dict) for row in section) for section in rows) or sum(map(len, rows)) > 1000:
        raise MediaWorkflowError("VALIDATION_ERROR", "导入预览最多接受 1000 条对象")
    if not isinstance(payload.get("binding_mapping", {}), dict):
        raise MediaWorkflowError("VALIDATION_ERROR", "旧绑定映射格式不合法")
    _reject_embedded_credentials(payload)


def _reject_embedded_credentials(payload: dict) -> None:
    playback = payload.get("legacy_playback", {})
    parameter_names = playback.get("query_parameters") if isinstance(playback, dict) else None
    pending = [payload]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            if any(
                _credential_field(key) and child not in (None, "")
                for key, child in value.items()
                if not (value is parameter_names and key in {"pickcode", "file_id"})
            ):
                raise MediaWorkflowError("VALIDATION_ERROR", "旧导出不能包含账号或链接凭据")
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, str) and ("://" in value or value.startswith("magnet:")):
            try:
                parsed = urlsplit(value)
            except ValueError:
                # A malformed instance base with no credential-bearing URL components is a reportable declaration error.
                if (
                    isinstance(playback, dict)
                    and value == playback.get("base_url")
                    and not value.casefold().startswith("magnet:")
                    and not any(c in value for c in "@?#")
                ):
                    continue
                raise MediaWorkflowError("VALIDATION_ERROR", "旧导出含无法检查凭据的地址") from None
            if (
                parsed.username
                or parsed.password
                or parsed.scheme == "magnet"
                or any(_credential_field(name) for component in (parsed.query, parsed.fragment) for name in parse_qs(component))
            ):
                raise MediaWorkflowError("VALIDATION_ERROR", "旧导出不能包含带凭据的地址")


def _playback_issue(playback: dict, source: str) -> str | None:
    if not isinstance(playback, dict) or not playback.get("base_url"):
        return "base_url"
    if playback.get("source_instance_id", source) != source:
        return "source_instance_id"
    try:
        _BASE_URL.validate_python(playback["base_url"], strict=True)
    except ValidationError:
        return "base_url"
    if playback.get("account_id") is not None and not isinstance(playback["account_id"], str):
        return "account_id"
    parameters = playback.get("query_parameters", {})
    if not isinstance(parameters, dict) or parameters.keys() - _PLAYBACK_PARAMETERS.keys():
        return "query_parameters"
    names = (_PLAYBACK_PARAMETERS | parameters).values()
    if any(not isinstance(name, str) or not name.strip() for name in names) or len(set(names)) != len(names):
        return "query_parameters"
    return None


def _artifact_issue(row: dict, source: str, matches: Counter) -> str | None:
    if row.get("source_instance_id", source) != source:
        return "source_instance_id"
    for key in ("binding_id", "file_id", "relative_path"):
        if not isinstance(row.get(key), str) or not row[key].strip():
            return key
    relative = row["relative_path"]
    if not relative.casefold().endswith(".strm") or matches[row["binding_id"], relative] > 1:
        return "relative_path"
    try:
        relative_parts(relative)
    except MediaWorkflowError:
        return "relative_path"
    digest = row.get("content_sha256")
    if digest not in (None, "") and (not isinstance(digest, str) or re.fullmatch(r"[a-f0-9]{64}", digest) is None):
        return "content_sha256"
    return None


def _artifact_evidence(payload: dict, conflicts: list[dict]) -> tuple[dict, list]:
    playback = payload.get("legacy_playback", {})
    artifacts = payload.get("legacy_artifacts", [])
    if not playback and not artifacts:
        return {}, []
    source = payload["source_instance_id"]
    issue = None
    if isinstance(playback, dict) and playback.keys() - {"source_instance_id", "base_url", "account_id", "query_parameters"}:
        issue = {"code": "LEGACY_FIELDS_UNKNOWN"}
    elif field := _playback_issue(playback, source):
        issue = {"code": "LEGACY_ARTIFACT_UNPROVEN", "field": field}
    if issue:
        conflicts.append({"entity_kind": "legacy_playback", **issue})
    # Count candidates before dropping bad rows. A bad sibling must not turn an ambiguous path into a unique claim.
    matches = Counter(
        (row["binding_id"], row["relative_path"])
        for row in artifacts
        if row.get("source_instance_id", source) == source and isinstance(row.get("binding_id"), str) and isinstance(row.get("relative_path"), str)
    )
    retained = []
    for number, row in enumerate(artifacts, 1):
        position = {"entity_kind": "legacy_artifact", "artifact_row": number}
        if row.keys() - {"source_instance_id", "relative_path", "binding_id", "file_id", "content_sha256"}:
            conflicts.append({**position, "code": "LEGACY_FIELDS_UNKNOWN"})
        elif field := _artifact_issue(row, source, matches):
            conflicts.append({**position, "code": "LEGACY_ARTIFACT_UNPROVEN", "field": field})
        elif not issue:
            retained.append(row)
    return ({} if issue else playback), retained


class LegacyImportService:
    def __init__(
        self,
        db: Db,
        jobs: JobStore,
        subscriptions: SubscriptionStore,
        strm: StrmStore,
        schedules: ScheduleStore,
        *,
        config: ConfigStore | None = None,
        allowed_roots: tuple[Path, ...] = (),
        secrets: SecretsStore | None = None,
    ) -> None:
        self.db = db
        self.jobs = jobs
        self.subscriptions = subscriptions
        self.strm = strm
        self.schedules = schedules
        self.config = config or ConfigStore(db)
        self.allowed_roots = allowed_roots
        self.secrets = secrets

    @staticmethod
    def _schedule(row: dict, payload: dict, config: dict, now: int) -> tuple[dict, dict | None]:
        expression = row.get("cron")
        schedule = {"enabled": False, "cron": "0 */6 * * *", "timezone": "Asia/Shanghai"}
        if not expression:
            return schedule, None
        report = compare_legacy_cron(
            expression, row.get("timezone") or payload.get("source_timezone"), start_ms=now, native_tick_seconds=config.get("scheduler_tick_seconds", 5)
        )
        if report["equivalent"] and report["original_utc"]:
            schedule.update({"enabled": bool(row.get("enabled")), "cron": report["native_cron"], "timezone": report["native_timezone"]})
        return schedule, report

    def _profile_rows(self, payload: dict, config: dict, now: int):
        for profile_row, task in enumerate(payload.get("strm_profiles", []), 1):
            task_id = task.get("id", "")
            if task.keys() - PROFILE_TARGETS.keys():
                yield None, {"profile_row": profile_row, "code": "LEGACY_FIELDS_UNKNOWN"}
                continue
            items = task.get("path_mappings")
            if items is None or items == []:
                items = [task]
            if not isinstance(items, list):
                yield None, {"external_id": f"{task_id}:0", "code": "VALIDATION_ERROR"}
                continue
            for index, mapping in enumerate(items):
                if not isinstance(mapping, dict):
                    yield None, {"external_id": f"{task_id}:{index}", "code": "VALIDATION_ERROR"}
                    continue
                if mapping is not task and ("path_mappings" in mapping or mapping.keys() - PROFILE_TARGETS.keys()):
                    yield None, {"profile_row": profile_row, "mapping_row": index + 1, "code": "LEGACY_FIELDS_UNKNOWN"}
                    continue
                identity = f"{task_id}:{mapping.get('id', index)}"
                try:
                    if not task.get("id"):
                        raise MediaWorkflowError("LEGACY_MAPPING_REQUIRED", "旧 STRM 定义缺少稳定身份")
                    item = {**task, **mapping}
                    binding = payload.get("binding_mapping", {}).get(item.get("cloud_account_id"))
                    root = item.get("cloud_root_id", item.get("root_id"))
                    local = item.get("output_root", item.get("local_path"))
                    if binding is None or root is None or not isinstance(local, str):
                        raise MediaWorkflowError("LEGACY_MAPPING_REQUIRED", "旧 STRM 映射缺少绑定、云目录或本地目录")
                    safe_output_path(Path(local), ".legacy-import", self.allowed_roots)
                    schedule, report = self._schedule(item, payload, config, now)
                    normalized = {
                        "name": str(item.get("name") or task.get("name") or identity),
                        "binding_id": binding,
                        "cloud_root_id": str(root),
                        "output_root": local,
                        "enabled": False,
                        "min_file_size_bytes": item.get("minFileSize", 0),
                        "base_url": payload.get("native_base_url") or config.get("strm", {}).get("base_url", ""),
                        "schedule": schedule,
                        "mapping_set_id": f"legacy:{payload['source_instance_id']}:{task['id']}",
                    }
                    if "video_extensions" in item:
                        normalized["extensions"] = ["." + ext.lower().lstrip(".") for ext in _list(item["video_extensions"])]
                    model = StrmProfile.model_validate(normalized)
                    yield (
                        {
                            "kind": "strm_profile",
                            "external_id": identity,
                            "data": model.model_dump(mode="json"),
                            "schedule_report": report,
                            "original_enabled": bool(item.get("enabled", True)),
                        },
                        None,
                    )
                except (MediaWorkflowError, TypeError, AttributeError, ValidationError) as exc:
                    yield None, {"external_id": identity, "code": exc.code if isinstance(exc, MediaWorkflowError) else "VALIDATION_ERROR"}

    async def _subscription_rows(self, payload: dict, config: dict, now: int, rows: list, conflicts: list, warnings: list) -> None:
        for row in payload.get("subscriptions", []):
            identity = row.get("id")
            try:
                if not isinstance(identity, str) or not identity:
                    raise MediaWorkflowError("LEGACY_MAPPING_REQUIRED", "旧订阅缺少稳定身份")
                if row.keys() - SUBSCRIPTION_TARGETS.keys():
                    raise MediaWorkflowError("LEGACY_FIELDS_UNKNOWN", "旧订阅含未知字段")
                data = normalize_import_subscription(row, payload.get("binding_mapping", {}))
                warnings.extend({"external_id": identity, **warning} for warning in data.pop("warnings") if warning["code"] != "MANUAL_SOURCE_REBIND_REQUIRED")
                manual, missing = await self._manual_refs(row, payload)
                if missing:
                    warnings.append({"external_id": identity, "code": "MANUAL_SOURCE_REBIND_REQUIRED", "count": missing})
                report = data.pop("validation_budget")
                schedule, cron = self._schedule(row, payload, config, now)
                data["schedule"] = schedule
                rows.append(
                    {
                        "kind": "subscription",
                        "external_id": identity,
                        "data": data,
                        "schedule_report": cron,
                        "validation_budget": report,
                        "manual_sources": manual,
                    }
                )
            except (MediaWorkflowError, ValueError, TypeError, AttributeError) as exc:
                conflicts.append(
                    {"entity_kind": "subscription", "external_id": identity, "code": exc.code if isinstance(exc, MediaWorkflowError) else "VALIDATION_ERROR"}
                )

    async def preview(self, claim: JobClaim, payload: dict) -> str:
        validate_legacy_payload(payload)
        settings = await self.config.get()
        now = self.jobs.clock()
        config = settings["values"]
        rows, conflicts, warnings = [], [], []
        await self._subscription_rows(payload, config, now, rows, conflicts, warnings)

        for row, error in self._profile_rows(payload, config, now):
            if error:
                conflicts.append({"entity_kind": "strm_profile", **error})
            else:
                rows.append(row)
        playback, artifacts = _artifact_evidence(payload, conflicts)
        additions = self._search_additions(payload, config, warnings)
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            existing = await tx.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key=?", (claim.job_id, _PREVIEW_STEP))
            if existing:
                return claim.job_id
            seen = set()
            subscription_keys = set()
            ready = []
            for row in rows:
                binding = row["data"].get("target", row["data"])["binding_id"]
                account = await tx.fetchone("SELECT state FROM mw_bindings WHERE binding_id=?", (binding,))
                tag = row["kind"], row["external_id"]
                if tag in seen or not account or account["state"] != "verified":
                    conflicts.append({"entity_kind": tag[0], "external_id": tag[1], "code": "LEGACY_MAPPING_REQUIRED"})
                    continue
                seen.add(tag)
                row["digest"] = canonical_digest({key: value for key, value in row.items() if key != "schedule_report"})
                link = await self._link(tx, payload["source_instance_id"], row)
                data = row["data"]
                sub_key = (data["media_type"], data["tmdb_id"], binding, data["target"]["root_id"], data["variant"]) if row["kind"] == "subscription" else None
                if (
                    link
                    and link["payload_digest"] != row["digest"]
                    or sub_key in subscription_keys
                    or sub_key
                    and not link
                    and await self.subscriptions.find_in(tx, job["owner_key"], data)
                ):
                    conflicts.append({"entity_kind": tag[0], "external_id": tag[1], "code": "LEGACY_IMPORT_CONFLICT"})
                    continue
                if sub_key:
                    subscription_keys.add(sub_key)
                ready.append(row)
            document = {
                "source_instance_id": payload["source_instance_id"],
                "config_revision": settings["revision"],
                "rows": ready,
                "legacy_artifacts": artifacts,
                "legacy_playback": playback,
                "search_additions": additions,
                "conflicts": conflicts,
                "warnings": warnings,
                "expires_at_ms": now + DEFAULT_TTL_MS,
            }
            await self.jobs.checkpoint_in(tx, claim, _PREVIEW_STEP, {"state": "confirmed", "document": document})
        return claim.job_id

    async def _manual_refs(self, row: dict, payload: dict) -> tuple[list[dict], int]:
        sources = row.get("manual_sources") or []
        if not isinstance(sources, list) or len(sources) > 500:
            raise MediaWorkflowError("VALIDATION_ERROR", "旧自选来源超出允许范围")
        mappings = payload.get("secret_bindings") or {}
        imported = []
        seen = set()
        for item in sources:
            if not isinstance(item, dict) or self.secrets is None:
                continue
            alias = item.get("secret_ref")
            reference = mappings.get(alias, alias) if isinstance(alias, str) else None
            if not isinstance(reference, str) or not reference.startswith("secret_"):
                continue
            try:
                source = await self.secrets.get(reference, purpose="share_access", owner_ref=_OWNER, now_ms=self.jobs.clock())
                kind, provider, identity, _ = classify_resource(source.get("url", ""), source.get("password"))
            except (MediaWorkflowError, ValueError, TypeError):
                continue
            identity_hash = hashlib.sha256(f"{kind}:{provider or ''}:{identity}".encode()).hexdigest()
            if identity_hash in seen:
                continue
            seen.add(identity_hash)
            imported.append(
                {
                    "source_id": hashlib.sha256(f"{row['id']}:{identity_hash}".encode()).hexdigest(),
                    "resource_kind": kind,
                    "provider_id": provider,
                    "secret_ref": reference,
                    "enabled": bool(item.get("enabled", True)),
                    "revision": 1,
                    "identity_hash": identity_hash,
                    "masked_ref": f"{provider or kind} …{identity_hash[-8:]}",
                    "validation_state": "unchecked",
                    "checked_at_ms": None,
                    "next_check_at_ms": None,
                    "reason": None,
                }
            )
        return imported, len(sources) - len(imported)

    async def _commit_manual_refs(self, tx: SqlTransaction, subscription_id: str, sources: list[dict]) -> None:
        if not sources:
            return
        if self.secrets is None:
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "没有可用于导入自选来源的保险库")
        new_sources = []
        now = self.jobs.clock()
        for entry in sources:
            source = await self.secrets.get(entry["secret_ref"], purpose="share_access", owner_ref=_OWNER, now_ms=now, tx=tx)
            target = await self.secrets.put(source, purpose="share_access", owner_ref=subscription_id, created_at_ms=now, tx=tx)
            new_sources.append({**entry, "secret_ref": target})
        await self.subscriptions.sources_in(tx, subscription_id, _OWNER, new_sources, now)

    @staticmethod
    def _search_additions(payload: dict, config: dict, warnings: list[dict]) -> dict:
        search = config.get("search", {})
        additions = []
        for row, access, issue in channel_imports(payload.get("tg_channels", []), search.get("tg", {}).get("channels", [])):
            if issue:
                if issue == "LEGACY_CHANNEL_ACCESS_CONFLICT":
                    warnings.append({"code": issue, "channel_id": row["channel_id"]})
                elif issue == "LEGACY_CHANNEL_INVALID":
                    warnings.append({"code": issue})
                continue
            additions.append({"channel_id": row["channel_id"], "name": str(row.get("name") or ""), "access": access, "enabled": False})
            if access == "private":
                warnings.append({"code": "TELEGRAM_SESSION_REBIND_REQUIRED", "channel_id": row["channel_id"]})
        new_sources = []
        if payload.get("search_config"):
            raw_sources = _list(payload["search_config"].get("sources"))
            raw_sources = [item.get("id") if isinstance(item, dict) else item for item in raw_sources]
            configured = {item["id"] for item in search.get("sources", [])}
            for source in _sources([item for item in raw_sources if isinstance(item, str)], warnings):
                if source not in configured:
                    new_sources.append({"id": source, "enabled": False})
            if payload["search_config"].keys() - {"sources"}:
                warnings.append({"code": "LEGACY_SEARCH_CONFIG_REVIEW_REQUIRED"})
        if payload.get("secret_bindings"):
            warnings.append({"code": "LEGACY_SECRET_REBIND_REQUIRED"})
        return {"channels": additions, "sources": new_sources}

    async def _link(self, tx: SqlTransaction, source: str, row: dict):
        return await tx.fetchone(
            """SELECT local_id,payload_digest FROM mw_legacy_links WHERE source_instance_id=? AND entity_kind=? AND external_id=?""",
            (source, row["kind"], row["external_id"]),
        )

    async def _document(self, tx: SqlTransaction, import_id: str) -> tuple[dict, dict]:
        row = await tx.fetchone(
            """SELECT j.revision,j.state,s.checkpoint_json FROM mw_jobs j JOIN mw_job_steps s ON s.job_id=j.job_id
               WHERE j.job_id=? AND j.owner_key=? AND j.kind='legacy.preview' AND s.step_key=?""",
            (import_id, _OWNER, _PREVIEW_STEP),
        )
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "没有找到此导入预览")
        return dict(row), json.loads(row["checkpoint_json"])["document"]

    @staticmethod
    def _summary(document: dict, payload: dict, configured_channels: list) -> dict:
        return {
            "source_instance_id": document["source_instance_id"],
            "digest": canonical_digest(document),
            "expires_at": timestamp(document["expires_at_ms"]),
            "conflicts": document["conflicts"],
            "warnings": import_warnings(document, payload, configured_channels),
            "can_import": len(document["rows"]),
            "config_revision": document["config_revision"],
            "definitions": definition_reports(document, payload),
        }

    async def get(self, import_id: str) -> dict:
        async with self.db.transaction() as tx:
            job, document = await self._document(tx, import_id)
            source = await tx.fetchone(
                """SELECT j.input_json,coalesce(json_extract(c.payload_json,'$.search.tg.channels'),'[]') AS channels
                   FROM mw_jobs j JOIN mw_config_versions c ON c.revision=? WHERE j.job_id=?""",
                (document["config_revision"], import_id),
            )
            links = await tx.fetchall(
                """SELECT entity_kind,external_id,local_id FROM mw_legacy_links WHERE source_instance_id=? ORDER BY entity_kind,external_id""",
                (document["source_instance_id"],),
            )
        return {
            "import_id": import_id,
            "revision": job["revision"],
            "state": job["state"],
            "mappings": [dict(row) for row in links],
            **self._summary(document, json.loads(source["input_json"]), json.loads(source["channels"])),
        }

    async def confirm_in(self, tx: SqlTransaction, import_id: str, expected_revision: int, digest: str) -> dict:
        job, document = await self._document(tx, import_id)
        assert_plan_fresh(
            revision=job["revision"],
            expected_revision=expected_revision,
            digest=canonical_digest(document),
            expected_digest=digest,
            expires_at_ms=document["expires_at_ms"],
            now_ms=self.jobs.clock(),
        )
        if job["state"] != "succeeded":
            raise MediaWorkflowError("PLAN_NOT_READY", "旧导入预览未完成")
        return document

    async def commit(self, claim: JobClaim, import_id: str, expected_revision: int, digest: str) -> dict:
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            document = await self.confirm_in(tx, import_id, expected_revision, digest)
            additions = document["search_additions"]
            if additions["channels"] or additions["sources"]:
                merged = await tx.fetchone("SELECT 1 FROM mw_job_steps WHERE job_id=? AND step_key='legacy_search_config'", (claim.job_id,))
                if not merged:
                    current = await tx.fetchone(
                        """SELECT c.revision,c.payload_json FROM mw_runtime_control r JOIN mw_config_versions c
                           ON c.revision=r.active_config_revision WHERE r.singleton=1"""
                    )
                    if current["revision"] != document["config_revision"]:
                        raise MediaWorkflowError("SEARCH_CONFIG_CONFLICT", "搜索配置已变更，需要重新预览")
                    search = json.loads(current["payload_json"]).get("search", {})
                    channels = search.get("tg", {}).get("channels", [])
                    sources = search.get("sources", [])
                    patch = {
                        "search": {"tg": {"channels": [*channels, *additions["channels"]]}, "sources": [*sources, *additions["sources"]]},
                    }
                    await self.config.update_in(tx, current["revision"], patch, job["actor_key"])
                    await self.jobs.checkpoint_in(tx, claim, "legacy_search_config", {"state": "confirmed"})

        mappings, rejected = [], []
        for row in document["rows"]:
            try:
                async with self.db.transaction() as tx:
                    await self.jobs.assert_fence(tx, claim, for_dispatch=True)
                    local_id = await self._commit_row(tx, document["source_instance_id"], row, job["actor_key"])
                    mappings.append({"kind": row["kind"], "external_id": row["external_id"], "local_id": local_id})
            except (IntegrityError, MediaWorkflowError) as exc:
                if isinstance(exc, MediaWorkflowError) and exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                    raise
                rejected.append(
                    {
                        "kind": row["kind"],
                        "external_id": row["external_id"],
                        "code": exc.code if isinstance(exc, MediaWorkflowError) else "LEGACY_IMPORT_CONFLICT",
                    }
                )
        return {"import_id": import_id, "mappings": mappings, "rejected": rejected}

    async def _commit_row(self, tx: SqlTransaction, source: str, row: dict, actor_key: str) -> str:
        link = await self._link(tx, source, row)
        if link:
            if link["payload_digest"] != row["digest"]:
                raise MediaWorkflowError("LEGACY_IMPORT_CONFLICT", "旧对象已经以不同内容导入")
            return link["local_id"]
        data = row["data"]
        binding_id = data.get("target", data)["binding_id"]
        binding = await tx.fetchone("SELECT state FROM mw_bindings WHERE binding_id=?", (binding_id,))
        if not binding or binding["state"] != "verified":
            raise MediaWorkflowError("LEGACY_MAPPING_REQUIRED", "导入绑定已变化")
        schedule = data["schedule"]
        report = row.get("schedule_report") or {}
        if row["kind"] == "subscription":
            if await self.subscriptions.find_in(tx, _OWNER, data):
                raise MediaWorkflowError("LEGACY_IMPORT_CONFLICT", "媒体库已存在相同订阅")
            if budget := _validation_budget(row.get("validation_budget", {})):
                data = {**data, "policy": {**data["policy"], "validation_budget": budget}}
            # Keep the preview digest compatible with previously imported definitions.
            display_name = data.get("display_name")
            if isinstance(display_name, str) and not display_name.strip():
                display_name = None
            data = {**data, "display_name": display_name, "legacy_schedule_review": report.get("reason")}
            local_id = await self.subscriptions.insert_in(tx, _OWNER, actor_key, "import", data, self.jobs.clock())
            await self._commit_manual_refs(tx, local_id, row.get("manual_sources", []))
        else:
            profile = await self.strm.create(StrmProfile.model_validate(data), tx=tx, legacy_schedule_review=report.get("reason"))
            local_id = profile["profile_id"]
        await self.schedules.upsert_in(tx, row["kind"], local_id, schedule["cron"], schedule["timezone"], False)
        await tx.execute(
            "INSERT INTO mw_legacy_links(source_instance_id,entity_kind,external_id,local_id,payload_digest,imported_at_ms) VALUES (?,?,?,?,?,?)",
            (source, row["kind"], row["external_id"], local_id, row["digest"], self.jobs.clock()),
        )
        return local_id

    async def handle_preview(self, execution: JobExecution) -> JobOutcome:
        import_id = await self.preview(execution.claim, execution.job["input"])
        result = await self.get(import_id)
        return JobOutcome("succeeded", {key: value for key, value in result.items() if key not in {"state", "revision"}})

    async def handle_commit(self, execution: JobExecution) -> JobOutcome:
        data = await self.commit(execution.claim, **execution.job["input"])
        state = "partial_success" if data["rejected"] and data["mappings"] else "failed" if data["rejected"] else "succeeded"
        return JobOutcome(state, data, code="LEGACY_IMPORT_CONFLICT" if data["rejected"] else None)

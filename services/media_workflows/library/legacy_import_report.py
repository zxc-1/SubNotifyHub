"""Public field-level projections of a frozen legacy import."""

from collections import Counter

from domain.media_workflows.policies import technical_exclusion
from services.media_workflows.search.policy import SOURCE_IDS

SOURCE_ALIASES = {"tg": ("tg_public", "tg_private"), "hdhive": ("re0",)}

QUALITY_EXCLUSION_FIELDS = {
    "exclude_resolution": "resolution",
    "exclude_hdr": "hdr",
    "exclude_video_codec": "video_codec",
    "exclude_resolutions": "resolution",
    "exclude_hdr_types": "hdr",
    "exclude_codecs": "video_codec",
}

SUBSCRIPTION_TARGETS = {
    "id": "external_id",
    "media_type": "media_type",
    "tmdb_id": "tmdb_id",
    "title": "title",
    "custom_name": "display_name",
    "cloud_account_id": "target.binding_id",
    "root_id": "target.root_id",
    "variant": "variant",
    "selected_seasons": "selection.seasons",
    "season_ranges": "selection.episode_ranges",
    "episode_ranges": "selection.episode_ranges",
    "include_specials": "selection.include_specials",
    "enabled": "lifecycle",
    "cron": "schedule.cron",
    "timezone": "schedule.timezone",
    "video_extensions": "policy.file_filter.extensions",
    "min_file_size_gb": "policy.file_filter.min_bytes",
    "max_file_size_gb": "policy.file_filter.max_bytes",
    "min_free_space_gb": "policy.space_guard.min_free_bytes",
    "min_file_size": "policy.file_filter.min_bytes",
    "max_file_size": "policy.file_filter.max_bytes",
    "excluded_keywords": "policy.quality.excluded_keywords",
    "exclude_keywords": "policy.quality.excluded_keywords",
    **dict.fromkeys(QUALITY_EXCLUSION_FIELDS, "policy.quality.excluded_keywords"),
    "quality_priority": "policy.quality",
    "quality_preference": "policy.quality.min_resolution",
    "language_preference": None,
    "search_keywords": "policy.search_keywords",
    "search_sources": "policy.search_sources",
    "max_validate_links": "policy.validation_budget.max_attempted",
    "max_valid_links": "policy.validation_budget.max_valid_discovered",
    "validate_interval": "policy.validation_budget.interval_seconds",
    "manual_sources": "manual_sources",
    "episode_mapping_rules": None,
    "auto_episode_mappings": None,
    "enable_rapid": "policy.enable_rapid",
}

PROFILE_TARGETS = {
    "id": "external_id",
    "path_mappings": "mapping_set_id",
    "name": "name",
    "cloud_account_id": "binding_id",
    "root_id": "cloud_root_id",
    "cloud_root_id": "cloud_root_id",
    "local_path": "output_root",
    "output_root": "output_root",
    "enabled": "enabled",
    "minFileSize": "min_file_size_bytes",
    "video_extensions": "extensions",
    "cron": "schedule.cron",
    "timezone": "schedule.timezone",
}


def legacy_quality_exclusions(value: object, component: str) -> tuple[list[str], bool]:
    if isinstance(value, str):
        entries = [item for raw in value.split(",") if (item := raw.strip())]
    elif isinstance(value, (list, tuple)):
        entries = value
    else:
        return [], value is not None
    labels = []
    requires_review = False
    for item in entries:
        if isinstance(item, str) and (tag := technical_exclusion(item)) is not None and tag[0] == component:
            labels.append(item)
        else:
            requires_review = True
    return list(dict.fromkeys(labels)), requires_review


def _episode_mapping(item: object) -> dict | None:
    if not isinstance(item, dict):
        return None
    rule = {}
    for side in ("resource", "tmdb"):
        season_key, range_key = f"{side}_season", f"{side}_episodes_range"
        season, episodes = item.get(season_key), item.get(range_key)
        if type(season) is not int or season < 0 or not isinstance(episodes, list) or len(episodes) != 2:
            return None
        start, end = episodes
        if type(start) is not int or type(end) is not int or not 1 <= start <= end:
            return None
        rule[season_key] = season
        rule[range_key] = [start, end]
    return rule


def public_warning(warning: dict) -> dict:
    # A legacy rule body or an unknown provider identifier can contain arbitrary input.
    if warning["code"] == "EPISODE_MAPPING_REQUIRES_REVIEW":
        rules = warning.get("rules")
        if isinstance(rules, dict) and isinstance(rules.get("mappings"), list):
            rules = rules["mappings"]
        if not isinstance(rules, list):
            rules = [rules] if rules else []
        checked = [rule for item in rules if (rule := _episode_mapping(item)) is not None]
        return {key: warning[key] for key in ("code", "external_id") if key in warning} | {
            "count": len(rules),
            "rules": checked,
            "unrecognized_count": len(rules) - len(checked),
        }
    if warning["code"] == "SOURCE_UNSUPPORTED":
        return {key: value for key, value in warning.items() if key != "source"}
    return warning


def channel_imports(rows: list, configured: list):
    known = {channel["channel_id"]: channel["access"] for channel in configured}
    for row in rows:
        channel, access = row.get("channel_id"), row.get("access", "public")
        issue = None
        if not isinstance(channel, str) or not channel or access not in ("public", "private"):
            issue = "LEGACY_CHANNEL_INVALID"
        elif channel in known:
            issue = "LEGACY_CHANNEL_DUPLICATE" if known[channel] == access else "LEGACY_CHANNEL_ACCESS_CONFLICT"
        else:
            known[channel] = access
        yield row, access, issue


def import_warnings(document: dict, payload: dict, configured_channels: list) -> list[dict]:
    # Legacy checkpoints identified channels by their full IDs. Replay their classification
    # against the frozen config revision so the public report can point to input rows.
    channel_codes = {"LEGACY_CHANNEL_INVALID", "LEGACY_CHANNEL_ACCESS_CONFLICT", "TELEGRAM_SESSION_REBIND_REQUIRED"}
    warnings = [public_warning(w) for w in document["warnings"] if w["code"] not in channel_codes]
    for number, (_, access, issue) in enumerate(channel_imports(payload.get("tg_channels", []), configured_channels), 1):
        if issue is None and access == "private":
            issue = "TELEGRAM_SESSION_REBIND_REQUIRED"
        if issue:
            item = {"code": issue, "channel_row": number}
            if issue != "LEGACY_CHANNEL_INVALID":
                item["access"] = access
            warnings.append(item)
    for source in document["search_additions"]["sources"]:
        if source.get("id") in SOURCE_IDS and source.get("enabled") is False:
            warnings.append({"code": "LEGACY_SOURCE_PLANNED_DISABLED", "source": source["id"], "enabled_on_import": False})
    return warnings


def _original_rows(payload: dict) -> dict:
    originals = {}

    def add(key, row):
        # A duplicate legacy ID cannot attribute the input to a specific frozen row.
        originals[key] = None if key in originals else row

    for row in payload.get("subscriptions", []):
        if isinstance(row.get("id"), str):
            add(("subscription", row["id"]), row)
    for task in payload.get("strm_profiles", []):
        mappings = task.get("path_mappings") or [task]
        if isinstance(mappings, list):
            for index, mapping in enumerate(mappings):
                if isinstance(mapping, dict):
                    identity = f"{task.get('id', '')}:{mapping.get('id', index)}"
                    add(("strm_profile", identity), {**task, **mapping})
    return originals


def _fields(source: dict, data: dict, targets: dict) -> dict:
    fields = {}
    for old, target in targets.items():
        if old not in source:
            continue
        entry = {"status": "converted", "target": target}
        value = data
        if target:
            for component in target.split("."):
                value = value.get(component) if isinstance(value, dict) else None
            # The season-range structure comes from the validated selection model. Other
            # nested user objects, including arbitrary rule bodies, are never projected.
            if target == "selection.episode_ranges" or value is None or isinstance(value, (str, int, float, bool)):
                entry["value"] = value
            elif isinstance(value, list) and all(isinstance(item, (str, int)) for item in value):
                entry["value"] = value
        fields[old] = entry
    return fields


def _schedule_fields(fields: dict, row: dict):
    schedule = row.get("schedule_report") or {}
    if reason := schedule.get("reason"):
        for name in ("cron", "timezone"):
            if name in fields:
                fields[name].update(status="requires_review", code=reason)


def _quality_exclusion_fields(fields: dict, source: dict) -> None:
    for name, component in QUALITY_EXCLUSION_FIELDS.items():
        if name not in fields:
            continue
        labels, requires_review = legacy_quality_exclusions(source[name], component)
        fields[name]["value"] = labels
        if requires_review:
            fields[name].update(status="requires_review", code="LEGACY_QUALITY_EXCLUSION_REQUIRES_REVIEW")


def _review_required_fields(fields: dict, source: dict, row: dict) -> None:
    for field in ("min_file_size", "max_file_size"):
        if field in fields:
            fields[field] = {"status": "requires_review", "target": SUBSCRIPTION_TARGETS[field], "code": "LEGACY_SIZE_UNIT_UNKNOWN"}
    for field in ("episode_mapping_rules", "auto_episode_mappings"):
        if field in fields:
            fields[field].update(status="requires_review" if source[field] else "not_applicable", code="EPISODE_MAPPING_REQUIRES_REVIEW")
    if "manual_sources" in fields:
        bound = len(row.get("manual_sources", []))
        total = len(source.get("manual_sources") or [])
        fields["manual_sources"] = {
            "target": "manual_sources",
            "status": "requires_review" if total else "converted",
            "counts": {"total": total, "unchecked": bound, "requires_rebind": total - bound},
        }


def _quality_priority_field(fields: dict, source: dict, policy: dict) -> None:
    if "quality_priority" not in fields:
        return
    priority = source.get("quality_priority") or {}
    fields["quality_priority"]["value"] = {
        key: values
        for key in ("preferred_hdr", "preferred_video_codecs")
        if isinstance(values := policy["quality"].get(key), list) and all(isinstance(item, str) for item in values)
    }
    if scoring := policy["quality"].get("legacy_scoring"):
        fields["quality_priority"]["value"]["legacy_scoring"] = scoring
    elif priority:
        fields["quality_priority"].update(status="requires_review", code="LEGACY_QUALITY_PRIORITY_REQUIRES_REVIEW")
    if any(legacy_quality_exclusions(priority.get(name), component)[1] for name, component in QUALITY_EXCLUSION_FIELDS.items()):
        fields["quality_priority"].update(status="requires_review", code="LEGACY_QUALITY_EXCLUSION_REQUIRES_REVIEW")


def _search_sources_field(fields: dict, source: dict, warnings: list[dict]) -> None:
    if "search_sources" not in fields:
        return
    counts = Counter(warning["code"] for warning in warnings if warning["code"] in {"SOURCE_REMOVED", "SOURCE_UNSUPPORTED"})
    entry = fields["search_sources"]
    if counts:
        entry["issues"] = [
            {"status": "requires_review" if code == "SOURCE_UNSUPPORTED" else "not_applicable", "code": code, "count": count} for code, count in counts.items()
        ]
        if "SOURCE_UNSUPPORTED" in counts or not entry.get("value"):
            entry["status"] = "requires_review" if "SOURCE_UNSUPPORTED" in counts else "not_applicable"
    original = source.get("search_sources")
    sources = original.split(",") if isinstance(original, str) else original
    if sources is not None and not isinstance(sources, (list, tuple)):
        entry.update(status="requires_review", code="LEGACY_SEARCH_SOURCES_FORMAT_UNKNOWN")
        sources = []
    aliases = {
        item.strip().lower(): list(SOURCE_ALIASES[item.strip().lower()])
        for item in sources or ()
        if isinstance(item, str) and item.strip().lower() in SOURCE_ALIASES
    }
    if aliases:
        entry["aliases"] = aliases


def _selection_fields(fields: dict, source: dict, data: dict) -> None:
    if data["media_type"] == "movie":
        for name in ("selected_seasons", "include_specials", "season_ranges", "episode_ranges"):
            if name in fields:
                fields[name]["status"] = "not_applicable"
    elif "include_specials" in fields and data["selection"]["mode"] == "explicit" and bool(source["include_specials"]) != data["selection"]["include_specials"]:
        fields["include_specials"].update(status="not_applicable", code="LEGACY_FIELD_OVERRIDDEN")


def _subscription_fields(source: dict, row: dict, warnings: list[dict]) -> dict:
    data = row["data"]
    policy = {**data["policy"], "validation_budget": row.get("validation_budget", {})}
    fields = _fields({"enable_rapid": False, **source}, {**data, "policy": policy, "external_id": row["external_id"]}, SUBSCRIPTION_TARGETS)
    _quality_exclusion_fields(fields, source)
    _review_required_fields(fields, source, row)
    if source.get("enable_rapid"):
        fields["enable_rapid"].update(status="not_applicable", code="RAPID_REQUIRES_NATIVE_OPT_IN")
    if "enabled" in fields and source.get("enabled"):
        fields["enabled"].update(status="requires_review", code="LEGACY_IMPORTED_PAUSED")
    _quality_priority_field(fields, source, policy)
    if "quality_preference" in fields:
        fields["quality_preference"]["original"] = source["quality_preference"]
    if "language_preference" in fields:
        language = source["language_preference"]
        fields["language_preference"].update(
            status="not_applicable",
            original=language,
            code="LEGACY_LANGUAGE_PREFERENCE_UNUSED",
        )
    _search_sources_field(fields, source, warnings)
    _selection_fields(fields, source, data)
    for alias, primary in (("season_ranges", "episode_ranges"), ("exclude_keywords", "excluded_keywords"), ("auto_episode_mappings", "episode_mapping_rules")):
        if alias in fields and primary in fields:
            fields[alias].update(status="not_applicable", code="LEGACY_FIELD_OVERRIDDEN")
    _schedule_fields(fields, row)
    return fields


def _profile_fields(source: dict, row: dict) -> dict:
    data = row["data"]
    fields = _fields({"enabled": False, "minFileSize": 0, **source}, {**data, "external_id": row["external_id"]}, PROFILE_TARGETS)
    fields["enabled"]["original"] = row.get("original_enabled")
    if row.get("original_enabled"):
        fields["enabled"].update(status="requires_review", code="LEGACY_IMPORTED_DISABLED")
    if "minFileSize" in source:
        fields["minFileSize"]["original"] = data["min_file_size_bytes"]
    for alias, primary in (("root_id", "cloud_root_id"), ("local_path", "output_root")):
        if alias in fields and primary in fields:
            fields[alias].update(status="not_applicable", code="LEGACY_FIELD_OVERRIDDEN")
    _schedule_fields(fields, row)
    return fields


def definition_reports(document: dict, payload: dict) -> list[dict]:
    originals = _original_rows(payload)
    warnings = {}
    for item in document["warnings"]:
        warnings.setdefault(item.get("external_id"), []).append(item)
    definitions = []
    for row in document["rows"]:
        source = originals.get((row["kind"], row["external_id"]))
        if source is None:
            fields = {"id": {"status": "requires_review", "target": "external_id", "value": row["external_id"], "code": "LEGACY_FIELD_ORIGIN_UNAVAILABLE"}}
        elif row["kind"] == "subscription":
            fields = _subscription_fields(source, row, warnings.get(row["external_id"], []))
        else:
            fields = _profile_fields(source, row)
        definitions.append(
            {
                **{key: row[key] for key in ("kind", "external_id", "schedule_report", "validation_budget", "original_enabled") if key in row},
                "manual_source_count": len(row.get("manual_sources", [])),
                "field_report": fields,
            }
        )
    return definitions

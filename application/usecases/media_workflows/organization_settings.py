"""Manage versioned organization rules and render previews with the plan's naming logic."""

import json
from collections.abc import Callable
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from hashlib import sha256
from re import sub
from typing import Literal

from pydantic import ValidationError

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext
from services.media_workflows.config import (
    ConfigSection,
    NamingTemplate,
    NamingTemplateDefinition,
    OrganizationConditions,
    OrganizationConfig,
    OrganizationRule,
    OrganizationYears,
)
from services.media_workflows.library.directory_rule_models import (
    DirectoryRuleSource,
    LegacyDirectory,
    LegacyOrganizationDocument,
)
from services.media_workflows.library.naming import TEMPLATE_INPUTS as _TEMPLATE_INPUTS
from services.media_workflows.library.planner import _INTEGER_FIELDS, _SEASON_TEMPLATES, organization_target
from services.media_workflows.library.planner import validate_organization_rules as _validate_rules
from services.media_workflows.library.rename_templates import PRESETS
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.events import EventStore
from services.media_workflows.stores.idempotency import IdempotencyStore

MediaType = Literal["movie", "tv"]
_NATIVE_FORMAT = "subnotifyhub_organization"
_LEGACY_FORMAT = "mediahelp_tmdb_directory"
_CONDITION_NAMES = {
    "genre_ids": "genre_ids",
    "original_language": "languages",
    "release_year": "release_years",
    "title_keyword": "title_keywords",
    "tmdb_keyword": "tmdb_keywords",
}
_COUNTRIES = {"origin_country", "production_countries"}
_TITLE_STYLES = {
    "simple": "{title}",
    "with_year": "{title} ({year})",
    "with_year_tmdbid": "{title} ({year}) [tmdbid={tmdb_id}]",
}


class NativeOrganizationDocument(ConfigSection):
    format: Literal["subnotifyhub_organization"]
    version: Literal[1]
    organization: OrganizationConfig


def _invalid(message: str) -> MediaWorkflowError:
    return MediaWorkflowError("VALIDATION_ERROR", message)


def _legacy_condition_value(field: str, value: str):
    if field == "genre_ids" or field == "tmdb_keywords" and value.isascii() and value.isdecimal():
        if not value.isascii() or not value.isdecimal() or int(value) <= 0:
            raise ValueError("invalid numeric condition")
        return int(value)
    if field == "release_years":
        parts = value.split("-", 1)
        return OrganizationYears(min_year=int(parts[0]), max_year=int(parts[-1]))
    return value


def _legacy_conditions(directory: LegacyDirectory, media_type: MediaType) -> dict:
    include: dict[str, list] = {}
    exclude: dict[str, list] = {}
    additional: dict[str, list] = {}
    for old_field, text in directory.conditions.items():
        if old_field in _COUNTRIES:
            field = "production_countries" if media_type == "movie" else "origin_countries"
        elif old_field in _CONDITION_NAMES:
            field = _CONDITION_NAMES[old_field]
        else:
            raise _invalid("旧分类包含无法转换的条件")
        # Country aliases are separate AND clauses against the same media-specific evidence.
        inclusions = additional if field in include and old_field in _COUNTRIES else include
        for entry in text.split(","):
            entry = entry.strip()
            if not entry:
                continue
            target = exclude if entry.startswith("!") else inclusions
            entry = entry.removeprefix("!").strip()
            if not entry:
                raise ValueError("empty condition")
            target.setdefault(field, []).append(_legacy_condition_value(field, entry))
    return {"include": include, "additional_includes": [additional] if additional else [], "exclude": exclude}


def _legacy_bytes(gib: float | None, rounding: str) -> int | None:
    if not gib:
        return None
    return int((Decimal(str(gib)) * 2**30).to_integral_value(rounding=rounding))


def _legacy_rule(name: str, directory: LegacyDirectory, media_type: MediaType, index: int, priority: int, templates: list[NamingTemplate]) -> OrganizationRule:
    selections = directory.rename_templates or {}
    old_template = selections.get(media_type) or directory.rename_template
    title = _TITLE_STYLES.get(directory.title_style, directory.title_style)
    title = sub(r"\{([^{}]*?)\{(\w+)\}\}", lambda match: "{{" + match[1] + "{" + match[2] + "}}}", title)
    available = {item.template_id for item in templates if item.media_type == media_type} | PRESETS.keys()
    default_file = "{title}.{episode_span}{extension}" if media_type == "tv" else "{title} ({year}){extension}"
    file_template = None if old_template in available else default_file
    if old_template and old_template not in available:
        field = f"rename_templates.{media_type}" if selections.get(media_type) else "rename_template"
        raise MediaWorkflowError(
            "VALIDATION_ERROR",
            "所选重命名模板不存在或不适用于当前媒体类型",
            details={"directory": name, "field": field, "template_id": old_template, "media_type": media_type},
        )
    identity = sha256(name.encode()).hexdigest()[:20]
    return OrganizationRule.model_validate(
        {
            "rule_id": f"legacy-{index:03d}-{identity}-{media_type}",
            "priority": priority,
            "media_type": media_type,
            "category_template": directory.path.replace("{", "{{").replace("}", "}}"),
            "title_template": title,
            "title_format": "mediahelp",
            "file_template": file_template,
            "file_template_id": old_template if old_template in available else None,
            "min_file_bytes": _legacy_bytes(directory.min_file_size_gb, ROUND_CEILING),
            "max_file_bytes": _legacy_bytes(directory.max_file_size_gb, ROUND_FLOOR),
            **_legacy_conditions(directory, media_type),
        }
    )


def _rules_digest(rules: list[OrganizationRule]) -> str:
    payload = [rule.model_dump(mode="json") for rule in rules]
    return sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _import_document(document: NativeOrganizationDocument | LegacyOrganizationDocument, templates: list[NamingTemplate] | None = None) -> tuple[dict, dict]:
    if isinstance(document, NativeOrganizationDocument):
        _validate_rules(document.organization.rules)
        return document.organization.model_dump(mode="json"), {
            "format": _NATIVE_FORMAT,
            "rules": len(document.organization.rules),
            "converted_fields": [],
            "warnings": [],
        }
    # The planner sorts integer priorities descending. Rank distinct legacy values to preserve ordering.
    priorities = {priority: -index for index, priority in enumerate(sorted({row.priority for row in document.tmdbDirectoryConfig.values()}))}
    try:
        rules = [
            _legacy_rule(name, directory, media_type, index, priorities[directory.priority], templates or [])
            for index, (name, directory) in enumerate(document.tmdbDirectoryConfig.items())
            for media_type in dict.fromkeys(directory.media_types)
        ]
    except (ValidationError, ValueError):
        raise _invalid("旧分类有无效条件、大小范围或模板") from None
    _validate_rules(rules)
    source = DirectoryRuleSource.from_document(document, _rules_digest(rules))
    return {"rules": [rule.model_dump(mode="json") for rule in rules], "mediahelp_source": source.model_dump(mode="json")}, {
        "format": _LEGACY_FORMAT,
        "rules": len(rules),
        "converted_fields": [
            "media_types",
            "path",
            "priority",
            "conditions",
            "title_style",
            "min_file_size_gb",
            "max_file_size_gb",
            "rename_template",
            "rename_templates",
        ],
        "warnings": [],
    }


def naming_reference(templates: list[NamingTemplate] | None = None) -> dict:
    return {
        "condition_fields": list(OrganizationConditions.model_fields),
        "legacy_condition_fields": [*_CONDITION_NAMES, *sorted(_COUNTRIES)],
        "title_styles": dict(_TITLE_STYLES),
        "rule_templates": {
            media: list(dict.fromkeys([*PRESETS, *(item.template_id for item in templates or [] if item.media_type == media)])) for media in ("movie", "tv")
        },
        "template_fields": list(_TEMPLATE_INPUTS),
        "integer_template_fields": sorted(_INTEGER_FIELDS),
        "season_directory_formats": dict(_SEASON_TEMPLATES),
    }


def _existing_template(templates: dict, template_id: str, operation: str):
    """The saved template, or the built-in preset it starts from; enforces create-only and must-exist."""
    old = templates.get(template_id)
    if old is None and template_id in PRESETS and operation in {"enable", "disable", "activate", "update"}:
        old = NamingTemplate(
            template_id=template_id,
            name=template_id,
            media_type="movie" if template_id.startswith(("movie_", "doc_", "date_")) else "tv",
            file_template=PRESETS[template_id],
        )
        templates[template_id] = old
    if operation == "create" and old is not None:
        raise MediaWorkflowError("PATH_CONFLICT", "命名模板 ID 已存在")
    if operation != "create" and old is None:
        raise MediaWorkflowError("NOT_FOUND", "命名模板不存在")
    return old


def _change_template(config, templates: dict, template_id: str, operation: str, old, definition) -> None:
    if operation == "delete":
        if any(rule.file_template_id == template_id and rule.media_type == old.media_type for rule in config.rules):
            raise _invalid("仍有整理规则引用此命名模板，请先调整规则")
        del templates[template_id]
    elif operation == "activate":
        for name, item in templates.items():
            if item.media_type == old.media_type:
                templates[name] = item.model_copy(update={"active": name == template_id, "enabled": True if name == template_id else item.enabled})
    elif operation == "deactivate":
        templates[template_id] = old.model_copy(update={"active": False})
    elif operation in {"enable", "disable"}:
        if operation == "disable" and any(rule.file_template_id == template_id for rule in config.rules):
            raise _invalid("仍有整理规则引用此命名模板，请先调整规则")
        templates[template_id] = old.model_copy(update={"enabled": operation == "enable", "active": old.active if operation == "enable" else False})
    else:
        if old and old.media_type != definition.media_type and old.active:
            raise _invalid("请先停用模板再修改其媒体类型")
        templates[template_id] = NamingTemplate(**definition.model_dump(), active=bool(old and old.active and definition.enabled))


class OrganizationSettings:
    def __init__(self, config: ConfigStore, requests: IdempotencyStore, events: EventStore) -> None:
        self.config = config
        self.requests = requests
        self.events = events

    async def read(self) -> tuple[int, OrganizationConfig]:
        snapshot = await self.config.get()
        return snapshot["revision"], OrganizationConfig.model_validate(snapshot["values"]["organization"])

    async def get_template(self, template_id: str) -> dict:
        revision, values = await self.read()
        for item in values.templates:
            if item.template_id == template_id:
                return {"revision": revision, "template": item}
        raise MediaWorkflowError("NOT_FOUND", "命名模板不存在")

    async def template_change(self, context, key, revision, operation, template_id, definition: NamingTemplateDefinition | None = None):
        if definition is not None:
            if definition.template_id != template_id:
                raise _invalid("命名模板 ID 与请求路径不一致")

        def update(config):
            templates = {item.template_id: item for item in config.templates}
            old = _existing_template(templates, template_id, operation)
            _change_template(config, templates, template_id, operation, old, definition)
            if len(templates) > 200:
                raise _invalid("命名模板数量超限")
            return {"templates": [item.model_dump() for item in templates.values()]}, {}

        body = {"template_id": template_id, "definition": definition.model_dump() if definition is not None else None}
        return await self._write(context, key, "organization.template." + operation, revision, body, update)

    async def template_history(self, template_id: str, before: int | None, limit: int) -> dict:
        rows = await self.config.db.fetchall(
            """WITH versions AS (
                   SELECT revision,created_at_ms,created_by,
                          (SELECT value FROM json_each(payload_json,'$.organization.templates')
                           WHERE json_extract(value,'$.template_id')=?) AS current
                   FROM mw_config_versions
               ), changes AS (SELECT *,lag(current) OVER (ORDER BY revision) AS previous FROM versions)
               SELECT * FROM changes WHERE current IS NOT previous AND (? IS NULL OR revision<?)
               ORDER BY revision DESC LIMIT ?""",
            (template_id, before, before, limit + 1),
        )
        items = []
        for row in rows[:limit]:
            current = json.loads(row["current"]) if row["current"] else None
            previous = json.loads(row["previous"]) if row["previous"] else None
            if current is None:
                action = "deleted"
            elif previous is None:
                action = "created"
            elif current["active"] != previous["active"]:
                action = "activated" if current["active"] else "deactivated"
            elif previous == current:
                continue
            else:
                action = "updated"
            items.append({"revision": row["revision"], "created_at_ms": row["created_at_ms"], "action": action, "template": current})
        return {"items": items, "next_revision": rows[limit - 1]["revision"] if len(rows) > limit else None}

    async def preview_template(self, template_id: str, match: dict) -> dict:
        saved = await self.get_template(template_id)
        item = saved["template"]
        if item.media_type != match["media_type"]:
            raise _invalid("样例与模板的媒体类型不一致")
        config = OrganizationConfig(templates=[item.model_copy(update={"active": True})])
        path = organization_target(config, match, naming={}, rename=True)["relative_path"]
        return {"revision": saved["revision"], "filename": path.rsplit("/", 1)[-1]}

    async def export(self, format: str = "native") -> dict:
        revision, organization = await self.read()
        if format == "mediahelp":
            source = organization.mediahelp_source
            if source is None and not organization.rules:
                document = LegacyOrganizationDocument(version="1.0", tmdbDirectoryConfig={})
            elif source is not None and source.rules_digest == _rules_digest(organization.rules):
                document = source.document()
            else:
                raise _invalid("当前原生规则已变更或没有旧格式来源，请使用原生格式导出或重新保存旧格式规则")
            return {"revision": revision, "document": document}
        return {"revision": revision, "document": {"format": _NATIVE_FORMAT, "version": 1, "organization": organization}}

    async def get_rule(self, rule_id: str) -> dict:
        revision, organization = await self.read()
        rule = next((item for item in organization.rules if item.rule_id == rule_id), None)
        if rule is None:
            raise MediaWorkflowError("NOT_FOUND", "整理规则不存在")
        return {"revision": revision, "rule": rule}

    async def _write(self, context: CommandContext, key: str, name: str, revision: int, body: dict, update: Callable) -> tuple[int, dict]:
        async def command(tx):
            snapshot = await self.config.get(tx=tx)
            if snapshot["revision"] != revision:
                raise MediaWorkflowError("REVISION_CONFLICT", "配置版本已变化", details={"current_revision": snapshot["revision"]})
            values = OrganizationConfig.model_validate(snapshot["values"]["organization"])
            patch, extra = update(values)
            saved = await self.config.update_in(tx, revision, {"organization": patch}, context.actor_key)
            await self.events.append_in(
                tx, "log.recorded", context=context, owner_key=LIBRARY_OWNER, payload={"message": "整理配置已更新", "revision": saved["revision"]}
            )
            return 200, {"revision": saved["revision"], "organization": saved["values"]["organization"], **extra}

        return await self.requests.execute(context.actor_key, name, key, {"expected_revision": revision, **body}, command)

    async def update_rule(self, context: CommandContext, key: str, revision: int, rule_id: str, rule: OrganizationRule | None) -> tuple[int, dict]:
        if rule is not None and rule.rule_id != rule_id:
            raise _invalid("路径中的整理规则 ID 与请求不一致")

        def update(config):
            rules = {item.rule_id: item for item in config.rules}
            if len(rules) != len(config.rules):
                raise _invalid("现有配置包含重复的整理规则 ID")
            if rule is None:
                if rule_id not in rules:
                    raise MediaWorkflowError("NOT_FOUND", "整理规则不存在")
                del rules[rule_id]
            else:
                rules[rule_id] = rule
                _validate_rules(list(rules.values()))
            return {"rules": [item.model_dump(mode="json") for item in rules.values()]}, {}

        body = {"rule_id": rule_id, "rule": rule.model_dump(mode="json") if rule else None}
        return await self._write(context, key, "organization.rule.write", revision, body, update)

    async def import_document(
        self, context: CommandContext, key: str, revision: int, document: NativeOrganizationDocument | LegacyOrganizationDocument
    ) -> tuple[int, dict]:
        def update(config):
            patch, report = _import_document(document, config.templates)
            return patch, {"report": report}

        body = {"document": document.model_dump(mode="json")}
        if isinstance(document, LegacyOrganizationDocument):
            body["directory_order"] = list(document.tmdbDirectoryConfig)
        return await self._write(context, key, "organization.import", revision, body, update)

    async def preview(self, match: dict, *, rename: bool, rule_ids: list[str] | None, organization: OrganizationConfig | None) -> dict:
        revision, saved = await self.read()
        config = saved if organization is None else organization
        _validate_rules(config.rules)
        if rule_ids is not None and set(rule_ids) - {rule.rule_id for rule in config.rules}:
            raise _invalid("所选整理规则不存在")
        target = organization_target(config, match, naming={"rule_ids": rule_ids}, rename=rename)
        return {"revision": revision if organization is None else None, **target}

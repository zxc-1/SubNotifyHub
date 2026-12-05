"""Validated, versioned business configuration. Credentials live in the vault."""

import hashlib
import json
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, StringConstraints, field_validator, model_validator
from pydantic_core import SchemaError

from domain.media_workflows.policies import QualityPolicy, technical_exclusion
from services.media_workflows.library.directory_rule_models import DirectoryRuleSource
from services.media_workflows.library.naming import validate_naming_template
from services.media_workflows.library.rename_templates import PRESETS
from services.media_workflows.season_mappings import SeasonMapping, unique_season_mappings
from services.media_workflows.strm.url_parameters import validate_parameters


class ConfigSection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, validate_default=True)


def _service_url(value: str) -> str:
    if value:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("expected an HTTP(S) service address without credentials, query or fragment")
        # Accessing port also checks numeric range and syntax.
        _ = parsed.port
    return value


ServiceUrl = Annotated[str, AfterValidator(_service_url)]
SourceId = Literal["tg_public", "tg_private", "pansou", "re0", "dian115", "crawler", "manual"]
SearchKeywords = Annotated[list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]], Field(max_length=5)]
_QualityText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]


class JobsConfig(ConfigSection):
    default_timeout_seconds: PositiveInt = 3600
    timeout_seconds_by_kind: dict[str, PositiveInt] = Field(
        default_factory=lambda: {
            "subscription.run": 3600,
            "strm.generate": 10800,
            "plan.execute.organize": 7200,
            "maintenance.run.library_poster_refresh": 3600,
            "maintenance.run.cloud_recycle_bin_clear": 1800,
        }
    )

    def timeout_for(self, kind: str, *, mode: str | None = None, override: int | None = None) -> int:
        if override is not None:
            if type(override) is not int or override <= 0:
                raise ValueError("task_timeout_seconds must be a positive integer")
            return override
        if mode is not None and (key := f"{kind}.{mode}") in self.timeout_seconds_by_kind:
            return self.timeout_seconds_by_kind[key]
        if kind in {"strm.task", "share.strm"} and kind not in self.timeout_seconds_by_kind:
            kind = "strm.generate"
        return self.timeout_seconds_by_kind.get(kind, self.default_timeout_seconds)


class FileFilter(ConfigSection):
    extensions: list[str] | None = None
    min_bytes: NonNegativeInt | None = None
    max_bytes: NonNegativeInt | None = None

    @field_validator("extensions")
    @classmethod
    def normalize_extensions(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        extensions = []
        for raw in value:
            extension = raw.strip().lower()
            if not extension.startswith("."):
                extension = "." + extension
            if not 1 <= len(extension[1:]) <= 15 or not extension[1:].isascii() or not extension[1:].isalnum():
                raise ValueError("invalid video file extension")
            if extension not in extensions:
                extensions.append(extension)
        return extensions

    @model_validator(mode="after")
    def valid_range(self) -> Self:
        if self.min_bytes is not None and self.max_bytes is not None and self.min_bytes > self.max_bytes:
            raise ValueError("min_bytes exceeds max_bytes")
        return self


class SpaceGuard(ConfigSection):
    enabled: bool = False
    min_free_bytes: NonNegativeInt = 0


class SubscriptionTarget(ConfigSection):
    binding_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
    root_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]


class LegacyQualityScoring(ConfigSection):
    resolution_priority: list[_QualityText] = Field(default_factory=list)
    hdr_priority: list[_QualityText] = Field(default_factory=list)
    codec_priority: list[_QualityText] = Field(default_factory=list)
    scoring_factors: dict[Literal["resolution", "hdr", "codec", "source", "audio", "file_size"], bool] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_priorities(self) -> Self:
        for field, component in (("resolution_priority", "resolution"), ("hdr_priority", "hdr"), ("codec_priority", "video_codec")):
            tags = [technical_exclusion(label) for label in getattr(self, field)]
            if any(tag is None or tag[0] != component for tag in tags) or len(set(tags)) != len(tags):
                raise ValueError("legacy quality priorities must contain unique recognized labels")
        return self


class SubscriptionQuality(ConfigSection):
    min_resolution: str | None = None
    excluded_keywords: list[_QualityText] = Field(default_factory=list)
    preferred_hdr: list[_QualityText] = Field(default_factory=list)
    preferred_video_codecs: list[_QualityText] = Field(default_factory=list)
    legacy_scoring: LegacyQualityScoring | None = None

    @field_validator("min_resolution")
    @classmethod
    def validate_resolution(cls, value: str | None) -> str | None:
        QualityPolicy(1, value)
        return value

    def at_revision(self, revision: int) -> QualityPolicy:
        return QualityPolicy(
            revision,
            self.min_resolution,
            tuple(self.excluded_keywords),
            tuple(self.preferred_hdr),
            tuple(self.preferred_video_codecs),
            self.legacy_scoring.model_dump(mode="json") if self.legacy_scoring is not None else None,
        )


ValidationInterval = NonNegativeInt | Annotated[float, Field(ge=0, allow_inf_nan=False)]


class ValidationBudget(ConfigSection):
    max_attempted: PositiveInt = 20
    max_valid_discovered: PositiveInt = 5
    interval_seconds: ValidationInterval = 1


class ValidationBudgetOverride(ConfigSection):
    max_attempted: PositiveInt | None = None
    max_valid_discovered: PositiveInt | None = None
    interval_seconds: ValidationInterval | None = None


class SubscriptionCleanupConfig(ConfigSection):
    archive_cloud: bool = False
    mode: Literal["global", "per_account"] = "global"
    accounts: dict[Annotated[str, Field(min_length=1, max_length=256)], bool] = Field(default_factory=dict, max_length=5000)
    archive_strm: bool = False
    upgrade_cloud: bool = False
    upgrade_strm: bool = False
    upgrade_accounts: dict[Annotated[str, Field(min_length=1, max_length=256)], bool] = Field(default_factory=dict, max_length=5000)
    inactive_days: Annotated[int, Field(ge=1, le=3650)] | None = None

    def archive_for(self, binding_id: str) -> tuple[bool, bool]:
        if self.mode == "per_account" and binding_id in self.accounts:
            enabled = self.accounts[binding_id]
            return enabled, enabled
        return self.archive_cloud, self.archive_strm

    def archive_cloud_for(self, binding_id: str) -> bool:
        return self.archive_for(binding_id)[0]

    def upgrade_cloud_for(self, binding_id: str) -> bool:
        return self.upgrade_accounts.get(binding_id, self.upgrade_cloud)

    def upgrade_strm_for(self, binding_id: str) -> bool:
        return self.upgrade_accounts.get(binding_id, self.upgrade_strm)


class SubscriptionDefaults(ConfigSection):
    cleanup: SubscriptionCleanupConfig = Field(default_factory=SubscriptionCleanupConfig)
    target: SubscriptionTarget | None = None
    quality: SubscriptionQuality = Field(default_factory=SubscriptionQuality)
    search_keywords: SearchKeywords = Field(default_factory=list)
    search_sources: list[SourceId] | None = None
    validation_budget: ValidationBudgetOverride | None = None
    enable_rapid: bool = False
    source_providers: list[str] | None = None
    file_filter: FileFilter = Field(default_factory=FileFilter)
    space_guard: SpaceGuard = Field(default_factory=SpaceGuard)


class OrganizationYears(ConfigSection):
    min_year: Annotated[int, Field(ge=1800, le=2200)]
    max_year: Annotated[int, Field(ge=1800, le=2200)]

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.min_year > self.max_year:
            raise ValueError("min_year exceeds max_year")
        return self


_ConditionText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]


class OrganizationConditions(ConfigSection):
    genre_ids: list[PositiveInt] = Field(default_factory=list)
    languages: list[_ConditionText] = Field(default_factory=list)
    production_countries: list[_ConditionText] = Field(default_factory=list)
    origin_countries: list[_ConditionText] = Field(default_factory=list)
    release_years: list[OrganizationYears] = Field(default_factory=list)
    title_keywords: list[_ConditionText] = Field(default_factory=list)
    tmdb_keywords: list[PositiveInt | _ConditionText] = Field(default_factory=list)


class OrganizationRule(ConfigSection):
    rule_id: Annotated[str, Field(min_length=1)]
    priority: int = 0
    media_type: Literal["movie", "tv"] | None = None
    genre_ids: list[int] = Field(default_factory=list)
    countries: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    min_year: int | None = None
    max_year: int | None = None
    keywords: list[str] = Field(default_factory=list)
    include: OrganizationConditions = Field(default_factory=OrganizationConditions)
    additional_includes: list[OrganizationConditions] = Field(default_factory=list, max_length=1)
    exclude: OrganizationConditions = Field(default_factory=OrganizationConditions)
    min_file_bytes: NonNegativeInt | None = None
    max_file_bytes: NonNegativeInt | None = None
    category_template: str = ""
    title_template: str
    title_format: Literal["native", "mediahelp"] = "native"
    season_template: str | None = None
    file_template: str | None = None
    file_template_id: str | None = None

    @model_validator(mode="after")
    def validate_size(self) -> Self:
        if self.min_file_bytes is not None and self.max_file_bytes is not None and self.min_file_bytes > self.max_file_bytes:
            raise ValueError("min_file_bytes exceeds max_file_bytes")
        if self.file_template is not None and self.file_template_id is not None:
            raise ValueError("choose either a filename pattern or a named template")
        return self


class NamingTemplateDefinition(ConfigSection):
    template_id: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,100}$")]
    name: _ConditionText
    media_type: Literal["movie", "tv"]
    file_template: Annotated[str, StringConstraints(min_length=1, max_length=512)]
    description: Annotated[str, StringConstraints(max_length=512)] = ""
    enabled: bool = True

    @model_validator(mode="after")
    def validate_filename(self) -> Self:
        validate_naming_template(self.file_template, self.media_type)
        return self


class NamingTemplate(NamingTemplateDefinition):
    active: bool = False


class OrganizationConfig(ConfigSection):
    default_operation_mode: Literal["none", "move", "copy"] = "none"
    delete_source_directory: bool = False
    source_cleanup_mode: Literal["empty_only", "reviewed_nonvideo"] = "empty_only"
    year_strategy: Literal["first_air_date", "season_year"] = "first_air_date"
    season_directory_format: Literal["season_padded", "season_simple", "chinese_season", "short_padded", "chinese_simple"] = "season_padded"
    rules: list[OrganizationRule] = Field(default_factory=list)
    mediahelp_source: DirectoryRuleSource | None = None
    templates: list[NamingTemplate] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def unique_templates(self) -> Self:
        if len({item.template_id for item in self.templates}) != len(self.templates):
            raise ValueError("duplicate naming template id")
        active = [item.media_type for item in self.templates if item.active]
        if any(item.active and not item.enabled for item in self.templates):
            raise ValueError("default naming template must be enabled")
        if len(set(active)) != len(active):
            raise ValueError("only one naming template may be active per media type")
        by_id = {item.template_id: item for item in self.templates}
        for rule in self.rules:
            template_id = rule.file_template_id
            if template_id is None:
                continue
            if template_id in by_id:
                if not by_id[template_id].enabled:
                    raise ValueError("rule references a disabled filename template")
                if rule.media_type != by_id[template_id].media_type and template_id not in PRESETS:
                    raise ValueError("rule and named template media types must agree")
            elif template_id not in PRESETS:
                raise ValueError("rule references an unavailable filename template")
        return self

    def active_filenames(self) -> dict[str, str]:
        return {item.media_type: item.file_template for item in self.templates if item.active and item.enabled}


class SearchSource(ConfigSection):
    id: SourceId
    enabled: bool

    @model_validator(mode="before")
    @classmethod
    def canonical_source(cls, value):
        if isinstance(value, dict) and value.get("id") == "hdhive":
            return {**value, "id": "re0"}
        return value


class Channel(ConfigSection):
    channel_id: Annotated[str, Field(min_length=1)]
    name: str = ""
    access: Literal["public", "private"] = "public"
    cloud_tags: list[str] = Field(default_factory=list)
    enabled: bool = True
    priority: int = 0


class TelegramConfig(ConfigSection):
    base_url: ServiceUrl = "https://t.me/s"
    channel_concurrency: PositiveInt = 3
    channels: list[Channel] = Field(default_factory=list)
    cloud_patterns: dict[
        Literal["pan115", "quark", "uc", "aliyun", "pan123", "cloud189", "baidu", "pikpak", "thunder", "guangya"],
        Annotated[str, StringConstraints(min_length=1, max_length=2048)],
    ] = Field(default_factory=dict)

    @field_validator("cloud_patterns")
    @classmethod
    def validate_cloud_patterns(cls, patterns):
        from services.media_workflows.search.cloud_patterns import cloud_pattern

        for expression in patterns.values():
            try:
                cloud_pattern(expression)
            except SchemaError:
                raise ValueError("网盘匹配正则无效或使用了不支持的回溯表达式") from None
        return patterns


class TelegramProxy(ConfigSection):
    enabled: bool = False
    scheme: Literal["socks5", "http"] = "socks5"
    host: str | None = None
    port: Annotated[int, Field(ge=1, le=65535)] | None = None
    rdns: bool = True

    @model_validator(mode="after")
    def valid_proxy(self) -> Self:
        if self.enabled and (not self.host or self.port is None):
            raise ValueError("enabled proxy requires a host and port")
        if self.host and any(x in self.host for x in "@/\\?#"):
            raise ValueError("expected a proxy host without credentials")
        return self


class TelegramPrivate(ConfigSection):
    api_id: PositiveInt | None = None
    credential_ref: str | None = None
    session_ref: str | None = None
    proxy: TelegramProxy = Field(default_factory=TelegramProxy)


class UnlockBudget(ConfigSection):
    enabled: bool = False
    max_points_per_run: NonNegativeInt = 0
    max_unlocks_per_run: NonNegativeInt = 0


BotUsername = Annotated[str, Field(pattern=r"^@?[A-Za-z][A-Za-z0-9_]{4,31}$"), AfterValidator(lambda value: value.removeprefix("@"))]
SiteAccessMode = Literal["web", "telegram_bot", "api"]


class SiteSearchConfig(ConfigSection):
    access_mode: Literal["auto", "web", "telegram_bot", "api"] = "auto"
    bot_username: BotUsername | None = None
    credential_ref: str | None = None
    unlock: UnlockBudget = Field(default_factory=UnlockBudget)


class Re0Config(SiteSearchConfig):
    base_url: ServiceUrl = "https://re0.me"
    protocol: Literal["hdhive_openapi_oauth"] = "hdhive_openapi_oauth"
    client_id: str | None = None
    redirect_uri: ServiceUrl | None = None


class Dian115Config(SiteSearchConfig):
    base_url: ServiceUrl = "https://m.dian115.com"
    sdk_binding_ref: str | None = None


class PansouConfig(ConfigSection):
    base_url: ServiceUrl = ""
    src: Literal["all", "tg", "plugin"] = "all"
    plugins: list[str] = Field(default_factory=list)
    channels: list[str] = Field(default_factory=list)
    refresh: bool = False


class SearchConfig(ConfigSection):
    sources: list[SearchSource] = Field(default_factory=list)
    max_keywords: PositiveInt = 5
    max_pages: PositiveInt = 3
    request_timeout_seconds: PositiveInt = 30
    budget_seconds: PositiveInt = 120
    max_hits: PositiveInt = 2000
    max_candidates: PositiveInt = 5000
    max_result_bytes: PositiveInt = 2097152
    validation: ValidationBudget = Field(default_factory=ValidationBudget)
    tg: TelegramConfig = Field(default_factory=TelegramConfig)
    re0: Re0Config = Field(default_factory=Re0Config)
    dian115: Dian115Config = Field(default_factory=Dian115Config)
    pansou: PansouConfig = Field(default_factory=PansouConfig)
    tg_private: TelegramPrivate = Field(default_factory=TelegramPrivate)

    @model_validator(mode="after")
    def unique_sources(self) -> Self:
        if len({s.id for s in self.sources}) != len(self.sources):
            raise ValueError("duplicate search source")
        return self

    def site_access_mode(self, source_id: str) -> SiteAccessMode:
        if source_id == "dian115":
            site, api_configured = self.dian115, self.dian115.sdk_binding_ref
        elif source_id == "re0":
            site, api_configured = self.re0, self.re0.client_id or self.re0.redirect_uri
        else:
            raise ValueError(f"unknown search site: {source_id}")
        if site.access_mode != "auto":
            return site.access_mode
        if site.bot_username:
            return "telegram_bot"
        return "api" if site.credential_ref or api_configured else "web"

    def site_bot_username(self, source_id: str) -> str | None:
        if self.site_access_mode(source_id) != "telegram_bot":
            return None
        if source_id == "re0":
            return self.re0.bot_username or "HDHiveBot"
        return self.dian115.bot_username

    def uses_telegram_account(self, source_id: str) -> bool:
        return source_id == "tg_private" or (source_id in {"dian115", "re0"} and self.site_access_mode(source_id) == "telegram_bot")


class OfflineConfig(ConfigSection):
    poll_seconds: PositiveInt = 30
    max_poll_seconds: PositiveInt = 300
    review_after_seconds: PositiveInt = 86400

    def poll_delay_ms(self, count: int = 0) -> int:
        # Once the backoff reaches the interval ceiling, avoid exponentiating the persisted count.
        ceiling_steps = (self.max_poll_seconds // self.poll_seconds).bit_length()
        delay = self.poll_seconds * 2 ** min(count, ceiling_steps)
        return min(self.max_poll_seconds, delay) * 1000


class MatchConfig(ConfigSection):
    confidence: Annotated[float, Field(ge=0, le=1)] = 0.90
    margin: Annotated[float, Field(ge=0, le=1)] = 0.10


class StrmConfig(ConfigSection):
    base_url: ServiceUrl = ""
    simple_naming: bool = True
    play_mode: Literal["auto", "redirect", "proxy"] = "auto"
    min_file_size_bytes: NonNegativeInt = 0
    url_parameters: Annotated[dict[str, str], AfterValidator(validate_parameters)] = Field(default_factory=dict)


class PlaybackConfig(ConfigSection):
    max_streams: PositiveInt = 4
    max_total_bytes_per_second: NonNegativeInt = 0
    concurrent_copy_enabled: bool = False
    copy_roots: dict[str, str] = Field(default_factory=dict)
    share_output_root: str | None = None
    share_target_path: str = "/分享播放"
    cleanup_enabled: bool = False
    cleanup_cron: str = "0 3 * * *"
    copy_retention_days: Annotated[int, Field(ge=1, le=365)] = 7

    @field_validator("share_target_path")
    @classmethod
    def valid_share_path(cls, value):
        value = value.strip() or "/分享播放"
        parts = value.strip("/").split("/") if value.strip("/") else []
        if (
            len(value) > 1024
            or len(parts) > 32
            or any(
                not part or part in {".", ".."} or len(part.encode()) > 255 or "\\" in part or any(ord(c) < 32 or ord(c) == 127 for c in part) for part in parts
            )
        ):
            raise ValueError("expected a safe cloud directory path")
        return "/" + "/".join(parts)

    @field_validator("cleanup_cron")
    @classmethod
    def valid_cleanup_cron(cls, value: str) -> str:
        if len(value.split()) != 5 or not croniter.is_valid(value):
            raise ValueError("expected a five-field cron expression")
        return value


class RetentionConfig(ConfigSection):
    job_days: PositiveInt = 90
    event_days: PositiveInt = 7
    snapshot_days: PositiveInt = 30


class PostprocessConfig(ConfigSection):
    emby_refresh: bool = False
    notify: bool = False


_Pan115Delay = Annotated[float, Field(ge=0, le=30)]


class Pan115Config(ConfigSection):
    delay_multiplier: Annotated[float, Field(ge=0, le=10)] = 1
    path_lookup_seconds: _Pan115Delay = 0
    rename_seconds: _Pan115Delay = 0
    delete_seconds: _Pan115Delay = 0
    file_operation_seconds: _Pan115Delay = 0
    share_save_seconds: _Pan115Delay = 0
    folder_create_seconds: _Pan115Delay = 0
    task_status_check_seconds: _Pan115Delay = 0
    transfer_wait_multiplier: Annotated[float, Field(ge=0, le=10)] = 1
    transfer_wait_max: Annotated[float, Field(ge=0, le=3600)] = 120


class BotOrganizationConfig(ConfigSection):
    enabled: bool = False
    action: Literal["organize", "generate_strm", "subscribe_and_organize"] = "organize"
    silent_mode: bool = False
    target: SubscriptionTarget | None = None


class AutoSaveDefaults(ConfigSection):
    cron: str = "0 19-23 * * *"
    extensions: list[str] = Field(default_factory=lambda: [".mp4", ".mkv", ".avi", ".rmvb", ".flv", ".wmv", ".mov", ".m4v"], max_length=64)
    ignore_extension: bool = True
    generate_strm: bool = True

    @field_validator("extensions")
    @classmethod
    def valid_extensions(cls, value):
        return FileFilter(extensions=value).extensions

    @field_validator("cron")
    @classmethod
    def valid_cron(cls, value):
        if len(value.split()) != 5 or not croniter.is_valid(value):
            raise ValueError("expected a valid five-field cron schedule")
        return value


class MediaConfig(ConfigSection):
    season_mappings: Annotated[list[SeasonMapping], Field(max_length=1000), AfterValidator(unique_season_mappings)] = Field(default_factory=list)
    worker_concurrency: Annotated[int, Field(ge=1, le=8)] = 2
    scan_concurrency: Annotated[int, Field(ge=1, le=4)] = 2
    account_write_concurrency: Annotated[int, Field(ge=1, le=1)] = 1
    lease_seconds: PositiveInt = 120
    heartbeat_seconds: PositiveInt = 20
    network_timeout_seconds: PositiveInt = 30
    retry_max_attempts: PositiveInt = 3
    retry_delays_seconds: list[NonNegativeInt] = Field(default_factory=lambda: [10, 30, 120])
    scheduler_tick_seconds: PositiveInt = 5
    timezone: str = "Asia/Shanghai"
    cron: str = "0 */6 * * *"
    jobs: JobsConfig = Field(default_factory=JobsConfig)
    subscription_defaults: SubscriptionDefaults = Field(default_factory=SubscriptionDefaults)
    bot_organization: BotOrganizationConfig = Field(default_factory=BotOrganizationConfig)
    auto_save_defaults: AutoSaveDefaults = Field(default_factory=AutoSaveDefaults)
    organization: OrganizationConfig = Field(default_factory=OrganizationConfig)
    search: SearchConfig = Field(default_factory=SearchConfig)
    offline: OfflineConfig = Field(default_factory=OfflineConfig)
    pan115: Pan115Config = Field(default_factory=Pan115Config)
    match: MatchConfig = Field(default_factory=MatchConfig)
    strm: StrmConfig = Field(default_factory=StrmConfig)
    playback: PlaybackConfig = Field(default_factory=PlaybackConfig)
    retention: RetentionConfig = Field(default_factory=RetentionConfig)
    postprocess: PostprocessConfig = Field(default_factory=PostprocessConfig)

    @model_validator(mode="after")
    def validate_timing(self) -> Self:
        if self.lease_seconds < self.heartbeat_seconds * 3:
            raise ValueError("lease must cover three heartbeats")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("unknown IANA timezone") from exc
        if len(self.cron.split()) != 5 or not croniter.is_valid(self.cron):
            raise ValueError("expected a five-field cron expression")
        return self

    def digest(self) -> str:
        data = json.dumps(self.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(data.encode()).hexdigest()

    def with_search_validation(self, override: dict | None) -> Self:
        if not override:
            return self
        provided = ValidationBudgetOverride.model_validate(override).model_dump(exclude_none=True)
        validation = self.search.validation.model_copy(update=provided)
        return self.model_copy(update={"search": self.search.model_copy(update={"validation": validation})})

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from core.data_paths import resolve_file_with_data_fallback
from core.env_utils import env_float, env_int, env_str
from core.logging import get_biz_logger
from services.crawler.delivery_availability import read_115_delivery_state, resolve_115_delivery_enabled

biz = get_biz_logger(__name__)


def _env_str(key: str, default: str = "") -> str:
    return str(env_str(key, default) or default).strip()


def _overrides_path() -> Path:
    # Keep consistent with admin/routes_crawler.py
    configured = env_str("CRAWLER_OVERRIDES_FILE", "/data/crawler_overrides.json")
    resolved, used_fallback = resolve_file_with_data_fallback(configured, fallback_name="crawler_overrides.json")
    if used_fallback:
        biz.warn_once(
            "⚠️ crawler 覆盖配置路径不可写：已自动回退到可写目录。",
            key=f"crawler_overrides_path_fallback:{configured}",
            count_repeats=False,
            原路径=str(configured),
            备用路径=str(resolved),
            建议="如需固定路径，请设置 CRAWLER_OVERRIDES_FILE 到可写目录。",
        )
    return resolved


def _db_path() -> str:
    """Resolve crawler SQLite path, falling back when the container default
    /data path is unwritable (e.g. macOS dev hosts without the /data volume).

    Mirrors `_overrides_path()` so dev/test runs do not need to manually
    `export CRAWLER_DB_PATH=/tmp/...` just to start the crawler runtime.
    Explicit paths outside `/data` are kept verbatim (fail-fast).
    """
    configured = _env_str("CRAWLER_DB_PATH", "/data/crawler/crawler.db")
    resolved, used_fallback = resolve_file_with_data_fallback(configured, fallback_name="crawler/crawler.db")
    if used_fallback:
        biz.warn_once(
            "⚠️ crawler SQLite 路径不可写：已自动回退到可写目录。",
            key=f"crawler_db_path_fallback:{configured}",
            count_repeats=False,
            原路径=str(configured),
            备用路径=str(resolved),
            建议="如需固定路径，请设置 CRAWLER_DB_PATH 到可写目录。",
        )
    return str(resolved)


def _read_overrides() -> dict:
    path = _overrides_path()
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8") or "{}") or {}
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, TypeError, ValueError) as e:
        # NOTE: This function is used by runtime crawler workers.
        # MUST NOT silently swallow errors; users rely on logs to troubleshoot.
        biz.warn_once(
            "⚠️ crawler 覆盖配置读取失败：已回退为空配置。建议：检查 overrides.json/环境变量覆盖项的 JSON 格式与权限。",
            key=f"crawler_overrides_read_failed:{path}",
            文件=str(path),
            建议="检查 JSON 格式是否正确、文件权限是否可读。",
            exc=e,
        )
        return {}
    return {}


# -----------------------------
# Source key normalization
# -----------------------------

_CANON_SOURCES = {"sehuatang", "t66y", "x1080x"}
_SOURCE_ALIASES = {
    # common variants
    "sehuatang": "sehuatang",
    "t66y": "t66y",
    "x1080x": "x1080x",
    "x1080": "x1080x",
    "1080x": "x1080x",
}


def _rule_value(rule: dict[str, object], key: str) -> object:
    if key in rule:
        return rule.get(key)
    camel = "".join([key.split("_")[0]] + [part.title() for part in key.split("_")[1:]])
    return rule.get(camel)


def normalize_sources(v: object) -> tuple[str, ...]:
    """Normalize crawler source keys.

    - De-dup while preserving stable order.
    - Warn once on unknown keys (do not silently drop without a trace).
    """
    raw = _as_str_list(v)
    out: list[str] = []
    unknown: list[str] = []
    seen: set[str] = set()
    for s0 in raw:
        s = (s0 or "").strip().lower()
        if not s:
            continue
        s = _SOURCE_ALIASES.get(s, s)
        if s not in _CANON_SOURCES:
            unknown.append(s0)
            continue
        if s in seen:
            continue
        seen.add(s)
        out.append(s)

    if unknown:
        biz.warn_once(
            "⚠️ crawler.sources 包含未知来源：已忽略这些来源。建议：仅使用受支持的来源标识；如需新增来源请先在代码中注册。",
            key="crawler_sources_unknown",
            未知来源=unknown,
            支持来源=sorted(_CANON_SOURCES),
            建议="请在管理页/README 使用支持的来源 key（如 sehuatang,t66y）。",
        )
    return tuple(out)


def _normalize_rule_sources(data: dict[str, object], *, default_source: str | None = None) -> list[str]:
    raw_sources = _rule_value(data, "sources") or []
    if isinstance(raw_sources, str):
        raw_sources = [raw_sources]
    sources = list(normalize_sources([str(x).strip() for x in (raw_sources or []) if str(x).strip()]))

    if sources:
        return sources

    legacy_source = str(_rule_value(data, "source") or "").strip()
    if legacy_source:
        return list(normalize_sources([legacy_source]))

    if default_source:
        return list(normalize_sources([default_source]))

    return []


def _normalize_sections_by_source(data: dict[str, object], *, sources: list[str]) -> dict[str, list[str]]:
    raw_sections_by_source = _rule_value(data, "sections_by_source") or {}
    sections_by_source: dict[str, list[str]] = {}
    if isinstance(raw_sections_by_source, dict):
        for source, sections in raw_sections_by_source.items():
            normalized_source = list(normalize_sources([str(source).strip()]))
            if not normalized_source:
                continue
            if isinstance(sections, str):
                raw_sections = [sections]
            elif isinstance(sections, (list, tuple, set)):
                raw_sections = list(sections)
            else:
                raw_sections = []
            cleaned_sections = [str(x).strip() for x in raw_sections if str(x).strip()]
            if cleaned_sections:
                sections_by_source[normalized_source[0]] = cleaned_sections

    legacy_section = str(_rule_value(data, "section") or "").strip()
    if legacy_section and not sections_by_source and sources:
        return {sources[0]: [legacy_section]}

    return sections_by_source


def _normalize_rule_keywords(data: dict[str, object]) -> list[str]:
    raw_keywords = _rule_value(data, "keywords") or []
    if isinstance(raw_keywords, str):
        return [raw_keywords.strip()] if raw_keywords.strip() else []
    return [str(x).strip() for x in (raw_keywords or []) if str(x).strip()]


def normalize_subscription_rule(rule: object, *, default_source: str | None = None) -> dict[str, object]:
    """Normalize subscription rule payload to canonical shape."""
    data = rule if isinstance(rule, dict) else {}
    sources = _normalize_rule_sources(data, default_source=default_source)
    sections_by_source = _normalize_sections_by_source(data, sources=sources)
    keywords = _normalize_rule_keywords(data)

    return {
        "sources": sources,
        "sections_by_source": sections_by_source,
        "keywords": keywords,
    }


def _as_bool(v: object, default: bool = False) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return int(v) != 0
    if isinstance(v, str):
        s = v.strip().lower()
        if s in {"1", "true", "yes", "y", "on"}:
            return True
        if s in {"0", "false", "no", "n", "off"}:
            return False
    return default


def _as_int(v: object, default: int) -> int:
    try:
        if v is None:
            return default
        return int(v)
    except Exception:
        return default


def _as_float(v: object, default: float) -> float:
    try:
        if v is None:
            return default
        return float(v)
    except Exception:
        return default


def _as_str_list(v: object) -> tuple[str, ...]:
    if v is None:
        return tuple()
    if isinstance(v, (list, tuple)):
        return tuple([str(x).strip() for x in v if str(x).strip()])
    if isinstance(v, str):
        return _parse_csv(v)
    return tuple()


def _as_int_list(v: object) -> tuple[int, ...]:
    if v is None:
        return tuple()
    if isinstance(v, (list, tuple)):
        out: list[int] = []
        for x in v:
            try:
                out.append(int(x))
            except Exception:
                continue
        return tuple(out)
    if isinstance(v, str):
        return _parse_int_csv(v)
    return tuple()


@dataclass(frozen=True)
class CrawlerConfig:
    enabled: bool

    db_path: str

    http_concurrency: int
    browser_concurrency: int
    offline_concurrency: int
    poll_interval_ms: int

    # network/runtime
    network_user_agent: str
    network_proxy_url: str
    network_timeout_s: int
    network_locale: str
    network_timezone_id: str

    browser_type: str
    web_access_enabled: bool
    web_access_timeout_s: float
    web_access_max_attempts: int
    web_access_session_ttl_s: float
    web_access_preheat_enabled: bool
    web_access_preheat_interval_s: float

    heartbeat_interval_s: int
    job_stale_timeout_s: int
    delivery_stale_timeout_s: int
    reaper_interval_s: int

    sources: tuple[str, ...]

    # sehuatang (色花堂) discover config
    # - sections: default section list for UI meta (planner will prefer enabled subscriptions)
    # - discover_mode: stop_tid (default) or by_date
    sehuatang_sections: tuple[str, ...]
    sehuatang_page_limit: int
    sehuatang_discover_mode: str

    t66y_sections: tuple[str, ...]
    x1080x_sections: tuple[str, ...]
    x1080x_base_url: str
    x1080x_fid: int
    x1080x_page_limit: int
    circuit_fail_threshold: int
    circuit_cool_down_s: float
    circuit_cool_down_jitter_s: float

    # planner scheduling
    planner_cron: str
    planner_run_on_start: bool
    planner_enabled: bool

    # delivery (used by delivery workers + UI)
    deliver_115_enabled: bool
    deliver_115_retry: int
    deliver_115_timeout_s: int
    deliver_115_save_path: str

    deliver_cd2_enabled: bool
    # DEPRECATED: deliver_cd2_url / deliver_cd2_api_key kept for migration only
    deliver_cd2_url: str
    deliver_cd2_api_key: str
    deliver_cd2_save_path: str

    # New CD2 config (route1): CloudAPI or gRPC (recommended: cloudapi via username/password)
    deliver_cd2_mode: str  # cloudapi | grpc
    deliver_cd2_base_url: str  # e.g. http://127.0.0.1:19798
    deliver_cd2_username: str
    deliver_cd2_password: str
    deliver_cd2_grpc_addr: str  # optional: host:port
    deliver_cd2_token: str  # optional: bearer token for grpc mode
    # optional (grpc): Some CD2 builds require cloud identity to query offline list.
    deliver_cd2_cloud_name: str
    deliver_cd2_cloud_account_id: str
    deliver_cd2_auto_mkdir: bool

    # Optional webhook secret for /cd2/task
    deliver_cd2_webhook_secret: str

    # Default TG notify policy for *delivery results* (global switch)
    # 开启：投递最终成功/失败都通知；关闭：都不通知（强制覆盖任务级别设置）
    # NOTE: This switch only affects delivery result notifications (115 + CD2)
    # and MUST NOT affect other notification categories (e.g.订阅更新/系统告警).
    deliver_notify_enabled: bool

    # Default terminal notify policy (task-level DB columns remain notify_success/notify_failed)
    deliver_notify_success: bool
    deliver_notify_failed: bool


@dataclass(frozen=True)
class CrawlerConfigRawSources:
    enabled: bool
    default_sehuatang_sections: str
    default_t66y_sections: str
    default_x1080x_sections: str


def _parse_csv(raw: str) -> tuple[str, ...]:
    raw = (raw or "").strip()
    if not raw:
        return tuple()
    parts = []
    for p in raw.replace(";", ",").split(","):
        p = p.strip()
        if p:
            parts.append(p)
    # de-dup
    out = []
    seen = set()
    for p in parts:
        if p in seen:
            continue
        seen.add(p)
        out.append(p)
    return tuple(out)


def _parse_int_csv(raw: str) -> tuple[int, ...]:
    out: list[int] = []
    for p in _parse_csv(raw):
        try:
            out.append(int(p))
        except Exception:
            continue
    return tuple(out)


def _section(cfg: dict, key: str) -> dict:
    value = cfg.get(key, {}) if isinstance(cfg, dict) else {}
    return value if isinstance(value, dict) else {}


def _cd2_section_from_settings() -> dict:
    """cd2 投递配置的真相来源：统一配置中心（pydantic Settings 读 .env 文件）。

    历史上 cd2 由 os.getenv 直读，而 .env 写入不会进 os.environ，导致配置页
    保存的 cd2 值静默不生效。迁移后改由 get_settings() 提供，使 cd2 能在配置页
    的 crawler_cd2 section 统一管理。url/api_key 为废弃别名，仅用于读取回退。
    """
    from settings.runtime import get_settings

    s = get_settings()

    def _s(attr: str) -> str:
        return str(getattr(s, attr, "") or "").strip()

    def _b(attr: str, default: bool) -> bool:
        return bool(getattr(s, attr, default))

    legacy_url = _s("CD2_URL")
    legacy_api_key = _s("CD2_API_KEY")
    return {
        "enabled": _b("CRAWLER_DELIVER_CD2_ENABLED", False),
        "url": legacy_url,
        "api_key": legacy_api_key,
        "save_path": _s("CRAWLER_SAVE_PATH_CD2"),
        "mode": _s("CRAWLER_DELIVER_CD2_MODE") or "cloudapi",
        "base_url": _s("CRAWLER_DELIVER_CD2_BASE_URL") or legacy_url,
        "username": _s("CRAWLER_DELIVER_CD2_USERNAME"),
        "password": _s("CRAWLER_DELIVER_CD2_PASSWORD"),
        "grpc_addr": _s("CRAWLER_DELIVER_CD2_GRPC_ADDR"),
        "token": _s("CRAWLER_DELIVER_CD2_TOKEN") or legacy_api_key,
        "cloud_name": _s("CRAWLER_DELIVER_CD2_CLOUD_NAME"),
        "cloud_account_id": _s("CRAWLER_DELIVER_CD2_CLOUD_ACCOUNT_ID"),
        "auto_mkdir": _b("CRAWLER_DELIVER_CD2_AUTO_MKDIR", True),
        "webhook_secret": _s("CRAWLER_DELIVER_CD2_WEBHOOK_SECRET"),
    }


def read_env_defaults() -> tuple[dict, CrawlerConfigRawSources]:
    enabled = env_int("CRAWLER_ENABLED", 1) == 1
    raw = CrawlerConfigRawSources(
        enabled=enabled,
        default_sehuatang_sections="国产原创,亚洲无码原创,亚洲有码原创,高清中文字幕,素人有码系列,4K原版,VR视频区,欧美无码,动漫原创,三级写真,韩国主播",
        default_t66y_sections="亚洲无码原创,亚洲有码原创,欧美原创,动漫原创,国产原创,中字原创,AI破解原创",
        default_x1080x_sections="",
    )
    deliver_notify_enabled_raw = env_int("CRAWLER_DELIVER_NOTIFY_ENABLED", -1)
    notify_enabled = deliver_notify_enabled_raw == 1 if deliver_notify_enabled_raw in (0, 1) else True
    cfg = {
        "crawler": {
            "enabled": enabled,
            "http_concurrency": max(1, env_int("CRAWLER_HTTP_CONCURRENCY", 10)),
            "browser_concurrency": max(1, env_int("CRAWLER_BROWSER_CONCURRENCY", 2)),
            "offline_concurrency": max(1, env_int("CRAWLER_OFFLINE_CONCURRENCY", 3)),
            "poll_interval_ms": max(100, env_int("CRAWLER_JOB_POLL_INTERVAL_MS", 500)),
            "sources": list(_parse_csv(_env_str("CRAWLER_SOURCES", ""))),
            "web_access": {
                "enabled": env_int("CRAWLER_WEB_ACCESS_ENABLED", 1) == 1,
                "timeout_s": max(3.0, env_float("CRAWLER_WEB_ACCESS_TIMEOUT_S", float(env_int("CRAWLER_HTTP_TIMEOUT_S", 25)))),
                "max_attempts": max(1, env_int("CRAWLER_WEB_ACCESS_MAX_ATTEMPTS", 2)),
                "session_ttl_s": max(1.0, env_float("CRAWLER_WEB_ACCESS_SESSION_TTL_S", 12 * 3600.0)),
                "preheat_enabled": env_int("CRAWLER_WEB_ACCESS_PREHEAT_ENABLED", 0) == 1,
                "preheat_interval_s": max(30.0, env_float("CRAWLER_WEB_ACCESS_PREHEAT_INTERVAL_S", 900.0)),
                "circuit_fail_threshold": max(1, env_int("CRAWLER_CIRCUIT_FAIL_THRESHOLD", 4)),
                "circuit_cool_down_s": max(1.0, env_float("CRAWLER_CIRCUIT_COOL_DOWN_S", 60.0)),
                "circuit_cool_down_jitter_s": max(0.0, env_float("CRAWLER_CIRCUIT_COOL_DOWN_JITTER_S", 30.0)),
            },
        },
        "network": {
            "user_agent": _env_str(
                "CRAWLER_USER_AGENT",
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
            ),
            "proxy_url": _env_str("CRAWLER_PROXY_URL", ""),
            "timeout_s": max(3, env_int("CRAWLER_HTTP_TIMEOUT_S", 25)),
            "locale": _env_str("CRAWLER_BROWSER_LOCALE", "zh-CN"),
            "timezone_id": _env_str("CRAWLER_BROWSER_TIMEZONE", "Asia/Shanghai"),
        },
        "browser": {"type": _env_str("CRAWLER_BROWSER_TYPE", "chromium") or "chromium"},
        "runtime": {
            "heartbeat_interval_s": max(5, env_int("CRAWLER_HEARTBEAT_INTERVAL_S", 20)),
            "job_stale_timeout_s": max(30, env_int("CRAWLER_JOB_STALE_TIMEOUT_S", 180)),
            "delivery_stale_timeout_s": max(60, env_int("CRAWLER_DELIVERY_STALE_TIMEOUT_S", 900)),
            "reaper_interval_s": max(10, env_int("CRAWLER_REAPER_INTERVAL_S", 60)),
        },
        "planner": {
            "cron": _env_str("CRAWLER_PLANNER_CRON", ""),
            "run_on_start": env_int("CRAWLER_PLANNER_RUN_ON_START", 0) == 1,
            "enabled": env_int("CRAWLER_PLANNER_ENABLED", 0) == 1,
        },
        "deliver_115": {
            "enabled": env_int("CRAWLER_DELIVER_115_ENABLED", 0) == 1,
            "retry": max(0, env_int("CRAWLER_DELIVER_115_RETRY", 3)),
            "timeout_s": max(5, env_int("CRAWLER_DELIVER_115_TIMEOUT_S", 30)),
            "save_path": _env_str("CRAWLER_SAVE_PATH_115", "").strip(),
        },
        "deliver": {
            "notify_enabled": (env_int("CRAWLER_DELIVER_NOTIFY_ENABLED", -1) == 1 if env_int("CRAWLER_DELIVER_NOTIFY_ENABLED", -1) in (0, 1) else None),
            "notify_success": bool(notify_enabled),
            "notify_failed": bool(notify_enabled),
        },
        "deliver_cd2": _cd2_section_from_settings(),
        "sehuatang": {
            "sections": list(_parse_csv(_env_str("CRAWLER_SEHUATANG_SECTIONS", raw.default_sehuatang_sections))),
            "page_limit": max(1, env_int("CRAWLER_SEHUATANG_PAGE_LIMIT", 9)),
            "discover_mode": _env_str("CRAWLER_SEHUATANG_DISCOVER_MODE", "stop_tid") or "stop_tid",
        },
        "t66y": {"sections": list(_parse_csv(_env_str("CRAWLER_T66Y_SECTIONS", raw.default_t66y_sections)))},
        "x1080x": {
            "sections": list(_parse_csv(_env_str("CRAWLER_X1080X_SECTIONS", raw.default_x1080x_sections))),
            "base_url": _env_str("CRAWLER_X1080X_BASE_URL", "https://agaghhh.cc"),
            "fid": max(1, env_int("CRAWLER_X1080X_FID", 244)),
            "page_limit": max(1, env_int("CRAWLER_X1080X_PAGE_LIMIT", 9)),
        },
    }
    return cfg, raw


def read_override_file() -> dict:
    overrides = _read_overrides()
    return overrides if isinstance(overrides, dict) else {}


def normalize_scalar_fields(cfg: dict) -> dict:
    crawler_cfg = _section(cfg, "crawler")
    web_access_cfg = crawler_cfg.get("web_access", {})
    if not isinstance(web_access_cfg, dict):
        web_access_cfg = {}
    crawler_cfg["web_access"] = {
        "enabled": _as_bool(
            web_access_cfg.get("enabled"),
            default=env_int("CRAWLER_WEB_ACCESS_ENABLED", 1) == 1,
        ),
        "timeout_s": max(
            3.0,
            _as_float(
                web_access_cfg.get("timeout_s"),
                env_float("CRAWLER_WEB_ACCESS_TIMEOUT_S", float(env_int("CRAWLER_HTTP_TIMEOUT_S", 25))),
            ),
        ),
        "max_attempts": max(
            1,
            _as_int(web_access_cfg.get("max_attempts"), env_int("CRAWLER_WEB_ACCESS_MAX_ATTEMPTS", 2)),
        ),
        "session_ttl_s": max(
            1.0,
            _as_float(
                web_access_cfg.get("session_ttl_s"),
                env_float("CRAWLER_WEB_ACCESS_SESSION_TTL_S", 12 * 3600.0),
            ),
        ),
        "preheat_enabled": _as_bool(
            web_access_cfg.get("preheat_enabled"),
            default=env_int("CRAWLER_WEB_ACCESS_PREHEAT_ENABLED", 0) == 1,
        ),
        "preheat_interval_s": max(
            30.0,
            _as_float(
                web_access_cfg.get("preheat_interval_s"),
                env_float("CRAWLER_WEB_ACCESS_PREHEAT_INTERVAL_S", 900.0),
            ),
        ),
        "circuit_fail_threshold": max(1, _as_int(web_access_cfg.get("circuit_fail_threshold"), 4)),
        "circuit_cool_down_s": max(1.0, _as_float(web_access_cfg.get("circuit_cool_down_s"), 60.0)),
        "circuit_cool_down_jitter_s": max(0.0, _as_float(web_access_cfg.get("circuit_cool_down_jitter_s"), 30.0)),
    }
    cfg["crawler"] = crawler_cfg
    return cfg


def normalize_source_lists(cfg: dict) -> dict:
    try:
        crawler_cfg = _section(cfg, "crawler")
        crawler_cfg["sources"] = list(normalize_sources(crawler_cfg.get("sources")))
        cfg["crawler"] = crawler_cfg
    except Exception as e:
        biz.warn_once(
            "⚠️ crawler.sources 规范化失败：已保留原始配置。建议：将 crawler.sources 配置为字符串或字符串数组。",
            key="crawler_sources_normalize_failed",
            exc=e,
        )
    return cfg


def build_config(cfg: dict, *, raw_sources: CrawlerConfigRawSources) -> CrawlerConfig:
    crawler_cfg = _section(cfg, "crawler")
    web_access_cfg = _section(crawler_cfg, "web_access")
    network_cfg = _section(cfg, "network")
    browser_cfg = _section(cfg, "browser")
    runtime_cfg = _section(cfg, "runtime")
    planner_cfg = _section(cfg, "planner")
    deliver_115_cfg = _section(cfg, "deliver_115")
    deliver_cfg = _section(cfg, "deliver")
    deliver_cd2_cfg = _section(cfg, "deliver_cd2")
    sehuatang_cfg = _section(cfg, "sehuatang")
    t66y_cfg = _section(cfg, "t66y")
    x1080x_cfg = _section(cfg, "x1080x")
    deliver_notify_enabled = _as_bool(
        deliver_cfg.get("notify_enabled"),
        default=True,
    )
    return CrawlerConfig(
        enabled=_as_bool(crawler_cfg.get("enabled"), default=raw_sources.enabled),
        db_path=_db_path(),
        http_concurrency=max(1, _as_int(crawler_cfg.get("http_concurrency"), 10)),
        browser_concurrency=max(1, _as_int(crawler_cfg.get("browser_concurrency"), 2)),
        offline_concurrency=max(1, _as_int(crawler_cfg.get("offline_concurrency"), 3)),
        poll_interval_ms=max(100, _as_int(crawler_cfg.get("poll_interval_ms"), 500)),
        network_user_agent=str(network_cfg.get("user_agent") or "").strip(),
        network_proxy_url=str(network_cfg.get("proxy_url") or "").strip(),
        network_timeout_s=max(3, _as_int(network_cfg.get("timeout_s"), 25)),
        network_locale=str(network_cfg.get("locale") or "zh-CN").strip() or "zh-CN",
        network_timezone_id=str(network_cfg.get("timezone_id") or "Asia/Shanghai").strip() or "Asia/Shanghai",
        browser_type=str(browser_cfg.get("type") or "chromium").strip().lower() or "chromium",
        web_access_enabled=bool(web_access_cfg.get("enabled")),
        web_access_timeout_s=float(web_access_cfg.get("timeout_s")),
        web_access_max_attempts=int(web_access_cfg.get("max_attempts")),
        web_access_session_ttl_s=float(web_access_cfg.get("session_ttl_s")),
        web_access_preheat_enabled=bool(web_access_cfg.get("preheat_enabled")),
        web_access_preheat_interval_s=float(web_access_cfg.get("preheat_interval_s")),
        heartbeat_interval_s=max(5, _as_int(runtime_cfg.get("heartbeat_interval_s"), 20)),
        job_stale_timeout_s=max(30, _as_int(runtime_cfg.get("job_stale_timeout_s"), 180)),
        delivery_stale_timeout_s=max(60, _as_int(runtime_cfg.get("delivery_stale_timeout_s"), 900)),
        reaper_interval_s=max(10, _as_int(runtime_cfg.get("reaper_interval_s"), 60)),
        sources=normalize_sources(crawler_cfg.get("sources")),
        sehuatang_sections=_as_str_list(sehuatang_cfg.get("sections")),
        sehuatang_page_limit=max(1, _as_int(sehuatang_cfg.get("page_limit"), 9)),
        sehuatang_discover_mode=str(sehuatang_cfg.get("discover_mode") or "stop_tid").strip() or "stop_tid",
        t66y_sections=_as_str_list(t66y_cfg.get("sections")),
        x1080x_sections=_as_str_list(x1080x_cfg.get("sections")),
        x1080x_base_url=str(x1080x_cfg.get("base_url") or "https://agaghhh.cc").strip().rstrip("/"),
        x1080x_fid=max(1, _as_int(x1080x_cfg.get("fid"), 244)),
        x1080x_page_limit=max(1, _as_int(x1080x_cfg.get("page_limit"), 9)),
        circuit_fail_threshold=max(1, _as_int(web_access_cfg.get("circuit_fail_threshold"), 4)),
        circuit_cool_down_s=max(1.0, _as_float(web_access_cfg.get("circuit_cool_down_s"), 60.0)),
        circuit_cool_down_jitter_s=max(0.0, _as_float(web_access_cfg.get("circuit_cool_down_jitter_s"), 30.0)),
        planner_cron=str(planner_cfg.get("cron") or "0 3 * * *").strip() or "0 3 * * *",
        planner_run_on_start=_as_bool(planner_cfg.get("run_on_start"), default=False),
        planner_enabled=_as_bool(planner_cfg.get("enabled"), default=True),
        deliver_115_enabled=_as_bool(deliver_115_cfg.get("enabled"), default=False),
        deliver_115_retry=int(deliver_115_cfg.get("retry") or 3),
        deliver_115_timeout_s=int(deliver_115_cfg.get("timeout_s") or 30),
        deliver_115_save_path=str(deliver_115_cfg.get("save_path") or "").strip(),
        deliver_cd2_enabled=_as_bool(deliver_cd2_cfg.get("enabled"), default=False),
        deliver_cd2_url=str(deliver_cd2_cfg.get("url") or "").strip(),
        deliver_cd2_api_key=str(deliver_cd2_cfg.get("api_key") or "").strip(),
        deliver_cd2_save_path=str(deliver_cd2_cfg.get("save_path") or "").strip(),
        deliver_cd2_mode=str(deliver_cd2_cfg.get("mode") or "cloudapi").strip() or "cloudapi",
        deliver_cd2_base_url=str(deliver_cd2_cfg.get("base_url") or deliver_cd2_cfg.get("url") or "").strip(),
        deliver_cd2_username=str(deliver_cd2_cfg.get("username") or "").strip(),
        deliver_cd2_password=str(deliver_cd2_cfg.get("password") or "").strip(),
        deliver_cd2_grpc_addr=str(deliver_cd2_cfg.get("grpc_addr") or "").strip(),
        deliver_cd2_token=str(deliver_cd2_cfg.get("token") or deliver_cd2_cfg.get("api_key") or "").strip(),
        deliver_cd2_cloud_name=str(deliver_cd2_cfg.get("cloud_name") or deliver_cd2_cfg.get("cloudName") or "").strip(),
        deliver_cd2_cloud_account_id=str(deliver_cd2_cfg.get("cloud_account_id") or deliver_cd2_cfg.get("cloudAccountId") or "").strip(),
        deliver_cd2_auto_mkdir=_as_bool(deliver_cd2_cfg.get("auto_mkdir"), default=True),
        deliver_cd2_webhook_secret=str(deliver_cd2_cfg.get("webhook_secret") or "").strip(),
        deliver_notify_enabled=deliver_notify_enabled,
        deliver_notify_success=_as_bool(deliver_cfg.get("notify_success"), default=deliver_notify_enabled),
        deliver_notify_failed=_as_bool(deliver_cfg.get("notify_failed"), default=deliver_notify_enabled),
    )


def load_crawler_config() -> CrawlerConfig:
    cfg, raw_sources = read_env_defaults()
    overrides = read_override_file()
    for key in (
        "crawler",
        "planner",
        "network",
        "browser",
        "runtime",
        "deliver_115",
        "deliver",
        # 注意：deliver_cd2 已迁移到统一配置中心（.env + pydantic Settings），
        # 不再从 override JSON 合并，避免两套配置来源打架。
        "deliver_saver",
        "sehuatang",
        "t66y",
        "x1080x",
    ):
        if isinstance(overrides.get(key), dict) and isinstance(cfg.get(key), dict):
            cfg[key].update(overrides[key])

    # 115 has one effective state for the BFF, explicit target validation, and
    # workers.  A stored/env switch wins when present; otherwise a configured
    # cookie is the opt-in.  The override block is checked last so legacy UI
    # values remain authoritative without requiring a second hidden switch.
    explicit_115, cookie_configured = read_115_delivery_state()
    override_115 = overrides.get("deliver_115")
    if isinstance(override_115, dict):
        raw_override = override_115.get("enabled")
        if raw_override is not None and str(raw_override).strip():
            explicit_115 = raw_override
    cfg.setdefault("deliver_115", {})["enabled"] = resolve_115_delivery_enabled(
        explicit_value=explicit_115,
        cookie_configured=cookie_configured,
    )
    # 显式环境变量应保持最高运行时优先级。override JSON 可能保留管理页旧值；
    # 测试和容器部署仍需要 CRAWLER_BROWSER_TYPE 可确定地覆盖它。
    browser_type_env = _env_str("CRAWLER_BROWSER_TYPE", "")
    if browser_type_env:
        cfg.setdefault("browser", {})["type"] = browser_type_env
    cfg = normalize_scalar_fields(cfg)
    cfg = normalize_source_lists(cfg)
    return build_config(cfg, raw_sources=raw_sources)

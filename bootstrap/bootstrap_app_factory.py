from __future__ import annotations

import os
import secrets
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from starlette.types import Scope

from admin.routes import router as admin_router
from api.router import build_api_router
from bootstrap.bootstrap_lifespan import build_lifespan
from bootstrap.bootstrap_preflight import compute_runtime_paths
from bootstrap.http_errors import register_exception_handlers
from bootstrap.request_logging import add_request_logging_middleware
from core.env_secrets import plaintext_process_env_keys
from core.env_utils import env_int
from core.exceptions.base import ConfigurationError
from core.exceptions.policy import build_runtime_policy_details, runtime_policy_log_kwargs
from core.legacy_migrations import (
    StartupEnvReport,
    log_startup_env_report,
    migrate_env_local_to_env,
    scrub_legacy_env_local_secrets,
    seal_plaintext_env_secrets,
    unsealed_env_secrets,
)
from core.logging import get_biz_logger, init_logging, log_ok, log_run
from core.middleware.response_envelope import add_response_envelope_middleware
from core.plugins import load_plugins
from core.roles import is_api_role, is_worker_role
from core.runtime_env import get_admin_session_secret_path
from ports.settings_provider import set_settings_provider
from services.crawler.cd2_env_migration import migrate_cd2_overrides_to_env
from settings.runtime import get_settings, reload_settings, set_settings

biz = get_biz_logger(__name__)


class NoCacheStaticFiles(StaticFiles):
    """StaticFiles with aggressive no-cache headers.

    Some browsers (especially iOS Safari / in-app webviews) are extremely
    aggressive in caching HTML fetched from a static mount like /templates.
    This breaks "I replaced the package but UI didn't change".
    """

    async def get_response(self, path: str, scope: Scope):
        resp = await super().get_response(path, scope)
        if resp.status_code == 200:
            resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            resp.headers["Pragma"] = "no-cache"
            resp.headers["Expires"] = "0"
        return resp


class _PluginLoadSettingsView:
    def __init__(self, base_settings: object, modules: list[str], *, strict: bool) -> None:
        self._base_settings = base_settings
        self.PLUGINS = ",".join(modules)
        self.CONFIG_STRICT = strict
        self.PLUGINS_STRICT = strict

    def __getattr__(self, name: str) -> object:
        return getattr(self._base_settings, name)


def _parse_plugin_module_names(raw: object) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        return [text for item in raw if (text := str(item).strip())]

    text = str(raw or "").strip()
    if not text:
        return []

    modules: list[str] = []
    current = ""
    for ch in text:
        if ch in ",;\n\t ":
            if current.strip():
                modules.append(current.strip())
            current = ""
            continue
        current += ch

    if current.strip():
        modules.append(current.strip())

    deduped: list[str] = []
    seen: set[str] = set()
    for module in modules:
        if module in seen:
            continue
        seen.add(module)
        deduped.append(module)
    return deduped


def _load_plugins_with_optional_policy(*, settings: object, plugin_registry: object, app: FastAPI) -> list[str]:
    configured_plugins = _parse_plugin_module_names(getattr(settings, "PLUGINS", ""))
    optional_plugins = set(_parse_plugin_module_names(os.getenv("OPTIONAL_PLUGINS", "")))
    required_plugins = [module for module in configured_plugins if module not in optional_plugins]
    explicitly_optional_plugins = [module for module in configured_plugins if module in optional_plugins]

    loaded_plugins: list[str] = []

    if required_plugins:
        try:
            required_settings = _PluginLoadSettingsView(settings, required_plugins, strict=True)
            loaded_plugins.extend(load_plugins(required_settings, registry=plugin_registry, app=app))
        except Exception as exc:
            biz.fail(
                "❌ 必需插件加载失败：服务启动已中止。建议：请检查 PLUGINS / OPTIONAL_PLUGINS 配置与插件依赖，并查看 traceback 定位原因。",
                模块=",".join(required_plugins),
                exc=exc,
                **runtime_policy_log_kwargs("cfg.plugin.required_failed"),
            )
            raise ConfigurationError(
                "required plugins failed to load: " + ", ".join(required_plugins),
                cause=exc,
                context=build_runtime_policy_details("cfg.plugin.required_failed"),
                error_code="cfg.plugin.required_failed",
            ) from exc

    if explicitly_optional_plugins:
        try:
            before_router_count = len(getattr(plugin_registry, "routers", []))
            optional_settings = _PluginLoadSettingsView(settings, explicitly_optional_plugins, strict=False)
            loaded_plugins.extend(load_plugins(optional_settings, registry=plugin_registry, app=app))
            for spec in getattr(plugin_registry, "routers", [])[before_router_count:]:
                spec.optional = True
        except Exception as exc:
            biz.warn_once(
                "⚠️ 可选插件加载失败：已按 optional 策略降级，不影响主服务启动。建议：请检查 OPTIONAL_PLUGINS 中对应插件的依赖与版本。",
                key="optional_plugins:load_failed",
                exc=exc,
                模块=",".join(explicitly_optional_plugins),
            )

    missing_required_plugins = [module for module in required_plugins if module not in loaded_plugins]
    if missing_required_plugins:
        biz.fail(
            "❌ 必需插件未完成加载：服务启动已中止。建议：请检查 PLUGINS / OPTIONAL_PLUGINS 配置、插件 API 兼容性与启动日志。",
            模块=",".join(missing_required_plugins),
            **runtime_policy_log_kwargs("cfg.plugin.required_failed"),
        )
        raise ConfigurationError(
            "required plugins failed to load: " + ", ".join(missing_required_plugins),
            context=build_runtime_policy_details("cfg.plugin.required_failed"),
            error_code="cfg.plugin.required_failed",
        )

    missing_optional_plugins = [module for module in explicitly_optional_plugins if module not in loaded_plugins]
    if missing_optional_plugins:
        biz.warn_once(
            "⚠️ 可选插件未完成加载：已按 optional 策略降级，不影响主服务启动。建议：请检查 OPTIONAL_PLUGINS 中对应插件的依赖与版本。",
            key="optional_plugins:missing",
            模块=",".join(missing_optional_plugins),
        )

    return loaded_plugins


def _include_plugin_router_or_raise(*, app: FastAPI, spec: object, worker_mode: bool = False) -> None:
    router = spec.router
    prefix = getattr(router, "prefix", "")
    warn_key = "plugin_router_include_failed_worker" if worker_mode else "plugin_router_include_failed"
    worker_suffix = "（worker）" if worker_mode else ""

    try:
        app.include_router(router, **(getattr(spec, "kwargs", None) or {}))
        biz.ok(f"✅ 插件路由已加载{worker_suffix}", 前缀=prefix)
    except Exception as exc:
        if bool(getattr(spec, "optional", False)):
            biz.warn_once(
                f"⚠️ 插件路由加载失败{worker_suffix}：该插件的 HTTP 路由将不可用（不影响其余服务）。建议：请检查插件版本/依赖，并查看 traceback 定位具体原因。",
                key=f"{warn_key}:{prefix}",
                前缀=prefix,
                exc=exc,
            )
            return

        biz.fail(
            f"❌ 必需插件路由加载失败{worker_suffix}：服务启动已中止。建议：请检查对应插件路由实现与依赖，并查看 traceback 定位原因。",
            前缀=prefix,
            exc=exc,
            **runtime_policy_log_kwargs("cfg.plugin.required_failed"),
        )
        raise ConfigurationError(
            f"required plugin router failed: {prefix or '<unknown>'}",
            cause=exc,
            context=build_runtime_policy_details("cfg.plugin.required_failed"),
            error_code="cfg.plugin.required_failed",
        ) from exc


def _read_admin_session_secret(secret_path: Path) -> str | None:
    try:
        if secret_path.exists():
            raw = secret_path.read_text(encoding="utf-8").strip()
            if raw:
                return raw
    except Exception as e:
        biz.warn_once("启动：read admin session secret 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
    return None


def _best_effort_chmod_secret(secret_path: Path) -> None:
    try:
        os.chmod(secret_path, 0o600)
    except (OSError, AttributeError):
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：管理员会话密钥文件权限设置失败（已忽略） - 路径={secret_path}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )


def _write_new_admin_session_secret(secret_path: Path, new_secret: str) -> str | None:
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with secret_path.open("x", encoding="utf-8") as f:
            f.write(new_secret)
            f.write("\n")
        _best_effort_chmod_secret(secret_path)
        return new_secret
    except FileExistsError:
        for _ in range(5):
            v = _read_admin_session_secret(secret_path)
            if v:
                return v
            time.sleep(0.05)
    return None


def _get_or_create_admin_session_secret() -> str:
    """Return a stable, strong secret for SessionMiddleware."""
    s = get_settings()
    if getattr(s, "ADMIN_SESSION_SECRET", None):
        return str(s.ADMIN_SESSION_SECRET)

    secret_path = get_admin_session_secret_path()
    existing = _read_admin_session_secret(secret_path)
    if existing:
        _best_effort_chmod_secret(secret_path)
        return existing

    new_secret = secrets.token_urlsafe(48)
    try:
        written = _write_new_admin_session_secret(secret_path, new_secret)
        if written:
            return written
    except Exception as e:
        biz.warn_once("启动：写入 admin session secret 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        raise ConfigurationError(
            "admin session secret cannot be persisted",
            cause=e,
            context={"secret_path": str(secret_path)},
        ) from e
    raise ConfigurationError(
        "admin session secret cannot be persisted",
        context={"secret_path": str(secret_path)},
    )


def _mount_spa_assets(app: FastAPI, base_dir: Path) -> None:
    """Expose the Vue 3 SPA's built assets at ``/assets``.

    Output of ``pnpm build`` lives at ``frontend/dist/assets/``. SPA 入口 HTML
    通过 ``admin/_spa_html.py`` 注入 hashed 文件名后，浏览器从 ``/assets/<hash>.*``
    直接拉取静态资源。
    """
    spa_assets_dir = base_dir / "frontend" / "dist" / "assets"
    app.mount(
        "/assets",
        StaticFiles(directory=str(spa_assets_dir), check_dir=False),
        name="spa_assets",
    )


def _mount_forward_bridges(app: FastAPI, forward_app: FastAPI) -> None:
    """Mount the Forward bridge and the Rex bridge that shares its subscription state (API role)."""
    log_run(biz, "▶️ 挂载转发入口：开始。", step="mount_forward", phase="start")
    app.mount("/forward", forward_app)
    log_ok(biz, "✅ 挂载转发入口完成：/forward 已可访问。", step="mount_forward", phase="done")
    from forward_bridge import routes as forward_routes
    from rex_bridge.main import build_rex_app

    rex_app = build_rex_app()
    app.mount("/rex", rex_app, name="rex")
    app.state.rex_service = rex_app.state.rex_service
    app.state.rex_shared_state = forward_routes._STATE


def _run_startup_env_migrations() -> StartupEnvReport:
    """启动期一次性 env 迁移（最佳努力），必须在首次构建 Settings 单例之前完成。

    返回迁移结果：这里还没 init_logging，INFO 会被丢掉，由 create_app 在日志就绪后记。

    - Backward-compat: v1.5.x used ENV_LOCAL_PATH (.env.local). v1.6.x uses a
      single ENV_PATH (.env). Migrate legacy keys so upgrades don't look like a
      "fresh install".
    - cd2 投递配置已迁移到统一配置中心（.env + pydantic Settings）。把历史上存放
      在 crawler_overrides.json 的 deliver_cd2 块一次性搬进 .env（幂等、最佳努力），
      避免已部署用户的 cd2 配置在升级后“看起来被清空”。
    - 密钥改为加密保存：把 .env 里还是明文的就地换成密文。放在上面两项之后，
      它们带进来的明文也一起加密；之后从 .env.local 删掉 .env 里已有的密钥，不留明文副本。
    - 上面的迁移会写入 .env。但 import 期的副作用（如 forward_bridge.auth 在模块
      加载时调用 get_settings()）可能已用“迁移前”的 .env 构建并缓存了全局 Settings
      单例。这里强制 best-effort 重载，丢弃陈旧单例、按迁移后的 .env 重建，否则首次
      get_settings() 会返回迁移前的陈旧实例（cd2 等迁移值“看起来没生效”）。
    """

    report = StartupEnvReport(env_local_copied=migrate_env_local_to_env())
    report.cd2_moved = migrate_cd2_overrides_to_env()
    report.sealed_keys = seal_plaintext_env_secrets()
    report.env_local_scrubbed = scrub_legacy_env_local_secrets()
    report.seal_blocked, report.seal_blocked_keys = unsealed_env_secrets()
    report.process_env_plaintext = plaintext_process_env_keys()
    reload_settings()
    return report


def _init_logging_after_migrations(log_level: str, env_report: StartupEnvReport | None) -> None:
    """初始化日志，再补记启动迁移的结果：迁移跑在日志初始化之前，当时的 INFO 会被丢掉。"""
    init_logging(log_level)
    if env_report is not None:
        log_startup_env_report(env_report)


def create_app() -> FastAPI:
    """Create the FastAPI app (logging, wiring, routers, lifespan)."""

    env_report = _run_startup_env_migrations()

    s = get_settings()
    # Explicitly bind the singleton instance so all modules share the same object
    # (and tests can inject a Settings instance via set_settings()).
    set_settings(s)
    # Bind settings provider port (P1): deeper layers depend on ports.settings_provider.
    settings_provider = get_settings
    set_settings_provider(settings_provider)
    _init_logging_after_migrations(s.LOG_LEVEL, env_report)

    # Forward bridge (optional)
    forward_app_local = None
    try:
        from forward_bridge.main import app as _forward_app

        forward_app_local = _forward_app
        log_ok(biz, "✅ 转发桥模块已加载：已启用转发功能（/forward）。")
    except Exception:
        biz.warn_once(
            "⚠️ 转发桥模块加载失败：已自动禁用转发功能（不影响主服务）。"
            "建议：请检查 forward_bridge 相关依赖是否已安装、包路径是否正确，并查看 traceback 定位原因。",
            key="forward_bridge:import_failed",
            exc_info=True,
        )
        forward_app_local = None

    log_run(biz, "▶️ 启动服务：创建应用实例。")
    try:
        role = "all" if (is_worker_role() and is_api_role()) else ("worker" if is_worker_role() else "api")
    except (AttributeError, TypeError) as e:
        biz.detail(f"应用角色判断失败，使用默认值 - 原因={type(e).__name__}")
        role = "api"
    log_run(biz, f"ℹ️ 服务角色：{role}。")

    base_dir = Path(__file__).resolve().parents[1]

    poster_cache_dir, recent_store_path, _ = compute_runtime_paths()

    # Recent entries limits
    store_max = env_int("RECENT_ENTRIES_STORE_MAX", 50)
    display_max = env_int("RECENT_ENTRIES_DISPLAY_MAX", 12)
    api_max = env_int("RECENT_ENTRIES_API_MAX", store_max)

    lifespan = build_lifespan(
        settings=s,
        poster_cache_dir=poster_cache_dir,
        recent_store_path=recent_store_path,
        store_max=store_max,
        display_max=display_max,
        api_max=api_max,
        settings_provider=settings_provider,
    )

    app = FastAPI(title=s.APP_NAME, version=s.APP_VERSION, lifespan=lifespan)
    # Make Settings discoverable for dependency injection / debugging.
    app.state.settings = s

    # Plugin registry: plugins can add routers and lifecycle hooks.
    from core.plugins import PluginRegistry

    plugin_registry = PluginRegistry()
    app.state.plugin_registry = plugin_registry

    app.state.loaded_plugins = _load_plugins_with_optional_policy(settings=s, plugin_registry=plugin_registry, app=app)

    # Consistent error responses + safe trace_id propagation
    register_exception_handlers(app=app, settings=s)

    # Request logging + metrics + ContextVar binding
    add_request_logging_middleware(app=app)

    # Consistent API response envelope for /admin + /api
    add_response_envelope_middleware(app)

    # Split deployment:

    if is_api_role():
        app.add_middleware(
            SessionMiddleware,
            secret_key=_get_or_create_admin_session_secret(),
            session_cookie=str(getattr(s, "ADMIN_SESSION_COOKIE_NAME", "emby_admin_session") or "emby_admin_session"),
            max_age=int(getattr(s, "ADMIN_SESSION_MAX_AGE_SEC", 7 * 24 * 3600) or (7 * 24 * 3600)),
            same_site=str(getattr(s, "ADMIN_SESSION_SAMESITE", "lax") or "lax"),
            https_only=bool(getattr(s, "ADMIN_SESSION_HTTPS_ONLY", False)),
        )

        log_run(biz, "▶️ 挂载静态资源：开始。", step="mount_static", phase="start")
        app.mount("/static", NoCacheStaticFiles(directory=str(base_dir / "static")), name="static")
        _mount_spa_assets(app, base_dir)
        log_ok(biz, "✅ 挂载静态资源完成：静态文件已可访问。", step="mount_static", phase="done")

        # Poster cache mount (robust)
        try:
            poster_cache_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            biz.warn(
                "⚠️ 海报缓存目录不可用（跳过严格检查）：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                目录=str(poster_cache_dir),
                exc_info=True,
            )
        log_run(biz, "▶️ 挂载海报缓存目录：开始。", step="mount_poster_cache", phase="start")
        app.mount("/poster_cache", StaticFiles(directory=str(poster_cache_dir), check_dir=False), name="poster_cache")
        log_ok(biz, "✅ 挂载海报缓存目录完成。", step="mount_poster_cache", phase="done")

        if forward_app_local is not None:
            _mount_forward_bridges(app, forward_app_local)

        log_run(biz, "▶️ 注册管理后台路由：开始。", step="router_admin", phase="start")
        app.include_router(admin_router)
        log_ok(biz, "✅ 管理后台路由已注册。", step="router_admin", phase="done")
        log_run(biz, "▶️ 注册 API 路由：开始。", step="router_api", phase="start")
        app.include_router(build_api_router())
        log_ok(biz, "✅ API 路由已注册。", step="router_api", phase="done")

        # Include routers contributed by plugins (API role only by default).
        # Add these AFTER core/admin routers so built-in routes take precedence.
        for spec in getattr(plugin_registry, "routers", []):
            if getattr(spec, "api_only", True) is False or is_api_role():
                _include_plugin_router_or_raise(app=app, spec=spec)
    else:
        if forward_app_local is not None:
            app.mount("/forward", forward_app_local)

        @app.get("/health")
        async def worker_health() -> JSONResponse:
            """Minimal health endpoint for worker-only deployments."""
            return JSONResponse(
                {
                    "ok": True,
                    "role": "worker",
                    "detail": "worker 角色仅保留 /health 健康检查接口，其它 HTTP 路由默认不暴露",
                }
            )

        log_ok(
            biz,
            "✅ Worker 角色已启用最小健康检查路由：仅保留 /health 供容器探针使用，其它 HTTP 接口默认不暴露。",
            step="router",
            phase="worker_health_ready",
            detail="APP_ROLE=worker",
        )

        # In worker-only role we avoid exposing extra HTTP endpoints by default.
        # Plugins can override via registry.add_router(..., api_only=False).
        for spec in getattr(plugin_registry, "routers", []):
            if getattr(spec, "api_only", True) is False:
                _include_plugin_router_or_raise(app=app, spec=spec, worker_mode=True)

    return app

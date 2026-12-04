from __future__ import annotations

import asyncio
import os
from collections import deque
from dataclasses import asdict
from pathlib import Path
from typing import Any, Optional, Tuple

from application.recent_entries import RecentEntriesConfig, RecentEntriesStore
from application.usecases.subscription_entrypoints import native_selected, set_legacy_subscription_backend
from core.admin_auth import (
    hash_password,
    load_admin_credentials,
    save_admin_credentials,
)
from core.cache import PosterCache
from core.context import AppContext
from core.env_utils import env_str
from core.exceptions import build_degraded_context
from core.exceptions.base import ConfigurationError
from core.log_helper import log_helper
from core.logging import get_biz_logger, get_biz_logger_adapter, log_ok, log_run
from core.media_identity import normalize_event
from core.state_compat import expose_ctx
from core.task_registry import TaskRegistry
from domain.models import NotificationContent
from notifier.dedup import Deduper
from notifier.hooked_notifier import HookedNotifier
from notifier.notifier_factory import build_base_notifier, build_notifier
from notifier.notifiers.base import DummyNotifier, Notifier
from notifier.notifiers.registry import NotifierRegistry, register_builtins
from notifier.worker import NotificationWorker

biz = get_biz_logger(__name__)
logger = get_biz_logger_adapter(__name__)


@log_helper
def _warn_bootstrap(
    message: str,
    *,
    key: str,
    site: str,
    reason: str,
    exc: BaseException | None = None,
    exc_info: Any = False,
    **kwargs: Any,
) -> None:
    if exc is not None and exc_info is False:
        exc_info = True
    logger.warn_once(
        message,
        key=key,
        site=site,
        reason=reason,
        degraded=asdict(
            build_degraded_context(
                source=site,
                reason=reason,
                recovered_by="bootstrap.bootstrap_wiring.warn_once",
                impact_scope="bootstrap_wiring",
            )
        ),
        exc_info=exc_info,
        **kwargs,
    )


def _resolve_initial_admin_password() -> str:
    configured = env_str("ADMIN_INITIAL_PASSWORD", "").strip()
    if configured:
        return configured

    # 未配置 ADMIN_INITIAL_PASSWORD 时使用固定默认口令 admin，便于首次开箱登录；
    # 首次登录强制改密（init 时 must_change_password=True）作为安全兜底。
    biz.warn(
        "⚠️ 未配置 ADMIN_INITIAL_PASSWORD：使用默认初始密码 admin，首次登录将强制改密。建议：生产环境请通过 ADMIN_INITIAL_PASSWORD 设置强密码。",
        stage="bootstrap",
        module="admin_auth",
        policy="default-admin-force-change",
    )
    return "admin"


def _resolve_initial_admin_password_path(settings: Any) -> Path:
    configured = env_str("ADMIN_INIT_PASSWORD_PATH", "").strip()
    if configured:
        return Path(configured)

    admin_password_file = str(getattr(settings, "ADMIN_PASSWORD_FILE", "") or "").strip()
    if admin_password_file:
        return Path(admin_password_file).resolve().parent / ".admin_init_password"

    return Path("/data/.admin_init_password")


def _remove_admin_credentials_file_best_effort(settings: Any) -> None:
    path = str(getattr(settings, "ADMIN_PASSWORD_FILE", "") or "").strip()
    if not path:
        return

    try:
        Path(path).unlink(missing_ok=True)
    except OSError as e:
        _warn_bootstrap(
            f"⚠️ 管理员凭据回滚失败：已忽略本地凭据文件清理失败，主流程将继续。建议：检查路径权限后手动清理。路径={path}，原因={type(e).__name__}",
            key="bootstrap:admin_credentials_rollback_failed",
            site="bootstrap._remove_admin_credentials_file_best_effort.unlink_credentials",
            reason="admin_credentials_rollback_failed",
            exc=e,
        )


async def init_persistence(
    *,
    app: Any,
    settings: Any,
    poster_cache_dir: Path,
    recent_store_path: Path,
    store_max: int,
    display_max: int,
    api_max: int,
) -> Tuple[PosterCache, RecentEntriesStore, Optional[deque]]:
    poster_cache = PosterCache(poster_cache_dir)
    log_run(biz, "▶️ 启动准备：清理过期海报缓存（如有）。")
    await asyncio.to_thread(poster_cache.evict_if_needed)
    log_ok(biz, "✅ 海报缓存就绪。")

    recent_cfg = RecentEntriesConfig(store_max=store_max, display_max=display_max, api_max=api_max)
    recent_store = RecentEntriesStore(recent_store_path, poster_cache, recent_cfg)
    log_run(biz, "▶️ 启动准备：加载最近入库记录。")
    await recent_store.load()
    log_ok(biz, "✅ 最近入库记录已加载。")

    # Debug history (optional)
    history: Optional[deque] = None
    try:
        if settings.DEBUG_ENABLE_DEBUG_API:
            size_raw = getattr(settings, "DEBUG_NOTIFICATION_HISTORY_SIZE", None)
            try:
                size = int(size_raw) if size_raw is not None else 100
            except (ValueError, TypeError) as e:
                logger.detail(f"历史大小转换失败（使用默认值 100） - size_raw={size_raw}, 原因={type(e).__name__}")
                size = 100
            if size > 0:
                history = deque(maxlen=size)
    except (ValueError, TypeError, AttributeError) as e:
        _warn_bootstrap(
            "⚠️ 调试历史初始化失败：已忽略 debug history 初始化，服务主流程继续。"
            f"建议：检查 DEBUG_ENABLE_DEBUG_API 与 DEBUG_NOTIFICATION_HISTORY_SIZE。原因={type(e).__name__}",
            key="bootstrap:debug_history_init_failed",
            site="bootstrap.init_persistence.debug_history",
            reason="debug_history_init_failed",
            exc=e,
        )
        history = None

    return poster_cache, recent_store, history


def _register_share_resolver_repo_best_effort() -> Any:
    """Register share resolver repo adapter (tg_bot storage) if available.

    This keeps application layer decoupled from tg_bot.storage.
    """

    try:
        from tg_bot.infra.share_resolver_repo import register_default_share_resolver_repo

        return register_default_share_resolver_repo()
    except Exception as e:
        _warn_bootstrap(
            "⚠️ 分享解析仓库注册失败：已忽略 repo adapter 注册失败，分享解析将继续使用降级路径。建议：检查 tg_bot 存储依赖与初始化顺序。",
            key="bootstrap:share_resolver_repo_register_failed",
            site="bootstrap._register_share_resolver_repo_best_effort.register_default_repo",
            reason="share_resolver_repo_register_failed",
            exc=e,
        )
        return None


def init_admin_credentials_or_raise(*, app: Any, settings: Any) -> None:
    """Initialize admin creds on first run.

    If credentials cannot be read/created (e.g., /data not writable), admin UI is unusable.
    Fail-fast so health isn't misleading.
    """

    try:
        creds = load_admin_credentials(settings)
        if creds is None:
            log_run(biz, "▶️ 管理后台：初始化管理员账号（首次启动）。")
            pw = _resolve_initial_admin_password()
            save_admin_credentials(
                settings.ADMIN_USERNAME,
                hash_password(pw),
                settings=settings,
                must_change_password=True,
            )
            biz.ok("✅ 管理员账号初始化完成", 用户名=settings.ADMIN_USERNAME)
            # Write initial password to a local file (avoid logs)
            p = _resolve_initial_admin_password_path(settings)
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(pw + "\n", encoding="utf-8")
                try:
                    os.chmod(str(p), 0o600)
                except (OSError, ValueError) as e:
                    _warn_bootstrap(
                        f"⚠️ 初始密码文件权限设置失败：已忽略 chmod 失败，凭据文件仍已写入。建议：手动检查文件权限。路径={p}，原因={type(e).__name__}",
                        key="bootstrap:admin_init_password_chmod_failed",
                        site="bootstrap.init_admin_credentials_or_raise.chmod_initial_password",
                        reason="admin_init_password_chmod_failed",
                        exc=e,
                    )
                    pass
                biz.ok("✅ 初始密码已写入本地文件（请尽快登录并修改密码）", 文件路径=str(p))
            except (OSError, ValueError, UnicodeEncodeError) as e:
                logger.detail(f"初始密码文件写入失败 - 路径={p}, 原因={type(e).__name__}")
                _remove_admin_credentials_file_best_effort(settings)
                raise ConfigurationError(f"admin init password file write failed: {p}") from e
            log_ok(biz, "✅ 管理员账号已初始化完成。")
        app.state.admin_credentials_ready = True
    except Exception as exc:
        app.state.admin_credentials_ready = False
        biz.fail(
            "❌ 管理员账号初始化失败：服务启动已中止。"
            "建议：请检查 ADMIN_USERNAME/ADMIN_INITIAL_PASSWORD/ADMIN_PASSWORD_FILE 配置或凭据文件权限，"
            "并查看 traceback 定位原因。",
            exc=exc,
        )
        raise ConfigurationError("admin credentials not initialized") from exc


def init_deduper(*, app: Any, settings: Any) -> Deduper:
    log_run(biz, "▶️ 去重组件：初始化。")
    d = Deduper(
        ttl_seconds=settings.DEDUP_TTL_SECONDS,
        max_size=settings.DEDUP_MAX_SIZE,
        persistent=bool(getattr(settings, "DEDUP_PERSISTENT", False)),
    )
    log_ok(biz, "✅ 去重组件已就绪。")
    try:
        app.state.deduper = d
    except (ValueError, TypeError, AttributeError) as e:
        _warn_bootstrap(
            f"⚠️ 去重组件状态绑定失败：已忽略 app.state 绑定失败，返回的 deduper 实例仍可使用。建议：检查 app.state 是否可写。原因={type(e).__name__}",
            key="bootstrap:deduper_state_bind_failed",
            site="bootstrap.init_deduper.bind_state",
            reason="deduper_state_bind_failed",
            exc=e,
        )
        pass
    return d


def build_on_sent(
    *,
    app: Any,
    recent_store: RecentEntriesStore,
    history: Optional[deque],
    push_notify: callable,
) -> callable:
    async def _on_sent(content: NotificationContent) -> None:
        try:
            if history is not None:
                history.append(content)
        except Exception as e:
            _warn_bootstrap(
                "⚠️ 发送后历史记录追加失败：已忽略 notification history 写入失败，通知发送结果不受影响。建议：检查 debug history 容器状态。",
                key="bootstrap:on_sent_history_append_failed",
                site="bootstrap.build_on_sent.append_history",
                reason="on_sent_history_append_failed",
                exc=e,
            )

        # Mark a successful send for health counters
        try:
            push_notify()
        except Exception as e:
            _warn_bootstrap(
                "⚠️ 发送后通知计数更新失败：已忽略健康计数更新失败，通知发送结果不受影响。建议：检查 runtime health counter 绑定。",
                key="bootstrap:on_sent_push_notify_failed",
                site="bootstrap.build_on_sent.push_notify",
                reason="on_sent_push_notify_failed",
                exc=e,
            )

        try:
            mt = str(getattr(content, "media_type", "") or "").lower().strip()
            ev = "unknown"
            try:
                ev = normalize_event(getattr(content, "event", "") or "") or "unknown"
                from core.metrics import metrics

                metrics.inc("notify_sent_total", labels={"event": ev, "media_type": (mt or "unknown")})
            except (ValueError, TypeError, AttributeError, ImportError) as e:
                _warn_bootstrap(
                    "⚠️ 发送后指标记录失败：已忽略 metrics 写入失败，最近入库判断将继续。"
                    f"建议：检查 core.metrics 初始化。event={ev}，media_type={mt}，原因={type(e).__name__}",
                    key="bootstrap:on_sent_metrics_record_failed",
                    site="bootstrap.build_on_sent.record_metrics",
                    reason="on_sent_metrics_record_failed",
                    exc=e,
                )
                ev = ev or "unknown"

            # "最近入库" should ONLY contain real library media.
            has_library_sig = bool(
                (getattr(content, "item_id", None) or "") or (getattr(content, "series_id", None) or "") or (getattr(content, "item_path", None) or "")
            )

            # If provenance exists, keep recent_entries limited to Emby ingest only.
            try:
                se = getattr(content, "source_event", None)
                src = (getattr(se, "source", "") or "").strip().lower() if se is not None else ""
                if src and src != "emby":
                    logger.detail("_on_sent：跳过最近入库更新（来源=%s）", src)
                    return
            except Exception as e:
                _warn_bootstrap(
                    "⚠️ 发送后来源检查失败：已忽略 provenance 检查失败，最近入库逻辑将继续使用保守判断。建议：检查通知内容 source_event 字段。",
                    key="bootstrap:on_sent_provenance_check_failed",
                    site="bootstrap.build_on_sent.check_provenance",
                    reason="on_sent_provenance_check_failed",
                    exc=e,
                )

            if str(ev).startswith("mediahelp_"):
                logger.detail("_on_sent：跳过最近入库更新（系统事件） ev=%s", ev)
                return

            if has_library_sig and mt in {"movie", "episode", "series", "season"}:
                await recent_store.push(content)
            else:
                logger.detail("_on_sent：跳过最近入库更新（非媒体条目） mt=%s", mt)

        except Exception as e:
            _warn_bootstrap(
                "⚠️ 发送后最近入库更新失败：已忽略 recent entries 更新失败，通知发送结果不受影响。建议：检查 recent store 写入链路。",
                key="bootstrap:on_sent_recent_entries_update_failed",
                site="bootstrap.build_on_sent.update_recent_entries",
                reason="on_sent_recent_entries_update_failed",
                exc=e,
            )

    return _on_sent


def build_notifier_chain(*, app: Any, settings: Any, task_registry: TaskRegistry, on_sent: callable) -> Notifier:
    log_run(biz, "▶️ 通知器：构建通知链路与渠道。")
    # Wire notifier dependencies (ports -> integrations) once, then build channels.
    reg = NotifierRegistry()

    # Notifier channels can be registered via core.plugin_loader (preferred).
    try:
        plugin_reg = getattr(getattr(app, "state", None), "plugin_registry", None)
        m = getattr(plugin_reg, "data", {}).get("notifiers") if plugin_reg is not None else None
        if isinstance(m, dict):
            for name, cls in m.items():
                try:
                    if name and cls is not None:
                        reg.register(str(name))(cls)
                except Exception as e:
                    _warn_bootstrap(
                        "⚠️ 插件通知器注册失败：已忽略单个 notifier 注册失败，其余通知器将继续加载。建议：检查插件通知器类定义。",
                        key="bootstrap:notifier_plugin_register_failed",
                        site="bootstrap.build_notifier_chain.register_plugin_notifier",
                        reason="notifier_plugin_register_failed",
                        exc=e,
                        plugin_name=name,
                    )
    except Exception as e:
        _warn_bootstrap(
            "⚠️ 读取插件通知器注册表失败：已忽略 plugin registry 读取失败，将继续加载内置通知器。建议：检查 app.state.plugin_registry。",
            key="bootstrap:notifier_plugin_registry_read_failed",
            site="bootstrap.build_notifier_chain.read_plugin_registry",
            reason="notifier_plugin_registry_read_failed",
            exc=e,
        )

    # Backward compatible fallback: built-in channels via import side-effects.
    register_builtins(reg)

    try:
        from integrations.telegram_client import TelegramBotCaller

        tok = str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip()
        if tok:
            caller = TelegramBotCaller(token=tok, timeout=20.0)
            # Provide multiple keys for compatibility with different notifiers.
            reg.set_deps(tg=caller, telegram=caller, telegram_caller=caller, tg_caller=caller)
    except Exception as e:
        _warn_bootstrap(
            "⚠️ Telegram 适配器初始化失败：已忽略 Telegram caller 依赖注入失败，Telegram 通知功能可能不可用。建议：检查 TG_BOT_TOKEN 与 telegram client 依赖。",
            key="bootstrap:telegram_adapter_init_failed",
            site="bootstrap.build_notifier_chain.init_telegram_adapter",
            reason="telegram_adapter_init_failed",
            exc=e,
        )

    base_notifier = build_base_notifier(settings, registry=reg)
    hooked_base: Notifier = HookedNotifier(base_notifier, on_sent)
    notifier: Notifier = build_notifier(settings, downstream=hooked_base, task_registry=task_registry, registry=reg)
    try:
        app.state.notifier = notifier
    except (ValueError, TypeError, AttributeError) as e:
        _warn_bootstrap(
            f"⚠️ 通知器状态绑定失败：已忽略 app.state 绑定失败，返回的 notifier 实例仍可使用。建议：检查 app.state 是否可写。原因={type(e).__name__}",
            key="bootstrap:notifier_state_bind_failed",
            site="bootstrap.build_notifier_chain.bind_state",
            reason="notifier_state_bind_failed",
            exc=e,
        )
        pass
    log_ok(biz, "✅ 通知器已就绪。")
    return notifier


def build_handler(*, app: Any, push_attempt: callable) -> callable:
    # P2: registry dispatch (source -> parser -> pipeline -> channels)
    from notifier.service.dispatch import process_inbound, register_plugin_parsers_and_handlers

    try:
        register_plugin_parsers_and_handlers(app)
    except Exception as e:
        _warn_bootstrap(
            "⚠️ 分发器插件注册失败：已忽略 parser/handler 插件注册失败，内置分发链路继续可用。建议：检查插件注册表与入口模块。",
            key="bootstrap:handler_plugin_registry_failed",
            site="bootstrap.build_handler.register_plugin_parsers_and_handlers",
            reason="handler_plugin_registry_failed",
            exc=e,
        )

    async def handler(payload: Any) -> None:
        with biz.entry(domain="回调", action="处理", group_title="处理并推送通知"):
            try:
                if isinstance(payload, NotificationContent):
                    biz.info(
                        "ℹ️ 收到通知内容：将直接发送到下游通知渠道（跳过解析与管道处理）。",
                        阶段="回调处理",
                        原因="direct_content",
                        reason="direct_notification_content",
                    )
                    biz.step("发送通知", i=1, total=1)
                    push_attempt()
                    await getattr(app.state, "notifier", DummyNotifier()).send(payload)
                    biz.ok(
                        "✅ 通知发送完成：下游通知渠道已处理本条通知。无需操作。",
                        阶段="回调处理",
                    )
                    return

                if not isinstance(payload, dict):
                    biz.warn(
                        "⚠️ 收到未知 payload 类型：已跳过处理。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                        "建议检查上游调用是否传入了正确的 Webhook JSON。",
                        阶段="回调处理",
                        payload_type=type(payload).__name__,
                        原因="payload 类型不支持",
                        reason="unsupported_payload_type",
                    )
                    return

                biz.info(
                    "ℹ️ 收到 Webhook payload：将开始解析并生成通知内容。若后续未生成内容，请检查 payload 是否包含 Item/路径等字段。",
                    阶段="回调处理",
                )

                biz.step("生成通知内容（解析→丰富→渲染→选图→构建）", i=1, total=2)
                content = await process_inbound(payload)
                if not content:
                    biz.warn(
                        "⚠️ 未生成通知内容：处理 payload 后输出为空，将跳过发送。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                        "建议检查上游事件类型、过滤规则或模板渲染是否返回空文本。",
                        阶段="回调处理",
                        原因="无通知内容",
                        reason="no_notification_content",
                    )
                    return
                biz.ok(
                    "✅ 通知内容已生成：将开始发送到下游通知渠道。无需操作。",
                    阶段="回调处理",
                )

                biz.step("发送通知", i=2, total=2)
                push_attempt()
                await getattr(app.state, "notifier", DummyNotifier()).send(content)
                biz.ok(
                    "✅ 通知发送完成：下游通知渠道已处理本条通知。无需操作。",
                    阶段="回调处理",
                )
            except Exception as e:
                biz.fail(
                    "❌ 处理并推送通知失败：发生未预期异常。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                    "建议查看异常栈定位问题，并确认上游 payload 与配置是否正确。",
                    阶段="回调处理",
                    原因="未预期异常",
                    reason="webhook_handler_exception",
                    exc=e,
                )
                raise

    return handler


async def start_worker(*, app: Any, handler: callable) -> NotificationWorker:
    worker = NotificationWorker(handler)
    log_run(biz, "▶️ 后台工作线程：启动通知队列处理。")
    await worker.start()
    log_ok(biz, "✅ 后台工作线程已运行。")
    try:
        app.state.notifier_worker = worker
        app.state.notifier_handler = handler
    except (ValueError, TypeError, AttributeError) as e:
        _warn_bootstrap(
            f"⚠️ 后台工作线程状态绑定失败：已忽略 app.state 绑定失败，worker 已启动并返回。建议：检查 app.state 是否可写。原因={type(e).__name__}",
            key="bootstrap:worker_state_bind_failed",
            site="bootstrap.start_worker.bind_state",
            reason="worker_state_bind_failed",
            exc=e,
        )
        pass
    return worker


def _init_storage_adapters() -> Tuple[Any, Any]:
    """Storage adapters: attach to ctx to avoid module-level singletons."""
    try:
        from core.storage import get_blob_store, get_kv_store

        return get_kv_store(), get_blob_store()
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        _warn_bootstrap(
            f"⚠️ 存储适配器初始化失败：已降级为空存储适配器，依赖存储的能力可能不可用。建议：检查 core.storage 配置。原因={type(e).__name__}",
            key="bootstrap:storage_adapter_init_failed",
            site="bootstrap.build_context_and_expose.init_storage_adapters",
            reason="storage_adapter_init_failed",
            exc=e,
        )
        return None, None


def _init_http_client() -> Any:
    """HTTP client + Telegram runtime (ports -> integrations)."""
    try:
        from integrations.httpx_adapter import HttpxAsyncClientAdapter
        from integrations.telegram_runtime import configure_telegram_runtime
        from settings.urls import get_telegram_api_url

        http_client = HttpxAsyncClientAdapter()
        configure_telegram_runtime(build_api_url=get_telegram_api_url)
        return http_client
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        _warn_bootstrap(
            "⚠️ HTTP 客户端初始化失败：已降级为空 HTTP client，依赖外部请求的能力可能不可用。"
            f"建议：检查 httpx adapter 与 Telegram runtime 配置。原因={type(e).__name__}",
            key="bootstrap:http_client_init_failed",
            site="bootstrap.build_context_and_expose.init_http_client",
            reason="http_client_init_failed",
            exc=e,
        )
        return None


def _init_tmdb_gateway(*, http_client: Any) -> Any:
    try:
        from integrations.tmdb_gateway import DefaultTmdbGateway
        from integrations.tmdb_match.runtime_config import configure_tmdb_match_runtime
        from settings.retries import RetryCategory, get_retry_config
        from settings.runtime import get_settings as _get_settings
        from settings.timeouts import TimeoutCategory, get_timeout
        from settings.urls import get_tmdb_api_url

        retry_cfg = get_retry_config(RetryCategory.EXTERNAL_SERVICE)
        configure_tmdb_match_runtime(
            build_api_url=get_tmdb_api_url,
            timeout_s=get_timeout(TimeoutCategory.TMDB_API),
            retry_max_attempts=retry_cfg.max_retries,
            retry_backoff=retry_cfg.backoff,
        )
        if http_client is not None:
            return DefaultTmdbGateway(
                http=http_client,
                settings=_get_settings(),
                build_api_url=get_tmdb_api_url,
                timeout_s=get_timeout(TimeoutCategory.TMDB_API),
            )
        return None
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        _warn_bootstrap(
            f"⚠️ TMDB 网关初始化失败：已降级为空 TMDB gateway，TMDB 查询能力可能不可用。建议：检查 TMDB 配置与超时重试设置。原因={type(e).__name__}",
            key="bootstrap:tmdb_gateway_init_failed",
            site="bootstrap.build_context_and_expose.init_tmdb_gateway",
            reason="tmdb_gateway_init_failed",
            exc=e,
        )
        return None


def _init_tmdb_matcher() -> Any:
    """TMDB matcher port (used by application share_resolver)."""
    try:
        from application.usecases.share_resolver.port_registry import set_tmdb_matcher
        from integrations.tmdb_matcher_adapter import DefaultTmdbMatcher

        tmdb_matcher = DefaultTmdbMatcher()
        set_tmdb_matcher(tmdb_matcher)
        return tmdb_matcher
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        _warn_bootstrap(
            f"⚠️ TMDB 匹配器初始化失败：已降级为空 TMDB matcher，分享解析匹配能力可能受限。建议：检查 tmdb matcher adapter。原因={type(e).__name__}",
            key="bootstrap:tmdb_matcher_init_failed",
            site="bootstrap.build_context_and_expose.init_tmdb_matcher",
            reason="tmdb_matcher_init_failed",
            exc=e,
        )
        try:
            from application.usecases.share_resolver.port_registry import set_tmdb_matcher

            set_tmdb_matcher(None)
        except (ValueError, TypeError, AttributeError, ImportError):
            pass
        return None


def _init_share115_gateway() -> Any:
    """115 gateway port (used by application share_resolver)."""
    try:
        from application.usecases.share_resolver.port_registry import set_share115_gateway
        from integrations.share115_gateway import DefaultShare115Gateway
        from settings.runtime import get_settings as _get_settings

        share115_gateway = DefaultShare115Gateway(settings=_get_settings())
        set_share115_gateway(share115_gateway)
        return share115_gateway
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        _warn_bootstrap(
            f"⚠️ 115 网关初始化失败：已降级为空 115 gateway，115 离线能力可能不可用。建议：检查 115 配置与网关依赖。原因={type(e).__name__}",
            key="bootstrap:share115_gateway_init_failed",
            site="bootstrap.build_context_and_expose.init_share115_gateway",
            reason="share115_gateway_init_failed",
            exc=e,
        )
        try:
            from application.usecases.share_resolver.port_registry import set_share115_gateway

            set_share115_gateway(None)
        except (ValueError, TypeError, AttributeError, ImportError):
            pass
        return None


def _init_webhook_outbox_shadow(*, settings: Any) -> Any:
    try:
        from integrations.webhook_outbox_shadow import SQLiteWebhookOutboxShadow
        from settings.timeouts import TimeoutCategory, get_timeout

        return SQLiteWebhookOutboxShadow(
            settings=settings,
            db_connect_timeout=get_timeout(TimeoutCategory.DB_CONNECT),
        )
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        _warn_bootstrap(
            f"⚠️ Webhook outbox shadow 初始化失败：已降级为空 outbox shadow，影子队列能力可能不可用。建议：检查 SQLite outbox 配置。原因={type(e).__name__}",
            key="bootstrap:webhook_outbox_shadow_init_failed",
            site="bootstrap.build_context_and_expose.init_webhook_outbox_shadow",
            reason="webhook_outbox_shadow_init_failed",
            exc=e,
        )
        return None


def _bind_mediahelp_auth_state(*, ctx: AppContext) -> None:
    """Forward bridge auth state (bind into ctx to avoid module-level split-brain)."""
    try:
        from forward_bridge.auth_state import bind_mediahelp_state, get_mediahelp_state

        st = get_mediahelp_state()
        ctx.mediahelp_auth = st
        bind_mediahelp_state(st)
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        _warn_bootstrap(
            "⚠️ mediahelp 认证状态绑定失败：已忽略 auth state 绑定失败，forward bridge 主流程继续。"
            f"建议：检查 forward_bridge auth_state 初始化。原因={type(e).__name__}",
            key="bootstrap:mediahelp_auth_state_bind_failed",
            site="bootstrap.build_context_and_expose.bind_mediahelp_auth_state",
            reason="mediahelp_auth_state_bind_failed",
            exc=e,
        )


def _register_legacy_subscription_backend() -> None:
    """Entry points reach MediaHelp subscriptions through the registered compatibility backend."""
    from forward_bridge.legacy_subscription_backend import LegacySubscriptionBackend

    set_legacy_subscription_backend(LegacySubscriptionBackend())


def build_context_and_expose(
    *,
    app: Any,
    settings: Any,
    poster_cache: PosterCache,
    recent_store: RecentEntriesStore,
    deduper: Deduper,
    notifier: Notifier,
    worker: NotificationWorker,
    handler: callable,
    on_sent: callable,
    display_max: int,
    history: Optional[deque],
) -> AppContext:
    share_repo = _register_share_resolver_repo_best_effort()
    # Create runtime deques inside ctx (single source of truth).
    recent_notify_times = deque(maxlen=2000)
    recent_notify_attempt_times = deque(maxlen=2000)
    recent_webhook_times = deque(maxlen=2000)

    kv_store, blob_store = _init_storage_adapters()
    http_client = _init_http_client()
    tmdb_gateway = _init_tmdb_gateway(http_client=http_client)
    tmdb_matcher = _init_tmdb_matcher()
    share115_gateway = _init_share115_gateway()
    webhook_outbox_shadow = _init_webhook_outbox_shadow(settings=settings)

    ctx = AppContext(
        poster_cache=poster_cache,
        recent_store=recent_store,
        http_client=http_client,
        tmdb_gateway=tmdb_gateway,
        tmdb_matcher=tmdb_matcher,
        share115_gateway=share115_gateway,
        kv_store=kv_store,
        blob_store=blob_store,
        deduper=deduper,
        notifier=notifier,
        notifier_worker=worker,
        notifier_handler=handler,
        on_sent=on_sent,
        recent_display_max=display_max,
        recent_notify_times=recent_notify_times,
        recent_notify_attempt_times=recent_notify_attempt_times,
        recent_webhook_times=recent_webhook_times,
        notification_history=history,
        share_resolver_repo=share_repo,
        webhook_outbox_shadow=webhook_outbox_shadow,
    )

    if not native_selected(settings):
        _bind_mediahelp_auth_state(ctx=ctx)
    _register_legacy_subscription_backend()

    expose_ctx(app, ctx)
    return ctx

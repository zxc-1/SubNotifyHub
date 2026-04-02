from __future__ import annotations

import asyncio
import os
from collections import deque
from pathlib import Path
from typing import Any, Optional, Tuple

from application.recent_entries import RecentEntriesConfig, RecentEntriesStore
from core.admin_auth import (
    hash_password,
    load_admin_credentials,
    save_admin_credentials,
)
from core.cache import PosterCache
from core.context import AppContext
from core.env_utils import env_str
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger, get_biz_logger_adapter, log_ok, log_run
from core.media_identity import normalize_event
from core.runtime_env import get_data_fallback_root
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


def _ignored_warning(detail: str) -> str:
    return f"⚠️ 非关键异常已忽略：{detail}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"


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
        logger.warn_once(_ignored_warning(f"调试历史初始化失败（已忽略） - 原因={type(e).__name__}"))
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
        logger.warn_once("分享解析：注册仓库失败（已忽略）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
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
            pw = env_str("ADMIN_INITIAL_PASSWORD", "admin").strip() or "admin"
            try:
                save_admin_credentials(
                    settings.ADMIN_USERNAME,
                    hash_password(pw),
                    settings=settings,
                    must_change_password=True,
                )
            except Exception:
                fallback_admin_file = get_data_fallback_root() / "emby_notifier_admin.json"
                fallback_admin_file.parent.mkdir(parents=True, exist_ok=True)

                class _FallbackAdminSettings:
                    ADMIN_PASSWORD_FILE = str(fallback_admin_file)

                save_admin_credentials(
                    settings.ADMIN_USERNAME,
                    hash_password(pw),
                    settings=_FallbackAdminSettings(),
                    must_change_password=True,
                )
                try:
                    settings.ADMIN_PASSWORD_FILE = str(fallback_admin_file)
                except Exception:
                    biz.warn_once(
                        _ignored_warning("管理员凭据路径回退：更新 settings 失败（已忽略）"),
                        exc_info=True,
                    )
                biz.warn(
                    ("⚠️ 管理员凭据已写入备用路径：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"),
                    路径=str(fallback_admin_file),
                )
            biz.ok("✅ 管理员账号初始化完成", 用户名=settings.ADMIN_USERNAME)
            # Write initial password to a local file (avoid logs)
            try:
                p = Path(env_str("ADMIN_INIT_PASSWORD_PATH", "/data/.admin_init_password"))
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(pw + "\n", encoding="utf-8")
                try:
                    os.chmod(str(p), 0o600)
                except (OSError, ValueError) as e:
                    logger.warn_once(_ignored_warning(f"文件权限设置失败（已忽略） - 路径={p}, 原因={type(e).__name__}"))
                    pass
                biz.ok("✅ 初始密码已写入本地文件（请尽快登录并修改密码）", 文件路径=str(p))
            except (OSError, ValueError, UnicodeEncodeError) as e:
                logger.detail(f"初始密码文件写入失败 - 路径={p}, 原因={type(e).__name__}")
                biz.warn(
                    "⚠️ 初始密码生成成功，但写入本地文件失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    stage="bootstrap",
                    module="admin_auth",
                    path="/data",
                    reason="write_failed",
                )
            log_ok(biz, "✅ 管理员账号已初始化完成。")
        app.state.admin_credentials_ready = True
    except Exception as exc:
        app.state.admin_credentials_ready = False
        biz.fail(
            "❌ 管理员账号初始化失败：服务启动已中止。建议：请检查 ADMIN_USERNAME/ADMIN_PASSWORD 配置或凭据文件权限，并查看 traceback 定位原因。",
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
        logger.warn_once(_ignored_warning(f"deduper 状态设置失败（已忽略） - 原因={type(e).__name__}"))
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
            logger.warn_once("_on_sent：append history 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

        # Mark a successful send for health counters
        try:
            push_notify()
        except Exception as e:
            logger.warn_once("_on_sent：push notify counter 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

        try:
            mt = str(getattr(content, "media_type", "") or "").lower().strip()
            ev = "unknown"
            try:
                ev = normalize_event(getattr(content, "event", "") or "") or "unknown"
                from core.metrics import metrics

                metrics.inc("notify_sent_total", labels={"event": ev, "media_type": (mt or "unknown")})
            except (ValueError, TypeError, AttributeError, ImportError) as e:
                logger.warn_once(_ignored_warning(f"指标记录失败（已忽略） - event={ev}, media_type={mt}, 原因={type(e).__name__}"))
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
                logger.warn_once("_on_sent：provenance 检查 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

            if str(ev).startswith("mediahelp_"):
                logger.detail("_on_sent：跳过最近入库更新（系统事件） ev=%s", ev)
                return

            if has_library_sig and mt in {"movie", "episode", "series", "season"}:
                await recent_store.push(content)
            else:
                logger.detail("_on_sent：跳过最近入库更新（非媒体条目） mt=%s", mt)

        except Exception as e:
            logger.warn_once("_on_sent：recent_entries update 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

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
                    logger.warn_once(
                        "插件通知器注册失败：已忽略 - 名称=%s。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", name, exc=e
                    )
    except Exception as e:
        logger.warn_once("读取插件通知器注册表失败（已忽略）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    # Backward compatible fallback: built-in channels via import side-effects.
    register_builtins(reg)

    try:
        from integrations.telegram_client import TelegramBotCaller

        tok = str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip()
        if tok:
            caller = TelegramBotCaller(token=tok, timeout=20.0)
            # Provide multiple keys for compatibility with different notifiers.
            reg.set_deps(tg=caller, telegram=caller, telegram_caller=caller, tg_caller=caller)
    except Exception:
        biz.warn("⚠️ Telegram 适配器初始化失败：Telegram 通知功能可能不可用。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)

    base_notifier = build_base_notifier(settings, registry=reg)
    hooked_base: Notifier = HookedNotifier(base_notifier, on_sent)
    notifier: Notifier = build_notifier(settings, downstream=hooked_base, task_registry=task_registry, registry=reg)
    try:
        app.state.notifier = notifier
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：notifier 状态设置失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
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
        logger.warn_once("分发器：plugin 注册表 加载 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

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
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：worker 状态设置失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        pass
    return worker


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

    # Storage adapters: attach to ctx to avoid module-level singletons.
    try:
        from core.storage import get_blob_store, get_kv_store

        kv_store = get_kv_store()
        blob_store = get_blob_store()
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：存储适配器初始化失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        kv_store = None
        blob_store = None

    # Infra adapters (ports -> integrations)
    http_client = None
    tmdb_gateway = None
    tmdb_matcher = None
    share115_gateway = None
    webhook_outbox_shadow = None
    try:
        from integrations.httpx_adapter import HttpxAsyncClientAdapter
        from integrations.telegram_runtime import configure_telegram_runtime
        from settings.urls import get_telegram_api_url

        http_client = HttpxAsyncClientAdapter()
        configure_telegram_runtime(build_api_url=get_telegram_api_url)
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：HTTP 客户端初始化失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        http_client = None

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
            tmdb_gateway = DefaultTmdbGateway(
                http=http_client,
                settings=_get_settings(),
                build_api_url=get_tmdb_api_url,
                timeout_s=get_timeout(TimeoutCategory.TMDB_API),
            )
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：TMDB 网关初始化失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        tmdb_gateway = None

    # TMDB matcher + 115 gateway ports (used by application share_resolver)
    try:
        from application.usecases.share_resolver.port_registry import set_tmdb_matcher
        from integrations.tmdb_matcher_adapter import DefaultTmdbMatcher

        tmdb_matcher = DefaultTmdbMatcher()
        set_tmdb_matcher(tmdb_matcher)
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：TMDB 匹配器初始化失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        tmdb_matcher = None
        try:
            from application.usecases.share_resolver.port_registry import set_tmdb_matcher

            set_tmdb_matcher(None)
        except (ValueError, TypeError, AttributeError, ImportError):
            pass

    try:
        from application.usecases.share_resolver.port_registry import set_share115_gateway
        from integrations.share115_gateway import DefaultShare115Gateway
        from settings.runtime import get_settings as _get_settings

        share115_gateway = DefaultShare115Gateway(settings=_get_settings())
        set_share115_gateway(share115_gateway)
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：115 网关初始化失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        share115_gateway = None
        try:
            from application.usecases.share_resolver.port_registry import set_share115_gateway

            set_share115_gateway(None)
        except (ValueError, TypeError, AttributeError, ImportError):
            pass

    try:
        from integrations.webhook_outbox_shadow import SQLiteWebhookOutboxShadow
        from settings.timeouts import TimeoutCategory, get_timeout

        webhook_outbox_shadow = SQLiteWebhookOutboxShadow(
            settings=settings,
            db_connect_timeout=get_timeout(TimeoutCategory.DB_CONNECT),
        )
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        logger.warn_once(_ignored_warning(f"Webhook outbox shadow 初始化失败（已忽略） - 原因={type(e).__name__}"))
        webhook_outbox_shadow = None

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

    # Forward bridge auth state (bind into ctx to avoid module-level split-brain).
    try:
        from forward_bridge.auth_state import bind_mediahelp_state, get_mediahelp_state

        st = get_mediahelp_state()
        ctx.mediahelp_auth = st
        bind_mediahelp_state(st)
    except (ValueError, TypeError, AttributeError, ImportError) as e:
        logger.warn_once(_ignored_warning(f"mediahelp 认证状态绑定失败（已忽略） - 原因={type(e).__name__}"))
        pass

    expose_ctx(app, ctx)
    return ctx

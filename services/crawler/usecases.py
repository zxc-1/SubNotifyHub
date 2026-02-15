from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

from core.env_utils import env_bool, env_int, env_str
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


def _resp_ok(data: Any = None, *, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"ok": True, "data": data, "meta": meta or {}, "error": None}


def _resp_err(code: str, message: str = "", *, meta: dict[str, Any] | None = None, details: Any = None) -> dict[str, Any]:
    return {
        "ok": False,
        "data": None,
        "meta": meta or {},
        "error": {"code": code, "message": message or code, "details": details},
    }


_HOME_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_HOME_CACHE_TTL_S = 60


def _now_ts() -> float:
    return datetime.utcnow().timestamp()


def _jsonable_cursor(v: Any) -> Any:
    """PgPool may return jsonb as dict or str depending on driver."""
    if v is None:
        return {}
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            return json.loads(v) or {}
        except (json.JSONDecodeError, TypeError, ValueError) as e:
            biz.warning(
                "⚠️ crawler 游标字段解析失败：无法将字符串解析为 JSON（已返回空对象）。",
                原始值=str(v)[:200],
                建议="检查数据库 jsonb 字段是否被写入了非 JSON 内容。",
                exc=e,
            )
            return {}
    return {}


def _overrides_path() -> Path:
    # Allow override via env; default to /app/data (docker volume friendly)
    p = env_str("CRAWLER_OVERRIDES_FILE", "/data/crawler_overrides.json")
    return Path(p)


def _read_overrides() -> dict[str, Any]:
    path = _overrides_path()
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8") or "{}") or {}
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, TypeError, ValueError) as e:
        biz.warning(
            "⚠️ crawler 覆盖配置读取失败：已回退为空配置。",
            文件=str(path),
            建议="检查 JSON 格式是否正确、文件权限是否可读。",
            exc=e,
        )
        return {}
    return {}


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base or {})
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _default_config_from_env() -> dict[str, Any]:
    """Default UI config.

    IMPORTANT: do NOT read env vars directly here.
    Use crawler.config as the source of truth to avoid UI/runtime drift.
    """
    try:
        from crawler.config import load_crawler_config

        c = load_crawler_config()
        crawler_enabled = bool(getattr(c, "enabled", False))
        http_conc = int(getattr(c, "http_concurrency", 10) or 10)
        poll_ms = int(getattr(c, "poll_interval_ms", 30000) or 30000)
        planner_enabled = bool(getattr(c, "planner_enabled", True))
        planner_cron = str(getattr(c, "planner_cron", "0 3 * * *") or "0 3 * * *")
        planner_run_on_start = bool(getattr(c, "planner_run_on_start", False))
        ua = str(getattr(c, "network_user_agent", "") or "")
        proxy_url = str(getattr(c, "network_proxy_url", "") or "")
        timeout_s = int(getattr(c, "network_timeout_s", 15) or 15)

        flaresolverr_url = str(getattr(c, "flaresolverr_url", "") or "")

        d115_enabled = bool(getattr(c, "deliver_115_enabled", True))
        d115_retry = int(getattr(c, "deliver_115_retry", 3) or 3)
        d115_timeout = int(getattr(c, "deliver_115_timeout_s", 30) or 30)
        d115_path = str(getattr(c, "deliver_115_save_path", "") or "")

        cd2_enabled = bool(getattr(c, "deliver_cd2_enabled", False))
        cd2_url = str(getattr(c, "deliver_cd2_url", "") or "")
        cd2_api_key = str(getattr(c, "deliver_cd2_api_key", "") or "")
        cd2_path = str(getattr(c, "deliver_cd2_save_path", "") or "")
        deliver_notify_enabled = bool(getattr(c, "deliver_notify_enabled", getattr(c, "deliver_cd2_notify_enabled", True)))
    except Exception as e:
        biz.warning(
            "⚠️ 读取 crawler 配置失败：已回退到环境变量（通过 env_utils 解析）。",
            建议="若 UI 显示状态异常，请检查 crawler/config.py 是否可导入，以及 overrides JSON 是否可读。",
            exc=e,
        )
        crawler_enabled = env_bool("CRAWLER_ENABLED", True)
        http_conc = env_int("CRAWLER_HTTP_CONCURRENCY", 10, min_value=1)
        poll_ms = env_int("CRAWLER_POLL_INTERVAL_MS", 30000, min_value=100)
        planner_enabled = env_bool("CRAWLER_PLANNER_ENABLED", True)
        planner_cron = env_str("CRAWLER_PLANNER_CRON", "0 3 * * *") or "0 3 * * *"
        planner_run_on_start = env_bool("CRAWLER_PLANNER_RUN_ON_START", False)
        ua = env_str(
            "CRAWLER_USER_AGENT",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
        )
        proxy_url = env_str("CRAWLER_PROXY_URL", "")
        timeout_s = env_int("CRAWLER_HTTP_TIMEOUT_S", 15, min_value=3)

        flaresolverr_url = env_str("FLARE_SOLVERR_URL", "") or ""
        d115_enabled = env_bool("CRAWLER_DELIVER_115_ENABLED", True)
        d115_retry = env_int("CRAWLER_DELIVER_115_RETRY", 3, min_value=0)
        d115_timeout = env_int("CRAWLER_DELIVER_115_TIMEOUT_S", 30, min_value=5)
        d115_path = env_str("CRAWLER_SAVE_PATH_115", "") or ""
        cd2_enabled = env_bool("CRAWLER_DELIVER_CD2_ENABLED", False)
        cd2_url = env_str("CD2_URL", "")
        cd2_api_key = env_str("CD2_API_KEY", "")
        cd2_path = env_str("CRAWLER_SAVE_PATH_CD2", "") or ""

    return {
        "crawler": {
            "enabled": crawler_enabled,
            "http_concurrency": max(1, int(http_conc or 10)),
            "poll_interval_ms": max(100, int(poll_ms or 30000)),
            # FlareSolverr 可选：留空则跳过不用
            "flaresolverr_url": str(flaresolverr_url or "").strip(),
        },
        "planner": {
            "enabled": bool(planner_enabled),
            "cron": planner_cron or "0 3 * * *",
            "run_on_start": bool(planner_run_on_start),
        },
        "network": {
            "user_agent": ua,
            "proxy_url": proxy_url,
            "timeout_s": max(3, int(timeout_s or 15)),
        },
        "deliver_115": {
            "enabled": bool(d115_enabled),
            "retry": max(0, int(d115_retry or 3)),
            "timeout_s": max(5, int(d115_timeout or 30)),
            "save_path": d115_path,
        },
        "deliver": {
            # Global delivery result notification switch (115 + CD2)
            "notify_enabled": bool(deliver_notify_enabled),
        },
        "deliver_cd2": {
            "enabled": bool(cd2_enabled),
            "url": cd2_url,
            "api_key": cd2_api_key,
            "save_path": cd2_path,
            # Backward-compat: keep this field for older UIs; new UI reads deliver.notify_enabled
            "notify_enabled": bool(deliver_notify_enabled),
        },
        "deliver_defaults": {
            # 供 UI 预填与快速投递使用
            "default_save_path": "",
            "save_path_115": d115_path,
            "save_path_cd2": cd2_path,
        },
        "storage": {
            "items_keep_days": env_int("CRAWLER_ITEMS_KEEP_DAYS", 30, min_value=0),
            "tasks_keep_days": env_int("CRAWLER_TASKS_KEEP_DAYS", 30, min_value=0),
        },
        "advanced": {
            "scan_concurrency": env_int("CRAWLER_SCAN_CONCURRENCY", 2, min_value=1),
            "delivery_concurrency": env_int("CRAWLER_DELIVERY_CONCURRENCY", 2, min_value=1),
            "failed_keep_days": env_int("CRAWLER_FAILED_KEEP_DAYS", 7, min_value=0),
            "success_keep_days": env_int("CRAWLER_SUCCESS_KEEP_DAYS", 3, min_value=0),
            "log_level": env_str("CRAWLER_LOG_LEVEL", "INFO") or "INFO",
        },
    }


def _load_ui_config() -> dict[str, Any]:
    base = _default_config_from_env()
    overrides = _read_overrides()
    return _deep_merge(base, overrides)


def _write_overrides(new_overrides: dict[str, Any]) -> None:
    path = _overrides_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(new_overrides, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


async def _get_pool(request: Request):
    pool = getattr(request.app.state, "crawler_pg_pool", None)
    if pool is None:
        # Lazy-init PG pool for admin API (so crawler can be 'disabled' by default).
        try:
            from crawler.config import load_crawler_config
            from crawler.db.pg import PgUnavailable, create_pg_pool, run_ddl

            cfg = load_crawler_config()
            dsn = str(getattr(cfg, "pg_dsn", "") or "").strip()
            if dsn:
                try:
                    pool = await create_pg_pool(dsn, min_size=1, max_size=4)
                    # 只做一次幂等的 schema 初始化：用于订阅/投递/任务等功能。
                    # 该初始化已加 advisory lock，并对 CREATE EXTENSION 的竞态/重复创建做了容错。
                    try:
                        from pathlib import Path

                        from crawler.db.pg import run_ddl

                        ddl_path = Path(__file__).resolve().parents[2] / "crawler" / "db" / "ddl.sql"
                        await run_ddl(pool, ddl_path)
                    except Exception as e:
                        # DDL 失败不应阻断读取 article（管理页）等只读功能；但会影响订阅/投递/任务。
                        biz.warning(
                            "⚠️ crawler DDL 初始化失败（已忽略，部分功能可能不可用）。",
                            建议="若需要订阅/投递/任务功能，请确保数据库允许 CREATE SCHEMA/TABLE/EXTENSION。",
                            exc=e,
                        )
                    request.app.state.crawler_pg_pool = pool
                except PgUnavailable:
                    pool = None
        except Exception:
            pool = None
        try:
            from crawler.config import load_crawler_config
            from settings.runtime import get_settings

            s = get_settings()
            cfg = load_crawler_config()
            hint = {
                "APP_ROLE": str(getattr(s, "APP_ROLE", "") or ""),
                "CRAWLER_ENABLED": bool(getattr(cfg, "enabled", False)),
                "CRAWLER_PG_DSN_set": bool(str(getattr(cfg, "pg_dsn", "") or "").strip()),
                "tip": "确保 APP_ROLE=all/worker 且 CRAWLER_PG_DSN 可连通 PostgreSQL；否则 crawler 无法创建连接池。",
            }
        except Exception as e:
            biz.warning(
                "⚠️ crawler PG pool 未就绪：无法读取详细自检信息。",
                建议="请检查是否启动了 worker 角色，以及 CRAWLER_PG_DSN / PostgreSQL 是否可用。",
                exc=e,
            )
            hint = {"tip": "crawler PG pool 未就绪：请检查是否启动了 worker 角色，以及 CRAWLER_PG_DSN / PostgreSQL 是否可用。"}
        raise HTTPException(status_code=503, detail={"error": "crawler PG pool not ready", "hint": hint})
    return pool


class CrawlerAdminUsecase:
    def __init__(self, request: Request):
        self.request = request

    @staticmethod
    def _parse_item_id(item_id: Any) -> int:
        """统一将 item_id 转为 int，避免 asyncpg 参数类型错误。"""
        try:
            return int(str(item_id).strip())
        except Exception as e:
            raise ValueError(f"invalid item_id: {item_id!r}") from e

    async def _delivery_tasks_table_exists(self, pool) -> bool:
        """Check whether crawler.crawler_delivery_tasks exists.

        We rely on this table for deliver queue + admin task list. When missing,
        deliver should fail fast with a clear message instead of "fake success".
        """
        try:
            row = await pool.fetchone_optional(
                """
                SELECT 1 AS ok
                FROM information_schema.tables
                WHERE table_schema='crawler' AND table_name='crawler_delivery_tasks'
                LIMIT 1
                """
            )
            return bool(row)
        except Exception as e:
            # If information_schema is unavailable for some reason, treat as not ready.
            biz.warning("crawler delivery tasks table check failed", exc=e)
            return False

    # -------- subscriptions --------
    async def subscribe(self, *, user: str, body: dict[str, Any]) -> dict[str, Any]:
        from crawler.subscriptions.store import create_subscription

        pool = await _get_pool(self.request)
        # New rule schema (multi source/section). Still accepts legacy single source/section.
        sources = body.get("sources") or ([] if not body.get("source") else [body.get("source")])
        sources = [str(s).strip() for s in (sources or []) if str(s).strip()]
        if not sources:
            sources = ["sehuatang"]

        sections_by_source = body.get("sections_by_source") or {}
        if not isinstance(sections_by_source, dict):
            sections_by_source = {}

        # legacy fallback
        if (not sections_by_source) and body.get("section"):
            sections_by_source = {(body.get("source") or sources[0] or "sehuatang"): [body.get("section")]}

        rule = {
            "sources": sources,
            "sections_by_source": sections_by_source,
            "mode": (body.get("mode") or "auto"),
            "keywords": body.get("keywords") or [],
        }

        # Multi-deliver: allow selecting both 115 and CD2.
        raw_targets = body.get("deliver_targets")
        targets = []
        if isinstance(raw_targets, list):
            targets = [str(x).strip() for x in raw_targets if str(x).strip()]
        if not targets:
            targets = [str(body.get("deliver_to") or "115").strip()]
        # normalize and keep stable order
        targets = [t for t in ["115", "cd2"] if t in set(targets)] or ["115"]

        raw_paths = body.get("save_paths")
        save_paths: dict[str, str] = {}
        if isinstance(raw_paths, dict):
            for k, v in raw_paths.items():
                kk = str(k).strip()
                vv = str(v or "").strip()
                if kk and vv:
                    save_paths[kk] = vv

        # backward-compat fields
        deliver_to = str(body.get("deliver_to") or targets[0] or "115").strip() or "115"
        save_path = str(body.get("save_path") or save_paths.get(deliver_to) or "").strip()
        if not save_path:
            return _resp_err(
                "MISSING_SAVE_PATH",
                "save_path_required",
                meta={"hint": "请填写保存路径：订阅里填 save_path / save_paths，或在页面配置里设置 115/CD2 默认路径。当前版本不再提供 /AV 默认值。"},
            )
        sub_id = await create_subscription(
            pool,
            user_key=body.get("user_key") or user,
            name=body.get("name") or "",
            sub_type="rule",
            deliver_to=deliver_to,
            save_path=save_path,
            deliver_targets=targets,
            save_paths=save_paths,
            notify_enabled=bool(body.get("notify_enabled", True)),
            rule=rule,
        )
        biz.ok("crawler subscribe created", sub_id=sub_id, deliver_to=body.get("deliver_to"), source=body.get("source"))
        return _resp_ok({"subscription_id": sub_id})

    async def deliver_item(self, *, item_id: int | str, body: dict[str, Any]) -> dict[str, Any]:
        """管理员手动投递（快速投递）。

        UI 侧只关心本接口是否“受理成功”（HTTP 2xx + ok=true）。
        具体执行过程由后台任务完成，详细步骤请查看业务日志（BizLogger）。
        """
        from crawler.config import load_crawler_config
        from crawler.subscriptions.store import enqueue_delivery_for_item

        pool = await _get_pool(self.request)

        deliver_to = str(body.get("deliver_to") or "115").strip().lower()
        save_path = str(body.get("save_path") or "").strip()
        cfg = load_crawler_config()

        # Server-side guardrail: browser may cache old JS and keep sending deliver_to=115
        # even after the user disabled 115. If only one target is enabled, auto-pick it.
        d115_enabled = bool(getattr(cfg, "deliver_115_enabled", False))
        cd2_enabled = bool(getattr(cfg, "deliver_cd2_enabled", False))
        if deliver_to == "115" and (not d115_enabled) and cd2_enabled:
            deliver_to = "cd2"
        elif deliver_to == "cd2" and (not cd2_enabled) and d115_enabled:
            deliver_to = "115"
        elif deliver_to in {"115", "cd2"}:
            # If requested target is disabled and no fallback exists, fail fast.
            if deliver_to == "115" and (not d115_enabled):
                return _resp_err("DELIVER_TARGET_DISABLED", "115_disabled")
            if deliver_to == "cd2" and (not cd2_enabled):
                return _resp_err("DELIVER_TARGET_DISABLED", "cd2_disabled")
        # Backward compatibility: old configs used deliver_cd2_notify_enabled.
        cfg_global_deliver_notify = bool(getattr(cfg, "deliver_notify_enabled", getattr(cfg, "deliver_cd2_notify_enabled", True)))
        notify_enabled = bool(body.get("notify_enabled")) if "notify_enabled" in body else None

        biz.step(
            "收到管理员投递请求：准备将条目加入投递队列",
            item_id=str(item_id),
            deliver_to=deliver_to,
            save_path=save_path or "(空)",
        )

        # Guardrail: older installs may still have `crawler_delivery_tasks.item_id` as UUID.
        # Admin quick-deliver uses legacy `public.article.tid` (bigint), which cannot be
        # inserted into a UUID column ("invalid UUID" / length must be 32..36).
        try:
            col = await pool.fetchone_optional(
                """
                SELECT data_type
                FROM information_schema.columns
                WHERE table_schema='crawler'
                  AND table_name='crawler_delivery_tasks'
                  AND column_name='item_id'
                """
            )
            dtype = str((col or {}).get("data_type") or "").lower()
            if dtype == "uuid":
                biz.fail(
                    "❌ 数据库未迁移：crawler.crawler_delivery_tasks.item_id 仍是 uuid，无法写入数字 tid。"
                    "可能原因：使用旧版数据库结构。"
                    "建议：按提示 SQL 将 item_id 迁移为 text，并创建必要索引后重试。",
                    item_id=str(item_id),
                    deliver_to=deliver_to,
                )
                return _resp_err(
                    "DB_NOT_MIGRATED",
                    "crawler_delivery_tasks_item_id_is_uuid",
                    meta={
                        "hint": (
                            "你的数据库 schema 仍是旧版：crawler.crawler_delivery_tasks.item_id=uuid。"
                            "当前版本投递使用 public.article.tid(数字)，必须迁移为 text。"
                        ),
                        "sql": [
                            "-- 1) 移除可能存在的 item_id 外键（如果有）",
                            """DO $$ DECLARE r record; BEGIN
      FOR r IN (
        SELECT conname
        FROM pg_constraint
        WHERE conrelid='crawler.crawler_delivery_tasks'::regclass
          AND contype='f'
          AND pg_get_constraintdef(oid) ILIKE '%(item_id)%'
      ) LOOP
        EXECUTE format('ALTER TABLE crawler.crawler_delivery_tasks DROP CONSTRAINT IF EXISTS %I', r.conname);
      END LOOP;
    END $$;""",
                            "-- 2) 将 item_id 改为 text（允许 uuid 或数字 tid）",
                            "ALTER TABLE crawler.crawler_delivery_tasks ALTER COLUMN item_id TYPE text USING item_id::text;",
                            "-- 3) 重新创建幂等索引（如果不存在）",
                            (
                                "CREATE UNIQUE INDEX IF NOT EXISTS uq_delivery_item_target_path "
                                "ON crawler.crawler_delivery_tasks (item_id, deliver_to, save_path);"
                            ),
                        ],
                    },
                )
        except Exception as e:
            # If we cannot introspect (permissions), let enqueue run and surface the DB error.
            biz.warn(
                "⚠️ 无法读取数据库字段信息，跳过迁移检查并继续尝试入队。"
                "可能原因：DB 用户缺少 information_schema 权限。"
                "建议：如后续入队失败，请检查数据库权限或按迁移文档更新 schema。",
                exc=e,
            )

        # Fail fast if delivery task table is not initialized
        biz.step("检查投递任务表是否已初始化（crawler.crawler_delivery_tasks）")
        try:
            exists = await self._delivery_tasks_table_exists(pool)
        except Exception as e:
            biz.fail(
                "❌ 检查投递任务表失败。可能原因：数据库连接异常或权限不足。建议：检查 DB 连接/权限后重试。",
                exc=e,
            )
            return _resp_err(
                "DB_ERROR",
                "delivery_tasks_table_check_failed",
                meta={"hint": "Check DB connection/permissions."},
                details=str(e),
            )

        if not exists:
            biz.fail(
                "❌ 投递任务表不存在，无法入队投递任务。可能原因：未执行数据库初始化/迁移。建议：运行 crawler/db/ddl.sql 初始化数据库后重试。",
            )
            return _resp_err(
                "NOT_INITIALIZED",
                "delivery_tasks_table_missing",
                meta={"hint": "Run database init/migrations for crawler (crawler/db/ddl.sql) to create crawler.crawler_delivery_tasks."},
            )
        biz.ok("投递任务表已就绪，可以开始读取条目并入队")

        # Load item magnet from public.article (tid)
        biz.step(f"读取条目信息：从 public.article 获取 magnet（tid={item_id}）")
        item_id_int = self._parse_item_id(item_id)
        row = await pool.fetchone_optional(
            "SELECT tid::text AS id, magnet FROM public.article WHERE tid=$1::bigint",
            item_id_int,
        )
        if not row:
            biz.fail(
                "❌ 未找到条目，无法投递。可能原因：条目已被删除或 tid 不存在。建议：刷新列表后重试。",
                item_id=str(item_id),
            )
            return _resp_err("NOT_FOUND", "item_not_found")

        magnet = str(row.get("magnet") or "")
        biz.ok("已读取条目信息", item_id=str(row.get("id")), magnet_len=len(magnet))

        # Validate save_path
        if not save_path:
            biz.fail(
                "❌ 投递失败：未填写保存路径(save_path)。"
                "可能原因：未设置默认路径或表单未提交该字段。"
                "建议：在页面填写保存路径，或先在配置中设置 115/CD2 默认路径后再投递。",
                item_id=str(row.get("id")),
                deliver_to=deliver_to,
            )
            return _resp_err(
                "MISSING_SAVE_PATH",
                "save_path_required",
                meta={"hint": "请在投递时填写 save_path，或先在配置中设置 115/CD2 默认路径。"},
            )

        # Enqueue delivery task
        biz.step("写入投递任务并入队（后台将异步执行）", item_id=str(row.get("id")), deliver_to=deliver_to)
        try:
            await enqueue_delivery_for_item(
                pool,
                item_id=str(row["id"]),
                subscription_id=None,
                deliver_to=deliver_to,
                magnet=magnet,
                save_path=save_path,
                notify_enabled=(cfg_global_deliver_notify if notify_enabled is None else (bool(notify_enabled) and cfg_global_deliver_notify)),
            )
        except Exception as e:
            biz.fail(
                "❌ 投递任务入队失败。"
                "可能原因：数据库 schema/权限异常，或投递任务表/索引缺失。"
                "建议：检查数据库迁移是否完成、是否有写权限，并确认 crawler.crawler_delivery_tasks 存在。",
                exc=e,
                item_id=str(row.get("id")),
                deliver_to=deliver_to,
                save_path=save_path,
            )
            return _resp_err(
                "ENQUEUE_FAILED",
                "deliver_enqueue_failed",
                meta={"hint": "Check DB schema/permissions and ensure crawler.crawler_delivery_tasks exists."},
                details=str(e),
            )

        biz.ok("✅ 投递请求已受理：任务已入队，稍后由 Worker 执行", item_id=str(row.get("id")), deliver_to=deliver_to)
        return _resp_ok({"item_id": str(row.get("id")), "deliver_to": deliver_to})

    # -------- status/health/home --------

    async def status(self) -> dict[str, Any]:
        """简化版配置状态（UI 侧边栏用）。

        只返回 4 行需要的信息：爬虫可用性、数据库、Cron、投递。
        """
        biz.info("🧭 查询爬虫状态（UI）")

        cfg0 = _load_ui_config()
        cfg = cfg0 if isinstance(cfg0, dict) else {}

        crawler_cfg = cfg.get("crawler", {}) if isinstance(cfg, dict) else {}
        deliver115_cfg = cfg.get("deliver_115", {}) if isinstance(cfg, dict) else {}
        delivercd2_cfg = cfg.get("deliver_cd2", {}) if isinstance(cfg, dict) else {}
        deliver_global = cfg.get("deliver", {}) if isinstance(cfg, dict) else {}
        planner_cfg = cfg.get("planner", {}) if isinstance(cfg, dict) else {}

        crawler_enabled = bool(crawler_cfg.get("enabled", True)) if isinstance(crawler_cfg, dict) else True
        enabled115 = bool(deliver115_cfg.get("enabled")) if isinstance(deliver115_cfg, dict) else False
        enabledCD2 = bool(delivercd2_cfg.get("enabled")) if isinstance(delivercd2_cfg, dict) else False
        notify_enabled = bool(deliver_global.get("notify_enabled", True)) if isinstance(deliver_global, dict) else True

        # DB status (best-effort: only check DSN presence; avoid blocking UI on connection attempts)
        db_ok = True
        dsn = ""
        try:
            from crawler.config import load_crawler_config

            ccfg = load_crawler_config()
            dsn = str(getattr(ccfg, "pg_dsn", "") or "")
            if not dsn.strip():
                db_ok = False
        except Exception:
            db_ok = False

        # Cron
        cron_enabled = bool(planner_cfg.get("enabled")) if isinstance(planner_cfg, dict) else False
        cron_expr = str(planner_cfg.get("cron") or "").strip() if isinstance(planner_cfg, dict) else ""

        # Optional CD2 quick check (best-effort; must never break status endpoint)
        cd2_ok = False
        if enabledCD2 and db_ok:
            try:
                from crawler.config import load_crawler_config
                from integrations.cd2_client import Cd2Client, Cd2Config

                ccfg = load_crawler_config()
                mode = str(getattr(ccfg, "deliver_cd2_mode", "cloudapi") or "cloudapi").strip() or "cloudapi"
                base_url = str(getattr(ccfg, "deliver_cd2_base_url", "") or getattr(ccfg, "deliver_cd2_url", "") or "").strip()
                username = str(getattr(ccfg, "deliver_cd2_username", "") or "").strip()
                password = str(getattr(ccfg, "deliver_cd2_password", "") or "").strip()
                grpc_addr = str(getattr(ccfg, "deliver_cd2_grpc_addr", "") or "").strip()
                token = str(getattr(ccfg, "deliver_cd2_token", "") or getattr(ccfg, "deliver_cd2_api_key", "") or "").strip()

                cli = Cd2Client(
                    Cd2Config(
                        mode=mode,
                        base_url=base_url,
                        username=username,
                        password=password,
                        grpc_addr=grpc_addr,
                        token=token,
                        auto_mkdir=False,
                    )
                )
                r = await cli.verify()
                cd2_ok = bool(r.get("ok")) if isinstance(r, dict) else True
            except Exception:
                cd2_ok = False

        # Mask DSN (security)
        dsn_mask = dsn
        try:
            if "://" in dsn_mask:
                sch, rest = dsn_mask.split("://", 1)
                if "@" in rest:
                    creds, host = rest.split("@", 1)
                    if ":" in creds:
                        user = creds.split(":", 1)[0]
                        dsn_mask = f"{sch}://{user}:***@{host}"
        except Exception:
            pass

        data = {
            "crawler": {
                "ok": bool(crawler_enabled),
                "enabled": bool(crawler_enabled),
                "reason": "" if crawler_enabled else "crawler_disabled",
            },
            "db": {
                "ok": bool(db_ok),
                "dsn_masked": dsn_mask,
                # keep legacy key name used by older UI
                "dsn": dsn_mask,
            },
            "cron": {"enabled": bool(cron_enabled), "expr": cron_expr},
            "deliver": {
                "to115": bool(enabled115),
                "toCD2": bool(enabledCD2),
                "notify_enabled": bool(notify_enabled),
                "cd2_ok": bool(cd2_ok),
            },
        }
        return _resp_ok(data)

    async def health(self) -> dict[str, Any]:
        """Health info for admin crawler page.

        Reuse dashboard service aggregation instead of a legacy helper.
        """
        from core.logging import get_trace_id
        from services.dashboard.usecases import DashboardUsecase

        trace_id = get_trace_id() or ""
        uc = DashboardUsecase(self.request)
        # keep UI-compatible payload
        return await uc.get_services(app=self.request.app, refresh=False, trace_id=trace_id)

    async def home_json(self, range: str = "all") -> dict[str, Any]:
        """Provide section stats for the crawler home tab.

        range: all | 24h | 7d
        """
        range = (range or "all").strip().lower()
        if range not in {"all", "24h", "7d"}:
            return _resp_err("INVALID_PARAM", "range must be one of all/24h/7d", details={"range": range})

        cache_key = f"home:{range}"
        now = _now_ts()
        cached = _HOME_CACHE.get(cache_key)
        if cached and now - cached[0] < _HOME_CACHE_TTL_S:
            return cached[1]

        try:
            pool = await _get_pool(self.request)
        except Exception:
            resp = _resp_ok({"sections": []}, meta={"range": range, "cached": False})
            _HOME_CACHE[cache_key] = (now, resp)
            return resp

        where = ""
        if range == "24h":
            where = "WHERE create_time >= now() - interval '24 hours'"
        elif range == "7d":
            where = "WHERE create_time >= now() - interval '7 days'"

        t0 = datetime.utcnow()
        try:
            rows = await pool.fetchall(
                f"""
                SELECT COALESCE(NULLIF(section,''), NULLIF(category,''), '其他') AS name,
                       COUNT(*)::int AS count
                FROM public.article
                {where}
                GROUP BY 1
                ORDER BY count DESC
                LIMIT 200
                """
            )
            sections = [{"name": str(r["name"]), "count": int(r["count"])} for r in (rows or [])]
            resp = _resp_ok({"sections": sections}, meta={"range": range, "cached": False})
        except Exception as e:
            biz.warning("crawler home_json query failed", exc=e)
            resp = _resp_ok({"sections": []}, meta={"range": range, "cached": False})

        dt_ms = int((datetime.utcnow() - t0).total_seconds() * 1000)
        biz.info(
            "crawler.home_json",
            range=range,
            rows=len(resp.get("data", {}).get("sections", []) or []),
            duration_ms=dt_ms,
        )
        _HOME_CACHE[cache_key] = (now, resp)
        return resp

    # -------- controls/tests --------
    async def run_once(self) -> dict[str, Any]:
        try:
            from crawler.runtime import run_once

            await run_once(self.request.app.state)
            return _resp_ok()
        except Exception as e:
            biz.error("crawler run_once failed", exc_info=True, exc=e)
            raise HTTPException(status_code=500, detail={"error": "run_once_failed", "message": str(e)}) from e

    async def validate_cron(self, expr: str) -> dict[str, Any]:
        # v48+: cron helpers live under crawler.scheduler
        from datetime import datetime

        from crawler.scheduler.cron import next_run_after, validate_cron_expr

        ok, err = validate_cron_expr(expr)
        if not ok:
            return _resp_err("INVALID_CRON", err or "invalid_cron")

        # Provide next 5 run times for UI.
        runs: list[str] = []
        try:
            cur = datetime.now().replace(second=0, microsecond=0)
            for _ in range(5):
                cur = next_run_after(expr, after=cur)
                runs.append(cur.isoformat())
        except Exception:
            runs = []

        return _resp_ok({"next_runs": runs})

    async def test_115(self, cookie: str) -> dict[str, Any]:
        from os import getenv

        from services.cloud115.usecases import Cloud115Usecase

        cookie = (cookie or "").strip() or (getenv("CLOUD115_COOKIE") or "").strip()
        if not cookie:
            return _resp_err("MISSING_COOKIE", "未配置 115 cookie：请设置环境变量 CLOUD115_COOKIE")

        uc = Cloud115Usecase(self.request)
        return await uc.test_cookie(cookie=cookie)

    async def test_cd2(self, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        """Test CD2 config by doing a real gRPC/CloudAPI probe (FindFileByPath('/')).

        - 不再做“瞎补 URL”的 HTTP 探测（那套在不同 bridge 实现里 0 成功率）
        - 直接走 python-clouddrive2 + CloudDrive2 官方 proto
        """
        try:
            from crawler.config import load_crawler_config
            from integrations.cd2_client import Cd2Client, Cd2Config, Cd2Error

            cur = load_crawler_config()
            d = (cfg or {}) or {}
            deliver = d or {}

            # If UI passed url/api_key (legacy), map to new fields
            base_url = (deliver.get("base_url") or deliver.get("url") or cur.deliver_cd2_base_url or cur.deliver_cd2_url or "").strip()
            mode = (deliver.get("mode") or cur.deliver_cd2_mode or "cloudapi").strip() or "cloudapi"

            cli = Cd2Client(
                Cd2Config(
                    mode=mode,
                    base_url=base_url,
                    username=(deliver.get("username") or cur.deliver_cd2_username or "").strip(),
                    password=(deliver.get("password") or cur.deliver_cd2_password or "").strip(),
                    grpc_addr=(deliver.get("grpc_addr") or cur.deliver_cd2_grpc_addr or "").strip(),
                    token=(deliver.get("token") or deliver.get("api_key") or cur.deliver_cd2_token or cur.deliver_cd2_api_key or "").strip(),
                    default_dir=(cur.deliver_cd2_save_path or "").strip(),
                    auto_mkdir=bool(deliver.get("auto_mkdir") if "auto_mkdir" in deliver else cur.deliver_cd2_auto_mkdir),
                    cloud_name=str(deliver.get("cloud_name") or deliver.get("cloudName") or cur.deliver_cd2_cloud_name or "").strip(),
                    cloud_account_id=str(deliver.get("cloud_account_id") or deliver.get("cloudAccountId") or cur.deliver_cd2_cloud_account_id or "").strip(),
                )
            )

            await cli.verify()
            return _resp_ok("OK", "✅ CD2 可用：已成功连接并读取根目录")
        except Cd2Error as e:
            return _resp_err("CD2_INVALID", str(e))
        except Exception as e:
            return _resp_err("CD2_TEST_FAILED", f"CD2 测试失败：{e}")

    async def cleanup(self, days: int = 30) -> dict[str, Any]:
        pool = await _get_pool(self.request)
        # Best-effort cleanup
        try:
            await pool.execute("DELETE FROM public.article WHERE create_time < now() - ($1::int || ' days')::interval", days)
        except Exception:
            pass
        try:
            # 无 crawler_delivery_tasks 表时直接跳过
            await pool.execute("SELECT 1")
        except Exception:
            pass
        return _resp_ok()

    # -------- data queries --------
    async def list_subscriptions(self) -> dict[str, Any]:
        from crawler.subscriptions.store import list_subscriptions

        pool = await _get_pool(self.request)
        subs = await list_subscriptions(pool)
        return _resp_ok(subs)

    async def delete_subscription(self, sub_id: str) -> dict[str, Any]:
        from crawler.subscriptions.store import delete_subscription

        pool = await _get_pool(self.request)
        await delete_subscription(pool, sub_id=sub_id)
        return _resp_ok()

    async def update_subscription(
        self,
        sub_id: str,
        *,
        name: str | None = None,
        deliver_to: str | None = None,
        save_path: str | None = None,
        deliver_targets: list[str] | None = None,
        save_paths: dict[str, str] | None = None,
        notify_enabled: bool | None = None,
        rule: dict[str, Any] | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        from crawler.subscriptions.store import update_subscription

        pool = await _get_pool(self.request)
        await update_subscription(
            pool,
            sub_id=sub_id,
            name=name,
            deliver_to=deliver_to,
            save_path=save_path,
            deliver_targets=deliver_targets,
            save_paths=save_paths,
            notify_enabled=notify_enabled,
            rule=rule,
            enabled=enabled,
        )
        return _resp_ok()

    async def meta(self) -> dict[str, Any]:
        """UI meta for subscription modal (sources / sections / modes)."""
        from crawler.config import load_crawler_config

        cfg = load_crawler_config()
        # UI 需要：来源列表 + 各来源可选板块（若为空则前端允许手动输入）。
        # 这里不读取数据库：爬虫可能尚未启用/PG 未就绪，但 UI 仍应可配置。
        # 强制给 UI 一个可用的下拉（iOS 不支持 datalist，且你不希望手动输入）。
        # 若配置/覆盖把 sections 设成空，则回退到内置默认。
        fallback_sehuatang = [
            "国产原创",
            "亚洲无码原创",
            "亚洲有码原创",
            "高清中文字幕",
            "素人有码系列",
            "4K原版",
            "VR视频区",
            "欧美无码",
        ]
        fallback_t66y = ["亚洲无码原创", "高清中文字幕", "国产精品", "动漫", "亚洲有码原创", "欧美无码"]

        sections_by_source: dict[str, list[str]] = {
            "sehuatang": list(cfg.sehuatang_sections or []) or fallback_sehuatang,
            "t66y": list(cfg.t66y_sections or []) or fallback_t66y,
            # 其他来源先用默认类目/占位，不要求你立刻做真实枚举。
            "javbus": list(cfg.javbus_categories or ("latest",)),
            "javbee": list(cfg.javbus_categories or ("latest",)),
        }
        modes = [
            {"id": "auto", "label": "自动（先快后稳）"},
            {"id": "fast", "label": "快速（HTTP 直连）"},
            {"id": "compat", "label": "兼容（FlareSolverr）"},
            {"id": "browser", "label": "浏览器（最稳）"},
        ]
        return {
            "ok": True,
            "data": {
                "sources": [
                    {"id": "sehuatang", "label": "色花堂"},
                    {"id": "t66y", "label": "T66Y"},
                    {"id": "javbus", "label": "JavBus"},
                    {"id": "javbee", "label": "JavBee"},
                ],
                "sections_by_source": sections_by_source,
                "modes": modes,
                "defaults": {"source": "sehuatang", "mode": "auto"},
            },
        }

    async def items(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        cursor: str = "",
        q: str = "",
        source: str = "",
        section: str = "",
        status: str = "",
        range: str = "all",
        sort: str = "newest",
    ) -> dict[str, Any]:
        """List crawler items (Admin UI).

        方案B（全对齐）：
        - 内容墙/详情读取 public.article（历史数据表）
        - 投递/订阅/任务使用 crawler.crawler_delivery_tasks（若表存在）
        """
        # ---- param validation ----
        limit = int(limit or 50)
        if limit < 1:
            limit = 1
        if limit > 200:
            return _resp_err("INVALID_PARAM", "limit must be <= 200", details={"limit": limit})

        range = (range or "all").strip().lower()
        if range not in {"all", "24h", "7d"}:
            return _resp_err("INVALID_PARAM", "range must be one of all/24h/7d", details={"range": range})

        sort = (sort or "newest").strip().lower()
        if sort not in {"newest", "oldest"}:
            return _resp_err("INVALID_PARAM", "sort must be one of newest/oldest", details={"sort": sort})

        q = (q or "").strip()
        source = (source or "").strip()
        section = (section or "").strip()
        status = (status or "").strip().lower()

        if status and status not in {"undelivered", "delivered", "failed"}:
            return _resp_err("INVALID_PARAM", "status must be one of undelivered/delivered/failed", details={"status": status})

        pool = await _get_pool(self.request)

        # Delivery tasks join is optional (DB might be initialized without crawler schema).
        has_tasks = await self._delivery_tasks_table_exists(pool)

        tasks_cols = """
            FALSE AS delivered,
            FALSE AS failed,
            FALSE AS sub_hit,
            0::int AS tasks_count,
            ''::text AS last_task_status,
            NULL::timestamptz AS last_task_at
        """
        tasks_join = ""
        if has_tasks:
            tasks_cols = """
            COALESCE(dt.delivered, FALSE) AS delivered,
            COALESCE(dt.failed, FALSE) AS failed,
            COALESCE(dt.sub_hit, FALSE) AS sub_hit,
            COALESCE(dt.tasks_count, 0) AS tasks_count,
            COALESCE(dt.last_status, '') AS last_task_status,
            dt.last_task_at AS last_task_at
            """
            tasks_join = """
            LEFT JOIN LATERAL (
                SELECT
                    bool_or(status='success') AS delivered,
                    bool_or(status='failed') AS failed,
                    bool_or(subscription_id IS NOT NULL) AS sub_hit,
                    count(*)::int AS tasks_count,
                    (array_agg(status ORDER BY updated_at DESC NULLS LAST, created_at DESC NULLS LAST))[1] AS last_status,
                    max(updated_at) AS last_task_at
                FROM crawler.crawler_delivery_tasks t
                WHERE t.item_id = a.tid::text
            ) dt ON TRUE
            """

        # 方案B：爬虫页只读取现有 public.article 表；字段名保持兼容：id/title/source/section/category/created_at/...
        base_sql = f"""
        SELECT
            a.tid::text              AS id,
            a.tid::text              AS item_id,
            a.title                  AS title,
            a.publish_date           AS publish_date,
            a.magnet                 AS magnet,
            a.preview_images         AS preview_images,
            a.detail_url             AS detail_url,
            a.size                   AS size,
            a.section                AS section,
            a.category               AS category,
            a.website                AS source,
            a.create_time            AS created_at,
            a.update_time            AS updated_at,
            a.sub_type               AS sub_type,
            a.number                 AS number,
            {tasks_cols}
        FROM public.article a
        {tasks_join}
        """

        # ---- filters ----
        where_clauses: list[str] = []
        params: list[Any] = []

        if q:
            params.append(f"%{q}%")
            where_clauses.append(f"a.title ILIKE ${len(params)}")
        if source:
            params.append(source)
            where_clauses.append(f"a.website = ${len(params)}")
        if section:
            params.append(section)
            where_clauses.append(f"COALESCE(NULLIF(a.section,''), NULLIF(a.category,'')) = ${len(params)}")

        if range == "24h":
            where_clauses.append("a.create_time >= now() - interval '24 hours'")
        elif range == "7d":
            where_clauses.append("a.create_time >= now() - interval '7 days'")

        # server-side status filter (only when tasks table exists; otherwise all are undelivered)
        if status and has_tasks:
            if status == "delivered":
                where_clauses.append("COALESCE(dt.delivered, FALSE) = TRUE")
            elif status == "failed":
                where_clauses.append("COALESCE(dt.delivered, FALSE) = FALSE AND COALESCE(dt.failed, FALSE) = TRUE")
            else:  # undelivered
                where_clauses.append("COALESCE(dt.delivered, FALSE) = FALSE AND COALESCE(dt.failed, FALSE) = FALSE")

        cursor_time: datetime | None = None
        cursor_tid: int | None = None
        if cursor:
            try:
                parts = cursor.split("|", 1)
                cursor_time = datetime.fromisoformat(parts[0])
                cursor_tid = int(parts[1])
            except Exception:
                return _resp_err("INVALID_PARAM", "invalid cursor", details={"cursor": cursor})

        # Keyset pagination: sort=newest uses "<" (older rows), sort=oldest uses ">" (newer rows)
        if cursor_time is not None and cursor_tid is not None:
            params.extend([cursor_time, cursor_tid])
            op = "<" if sort == "newest" else ">"
            where_clauses.append(f"(a.create_time, a.tid) {op} (${len(params) - 1}, ${len(params)})")

        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

        def _parse_preview_images(raw0: Any) -> tuple[str, list[str]]:
            raw = str(raw0 or "").strip()
            if not raw:
                return "", []
            urls: list[str] = []
            s = raw.strip()
            if s.lstrip().startswith("["):
                try:
                    import json as _json

                    arr = _json.loads(s)
                    if isinstance(arr, list):
                        urls = [str(x).strip() for x in arr if str(x).strip()]
                except Exception:
                    urls = []
            if not urls:
                if "," in s:
                    urls = [p.strip() for p in s.split(",") if p.strip()]
                else:
                    urls = [p.strip() for p in s.split() if p.strip()]
            cover = urls[0] if urls else ""
            return cover, urls

        t0 = datetime.utcnow()
        order_dir = "DESC" if sort == "newest" else "ASC"
        order_sql = f"ORDER BY a.create_time {order_dir} NULLS LAST, a.tid {order_dir}"
        if cursor_time is not None and cursor_tid is not None:
            params.append(limit)
            rows = await pool.fetchall(
                base_sql + f"{where_sql} {order_sql} LIMIT ${len(params)}",
                *params,
            )
        else:
            params.extend([limit, offset])
            rows = await pool.fetchall(
                base_sql + f"{where_sql} {order_sql} LIMIT ${len(params) - 1} OFFSET ${len(params)}",
                *params,
            )

        # post-process: cover_url + status
        out_rows: list[dict[str, Any]] = []
        for r in rows or []:
            rr = dict(r)
            cover, _urls = _parse_preview_images(rr.get("preview_images"))
            rr["cover_url"] = cover
            delivered = bool(rr.get("delivered"))
            failed = bool(rr.get("failed")) and not delivered
            rr["delivered"] = delivered
            rr["failed"] = failed
            rr["status"] = "delivered" if delivered else ("failed" if failed else "undelivered")
            out_rows.append(rr)

        # Meta for client-side filters
        try:
            src_rows = await pool.fetchall("SELECT DISTINCT website AS source FROM public.article WHERE website IS NOT NULL AND website<>'' ORDER BY website")
            sec_rows = await pool.fetchall(
                "SELECT DISTINCT COALESCE(NULLIF(section,''), NULLIF(category,'')) AS s FROM public.article WHERE (section<>'' OR category<>'') ORDER BY 1"
            )
            sources = [str(r["source"]) for r in src_rows if r.get("source")]
            sections = [str(r["s"]) for r in sec_rows if r.get("s")]
        except Exception:
            sources, sections = [], []

        next_cursor = ""
        if out_rows:
            last = out_rows[-1]
            try:
                ct = last.get("created_at")
                tid = last.get("id")
                if ct and tid:
                    ct_s = ct.isoformat() if hasattr(ct, "isoformat") else str(ct)
                    next_cursor = f"{ct_s}|{int(str(tid))}"
            except Exception:
                next_cursor = ""

        dt_ms = int((datetime.utcnow() - t0).total_seconds() * 1000)
        biz.info(
            "crawler.items",
            range=range,
            q=bool(q),
            source=source or "",
            section=section or "",
            status=status or "",
            cursor=bool(cursor),
            rows=len(out_rows or []),
            duration_ms=dt_ms,
        )

        return _resp_ok(
            out_rows,
            meta={"sources": sources, "sections": sections, "next_cursor": next_cursor, "range": range, "sort": sort},
        )

    async def item_detail(self, item_id: int | str) -> dict[str, Any]:
        """Item detail for Admin UI.

        方案B：主数据来自 public.article；投递任务来自 crawler.crawler_delivery_tasks（若存在）。
        """
        pool = await _get_pool(self.request)
        item_id_int = self._parse_item_id(item_id)

        row = await pool.fetchone_optional(
            """
            SELECT
                a.tid::text              AS id,
                a.tid::text              AS item_id,
                a.title                  AS title,
                a.publish_date           AS publish_date,
                a.publish_date           AS publish_time,   -- legacy key for UI
                a.magnet                 AS magnet,
                a.preview_images         AS preview_images,
                a.detail_url             AS detail_url,
                a.size                   AS size,
                a.section                AS section,
                a.category               AS category,
                a.website                AS source,
                a.create_time            AS created_at,
                a.update_time            AS updated_at,
                COALESCE(m.raw, '{}'::jsonb) AS raw
            FROM public.article a
            LEFT JOIN public.article_meta m ON m.tid = a.tid
            WHERE a.tid=$1::bigint
            """,
            item_id_int,
        )
        if not row:
            return _resp_err("NOT_FOUND", "item_not_found")

        out = dict(row)

        def _parse_preview_images(raw0: Any) -> tuple[str, list[str]]:
            raw = str(raw0 or "").strip()
            if not raw:
                return "", []
            urls: list[str] = []
            s = raw.strip()
            if s.lstrip().startswith("["):
                try:
                    import json as _json

                    arr = _json.loads(s)
                    if isinstance(arr, list):
                        urls = [str(x).strip() for x in arr if str(x).strip()]
                except Exception:
                    urls = []
            if not urls:
                if "," in s:
                    urls = [p.strip() for p in s.split(",") if p.strip()]
                else:
                    urls = [p.strip() for p in s.split() if p.strip()]
            cover = urls[0] if urls else ""
            return cover, urls

        cover, urls = _parse_preview_images(out.get("preview_images"))
        out["cover_url"] = cover
        out["preview_urls"] = urls

        # Delivery tasks (optional)
        delivered = False
        failed = False
        sub_hit = False
        tasks: list[dict[str, Any]] = []
        if await self._delivery_tasks_table_exists(pool):
            try:
                tasks = await pool.fetchall(
                    """
                    SELECT
                        id, subscription_id, item_id, deliver_to, magnet, save_path,
                        status, attempt, max_attempt, run_after, last_error, meta,
                        remote_kind, remote_backend, remote_task_id, remote_status, remote_progress,
                        remote_error_code, remote_error_msg, result_paths,
                        next_poll_at, poll_attempts, last_polled_at, submitted_at, finished_at,
                        notified_at, notify_success, notify_failed,
                        created_at, updated_at
                    FROM crawler.crawler_delivery_tasks
                    WHERE item_id=$1::text
                    ORDER BY updated_at DESC NULLS LAST, created_at DESC NULLS LAST
                    LIMIT 50
                    """,
                    str(item_id_int),
                )
            except Exception:
                tasks = []

        if tasks:
            delivered = any(str(t.get("status") or "").lower() == "success" for t in tasks)
            failed = (not delivered) and any(str(t.get("status") or "").lower() == "failed" for t in tasks)
            sub_hit = any(bool(t.get("subscription_id")) for t in tasks)

        out["delivery_tasks"] = tasks
        out["delivered"] = bool(delivered)
        out["failed"] = bool(failed)
        out["sub_hit"] = bool(sub_hit)
        out["status"] = "delivered" if delivered else ("failed" if failed else "undelivered")

        return _resp_ok(out)

    async def cover(self, item_id: int | str) -> Any:
        """Return local cached cover file.

        全对齐模式：cover_url 来自 public.article.preview_images 的第一张；
        不再依赖 crawler.crawler_items.cover_path。
        """
        from pathlib import Path

        from crawler.cover_cache import get_or_build_cover

        pool = await _get_pool(self.request)
        static_dir = (Path(__file__).resolve().parents[2] / "static").resolve()
        item_id_int = self._parse_item_id(item_id)
        res = await get_or_build_cover(pool=pool, item_id=item_id_int, w=360, h=540, static_dir=static_dir)
        return res.path

    async def tasks(self, limit: int = 50, offset: int = 0, status: str = "", deliver_to: str = "") -> dict[str, Any]:
        """Delivery tasks (保持原有功能语义)。

        列出投递任务队列，供管理页查看与重试。
        """

        pool = await _get_pool(self.request)

        # If task table is missing, return empty list with a clear hint instead of 500.
        if not await self._delivery_tasks_table_exists(pool):
            return _resp_ok([], meta={"hint": "delivery_tasks_table_missing", "action": "Run crawler/db/ddl.sql to initialize DB."})

        clauses: list[str] = []
        args: list[Any] = []
        if status:
            clauses.append(f"status=${len(args) + 1}")
            args.append(status)
        if deliver_to:
            clauses.append(f"deliver_to=${len(args) + 1}")
            args.append(deliver_to)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        # NOTE: 这里仍使用 crawler schema 的 delivery_tasks（用于订阅/投递功能）。
        # 管理页的内容列表已对齐到 public.article，不影响该队列表。
        sql = f"""
        SELECT id, subscription_id, item_id, deliver_to, magnet, save_path,
               status, attempt, max_attempt, run_after, last_error, meta,
               remote_kind, remote_backend, remote_task_id, remote_status, remote_progress,
               remote_error_code, remote_error_msg, result_paths,
               next_poll_at, poll_attempts, last_polled_at, submitted_at, finished_at,
               created_at, updated_at
        FROM crawler.crawler_delivery_tasks
        {where}
        ORDER BY created_at DESC
        LIMIT {int(limit)} OFFSET {int(offset)}
        """
        rows = await pool.fetchall(sql, *args)
        return _resp_ok(rows)

    async def retry_task(self, task_id: str) -> dict[str, Any]:
        from crawler.subscriptions.store import retry_delivery_task

        pool = await _get_pool(self.request)
        await retry_delivery_task(pool, task_id=task_id)
        return _resp_ok()

    async def retry_failed(self, limit: int = 200) -> dict[str, Any]:
        from crawler.subscriptions.store import retry_failed_tasks

        pool = await _get_pool(self.request)
        n = await retry_failed_tasks(pool, limit=limit)
        return _resp_ok({"retried": int(n or 0)})

    async def logs(self, limit: int = 200) -> dict[str, Any]:
        # recent_logs is an in-memory ring buffer
        buf = getattr(self.request.app.state, "recent_logs", None)
        if not buf:
            return _resp_ok([])
        try:
            data = list(buf.tail(limit))
        except Exception:
            data = []
        return _resp_ok(data)

    # -------- config --------
    async def config_get(self) -> dict[str, Any]:
        return _resp_ok(_load_ui_config())

    async def config_update(self, patch: dict[str, Any]) -> dict[str, Any]:
        current = _read_overrides()
        merged = _deep_merge(current, patch or {})
        _write_overrides(merged)
        return _resp_ok(_load_ui_config())

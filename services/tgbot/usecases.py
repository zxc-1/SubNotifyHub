from __future__ import annotations

import asyncio
import re
from typing import Any, Dict, List, Optional, Set, Union

from fastapi import Request, status
from fastapi.responses import JSONResponse, RedirectResponse

from core.admin_settings import ENV_PATH
from core.exceptions.base import ConfigurationError
from core.http import get_http_client
from core.logging.admin_ops import log_fetch, log_ok, log_run, logger
from core.logging.logctx import get_trace_id
from core.secret_mask import mask_sensitive
from core.storage import load_env_file
from core.ui_inline_hint import is_ui_inline_hint_text as _is_ui_inline_hint_text
from ports.settings_provider import get_settings, reload_settings
from services.cloud115 import usecases as cloud115_uc
from services.runtime.usecases import apply_runtime_settings as _apply_runtime_settings


async def save_settings(request: Request) -> Union[JSONResponse, RedirectResponse]:
    """Persist TG bot settings into .env and hot-reload runtime."""
    wants_json = False
    try:
        acc = str(request.headers.get("accept") or "").lower()
        wants_json = ("application/json" in acc) or (str(request.headers.get("x-requested-with") or "") == "fetch")
    except (AttributeError, TypeError):
        logger.detail("解析请求头失败，使用默认值 wants_json=False")
        wants_json = False

    form = await request.form()
    env_path = ENV_PATH
    log_run(logger, f"tgbot_settings: save -> {env_path}")

    bool_keys = {"CLOUD115_POLL_ON_SUBMIT", "TG_BOT_INBOUND_ENABLED"}
    text_keys = {
        "CLOUD115_COOKIE",
        "CLOUD115_QR_APP",
        "TG_BOT_WEBHOOK_SECRET",
        "TG_BOT_ALLOWED_USER_IDS",
        "CLOUD115_DUP_MODE",
        "CLOUD115_DUP_WINDOW_MINUTES",
    }
    secret_keys = {"CLOUD115_COOKIE", "TG_BOT_WEBHOOK_SECRET"}

    old_env: Dict[str, str] = await asyncio.to_thread(load_env_file, env_path)
    settings = get_settings()
    new_env: Dict[str, str] = dict(old_env)
    changed_keys: List[str] = []

    truthy = {"1", "true", "on", "yes"}
    for key in bool_keys:
        vals: List[Any] = []
        try:
            vals = list(form.getlist(key))  # type: ignore[attr-defined]
        except (AttributeError, TypeError):
            logger.detail(f"获取表单列表失败 - key={key}，尝试单值获取")
            v = form.get(key)
            if v is not None:
                vals = [v]
        is_checked = any(str(v).strip().lower() in truthy for v in vals)
        current_val = old_env.get(key)
        if current_val is None:
            current_val = "true" if bool(getattr(settings, key, False)) else "false"
        new_val = "true" if is_checked else "false"
        if new_val != str(current_val).strip().lower():
            new_env[key] = new_val
            changed_keys.append(key)

    for key in text_keys:
        if key not in form:
            continue
        val = str(form.get(key, "")).strip()
        if _is_ui_inline_hint_text(val):
            continue

        if key == "CLOUD115_QR_APP":
            try:
                fb = str(getattr(settings, "CLOUD115_QR_APP", "alipaymini") or "alipaymini")
            except (AttributeError, TypeError):
                fb = "alipaymini"
            val = cloud115_uc.normalize_app(val, fallback=fb)

        if key == "CLOUD115_DUP_MODE":
            v2 = val.strip().lower()
            if v2 in {"count", "counter", "cnt"}:
                val = "count"
            elif v2 in {"window", "ttl", "time"}:
                val = "window"
            else:
                continue

        if key == "CLOUD115_DUP_WINDOW_MINUTES":
            if val == "":
                if key in new_env:
                    new_env.pop(key, None)
                    changed_keys.append(key)
                continue
            try:
                n = int(val)
                if n < 0:
                    continue
                val = str(n)
            except (ValueError, TypeError):
                logger.detail(f"解析 CLOUD115_DUP_WINDOW_MINUTES 失败 - val={val}，跳过")
                continue

        if key in secret_keys and ("*" in val or "＊" in val):
            continue
        if key in secret_keys and val == "":
            continue

        if key == "TG_BOT_ALLOWED_USER_IDS":
            if val == "":
                if key in new_env:
                    new_env.pop(key, None)
                    changed_keys.append(key)
                continue
            nums = re.findall(r"\d+", val)
            seen: Set[str] = set()
            parts2: List[str] = []
            for n in nums:
                if n in seen:
                    continue
                seen.add(n)
                parts2.append(n)
            val = ",".join(parts2)

        current_val = old_env.get(key)
        if current_val is None:
            cv = getattr(settings, key, "")
            if key == "TG_BOT_ALLOWED_USER_IDS" and isinstance(cv, (list, tuple)):
                current_val = ",".join(str(x).strip() for x in cv if str(x).strip())
            else:
                current_val = str(cv or "")

        if val != str(current_val):
            new_env[key] = val
            changed_keys.append(key)

    # legacy compatibility
    try:
        mode_eff = str(new_env.get("CLOUD115_DUP_MODE", "") or "").strip().lower()
        if mode_eff in {"count", "window"}:
            desired = "true" if mode_eff == "count" else "false"
            cur0 = old_env.get("CLOUD115_DUP_PERSISTENT")
            if cur0 is None:
                cur0 = "true" if bool(getattr(settings, "CLOUD115_DUP_PERSISTENT", False)) else "false"
            if desired != str(cur0).strip().lower():
                new_env["CLOUD115_DUP_PERSISTENT"] = desired
                changed_keys.append("CLOUD115_DUP_PERSISTENT")
    except Exception:
        logger.detail("异常已抑制", exc_info=True)

    # write .env
    try:
        from core.storage import update_env_file

        log_run(logger, "tgbot_settings: write .env")
        changes: Dict[str, Optional[str]] = {}
        for k in changed_keys:
            changes[k] = str(new_env.get(k) or "") if k in new_env else None
        ok = await asyncio.to_thread(update_env_file, changes)
        if not ok:
            raise ConfigurationError("write .env failed")
        log_ok(logger, "tgbot_settings: .env written")
    except Exception as e:
        logger.fail("管理后台：无法write .env for tgbot settings", exc_info=True, trace_id=get_trace_id())
        title = "保存失败"
        body = f"写入配置文件失败：{e}"
        if wants_json:
            return JSONResponse(status_code=500, content={"ok": False, "title": title, "body": body})
        try:
            request.session["flash"] = {"title": title, "body": body}
        except (RuntimeError, KeyError):
            logger.detail("设置 session flash 失败（已忽略）")
        return RedirectResponse(url="/admin?tab=tgbot", status_code=status.HTTP_303_SEE_OTHER)

    # reload + rollback on failure
    try:
        log_run(logger, "tgbot_settings: reload")
        await asyncio.to_thread(reload_settings)
        log_ok(logger, "tgbot_settings: reloaded")
    except Exception as e:
        logger.fail("管理后台：reload_settings 失败 after tgbot settings, 正在回滚 .env", exc_info=True, trace_id=get_trace_id())
        try:
            from core.storage import update_env_file

            rollback: Dict[str, Optional[str]] = {}
            for k in changed_keys:
                rollback[k] = str(old_env.get(k) or "") if k in old_env else None
            await asyncio.to_thread(update_env_file, rollback)
            await asyncio.to_thread(reload_settings)
        except (OSError, RuntimeError, ValueError) as e2:
            logger.warning(f"回滚 .env 失败 - 原因={type(e2).__name__}")
        title = "配置校验失败"
        body = f"你保存的 TG Bot 配置无法生效，已自动回滚。错误信息：{e}"
        if wants_json:
            return JSONResponse(status_code=400, content={"ok": False, "title": title, "body": body})
        try:
            request.session["flash"] = {"title": title, "body": body}
        except (RuntimeError, KeyError):
            logger.detail("设置 session flash 失败（已忽略）")
        return RedirectResponse(url="/admin?tab=tgbot", status_code=status.HTTP_303_SEE_OTHER)

    # apply runtime
    try:
        log_run(logger, "tgbot_settings: apply runtime")
        await _apply_runtime_settings(request.app, changed_keys)
        log_ok(logger, "tgbot_settings: applied")
    except (RuntimeError, ValueError) as e:
        logger.warning(f"应用运行时设置失败（tgbot keys） - 原因={type(e).__name__}")

    # summary log (no secrets)
    try:
        sensitive = {"CLOUD115_COOKIE", "TG_BOT_WEBHOOK_SECRET"}
        changed = []
        for k in changed_keys:
            if k in sensitive:
                changed.append(f"{k}=<hidden>")
            else:
                changed.append(f"{k}={new_env.get(k, old_env.get(k, ''))}")
        log_ok(logger, f"tgbot_settings: saved ({len(changed_keys)} keys): {', '.join(changed)}")
    except (KeyError, ValueError, TypeError):
        log_ok(logger, f"tgbot_settings: saved ({len(changed_keys)} keys)")

    title = "已保存"
    body = "TG Bot 设置已保存并已尝试立即生效。"
    if wants_json:
        try:
            await asyncio.to_thread(reload_settings)
        except (RuntimeError, OSError):
            logger.detail("重新加载设置失败（已忽略）")
        allow_str = str(new_env.get("TG_BOT_ALLOWED_USER_IDS", "") or "").strip()
        inbound_enabled = str(new_env.get("TG_BOT_INBOUND_ENABLED", "") or "").strip().lower() in (
            "1",
            "true",
            "yes",
            "on",
        )
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "title": title,
                "body": body,
                "effective": {"TG_BOT_ALLOWED_USER_IDS": allow_str, "TG_BOT_INBOUND_ENABLED": inbound_enabled},
            },
        )

    try:
        request.session["flash"] = {"title": title, "body": body}
    except Exception:
        logger.detail("异常已抑制", exc_info=True)

    return RedirectResponse(url="/admin?tab=tgbot", status_code=status.HTTP_303_SEE_OTHER)


async def config_json(request: Request) -> Dict[str, Any]:
    log_fetch(logger, "tgbot: config fetch")
    settings = get_settings()

    def get_str(attr: str, default: str = "") -> str:
        try:
            return str(getattr(settings, attr, default) or default)
        except (AttributeError, TypeError):
            return default

    def get_int(attr: str, default: int = 0) -> int:
        try:
            return int(getattr(settings, attr, default) or default)
        except (AttributeError, TypeError, ValueError):
            return default

    def get_bool(attr: str, default: bool = False) -> bool:
        try:
            return bool(getattr(settings, attr, default))
        except (AttributeError, TypeError):
            return default

    def get_list(attr: str) -> List[Any]:
        try:
            val = getattr(settings, attr, None)
            if val is None:
                return []
            if isinstance(val, (list, tuple)):
                return list(val)
            s = str(val).strip()
            if not s:
                return []
            return [x.strip() for x in s.split(",") if x.strip()]
        except (AttributeError, TypeError):
            return []

    allowed_user_ids: List[int] = []
    try:
        raw_ids = get_list("TG_BOT_ALLOWED_USER_IDS")
        for uid in raw_ids:
            try:
                allowed_user_ids.append(int(uid))
            except (ValueError, TypeError):
                pass
    except (AttributeError, TypeError):
        pass

    features = get_list("TG_BOT_FEATURES")
    features_disabled = get_list("TG_BOT_FEATURES_DISABLED")

    config = {
        "bot_token": mask_sensitive(get_str("TG_BOT_TOKEN")),
        "chat_id": get_str("TG_CHAT_ID"),
        "bot_mode": get_str("TG_BOT_MODE", "polling"),
        "poll_timeout": get_int("TG_BOT_POLL_TIMEOUT", 25),
        "poll_drop_pending": get_bool("TG_BOT_POLL_DROP_PENDING_UPDATES"),
        "webhook_url": get_str("TG_BOT_WEBHOOK_URL"),
        "webhook_secret": mask_sensitive(get_str("TG_BOT_WEBHOOK_SECRET")),
        "webhook_drop_pending": get_bool("TG_BOT_WEBHOOK_DROP_PENDING"),
        "webhook_return_ok": get_bool("TG_BOT_WEBHOOK_RETURN_OK", True),
        "job_enabled": get_bool("TG_BOT_JOB_ENABLED"),
        "inbound_enabled": get_bool("TG_BOT_INBOUND_ENABLED", True),
        "outbox_enabled": get_bool("TG_BOT_OUTBOX_ENABLED", True),
        "parse_mode": get_str("TG_PARSE_MODE", "Markdown"),
        "rate_limit": get_int("TG_BOT_RATE_LIMIT", 80),
        "allowed_user_ids": allowed_user_ids,
        "cloud115_cookie": mask_sensitive(get_str("CLOUD115_COOKIE")),
        "cloud115_qr_app": get_str("CLOUD115_QR_APP", "alipaymini"),
        "cloud115_dup_mode": get_str("CLOUD115_DUP_MODE"),
        "cloud115_dup_window": get_int("CLOUD115_DUP_WINDOW_MINUTES", 10),
        "cloud115_health_enabled": get_bool("CLOUD115_HEALTHCHECK_ENABLED", True),
        "cloud115_poll_on_submit": get_bool("CLOUD115_POLL_ON_SUBMIT", True),
        "features": features,
        "features_disabled": features_disabled,
    }

    return {"ok": True, "config": config}


async def info_json(
    request: Request,
    *,
    http_client: Any | None = None,
    settings: Any | None = None,
) -> Dict[str, Any]:
    log_fetch(logger, "tgbot: info fetch")
    settings = settings or get_settings()

    bot_token = str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip()
    if not bot_token:
        return {"ok": False, "detail": "Bot token not configured"}

    bot_info = None
    try:
        client = http_client or await get_http_client()
        url = f"https://api.telegram.org/bot{bot_token}/getMe"
        resp = await client.get(url, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            if data.get("ok") and data.get("result"):
                result = data["result"]
                bot_info = {
                    "first_name": result.get("first_name", "Bot"),
                    "username": result.get("username", ""),
                    "photo_url": None,
                }
    except Exception as e:
        logger.detail(f"tgbot: getMe 失败 - {type(e).__name__}: {e}")

    if not bot_info:
        return {"ok": False, "detail": "Bot not connected"}

    mode = str(getattr(settings, "TG_BOT_MODE", "polling") or "polling").lower()

    queue_size = 0
    try:
        worker = getattr(request.app.state, "notifier_worker", None)
        if worker and hasattr(worker, "queue_size"):
            queue_size = worker.queue_size()
    except (AttributeError, TypeError):
        pass

    return {
        "ok": True,
        "bot": {
            "first_name": bot_info["first_name"],
            "username": bot_info["username"],
            "photo_url": bot_info["photo_url"],
            "mode": mode,
            "queue_size": queue_size,
        },
    }

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Dict, List, Optional, Set, Union

from fastapi import Request, status
from fastapi.responses import JSONResponse, RedirectResponse

from core.admin_settings import ENV_PATH
from core.bool_flags import parse_bool_flag
from core.exceptions.base import ConfigurationError
from core.http import get_http_client
from core.logging.admin_ops import log_fetch, log_ok, log_run, logger
from core.logging.logctx import get_trace_id
from core.secret_mask import mask_sensitive
from core.storage import load_env_file
from core.ui_inline_hint import is_ui_inline_hint_text as _is_ui_inline_hint_text
from ports.settings_provider import get_settings, reload_settings, reload_settings_strict
from services.cloud115 import usecases as cloud115_uc
from services.runtime.usecases import apply_runtime_settings as _apply_runtime_settings
from services.tgbot.flow_types import TgBotSettingsSaveState

_BOOL_SETTING_KEYS = {"CLOUD115_POLL_ON_SUBMIT", "TG_BOT_INBOUND_ENABLED"}
_TEXT_SETTING_KEYS = {
    "CLOUD115_COOKIE",
    "CLOUD115_QR_APP",
    "TG_BOT_WEBHOOK_SECRET",
    "TG_BOT_ALLOWED_USER_IDS",
    "CLOUD115_DUP_MODE",
    "CLOUD115_DUP_WINDOW_MINUTES",
}
_SECRET_SETTING_KEYS = {"CLOUD115_COOKIE", "TG_BOT_WEBHOOK_SECRET"}
_TRUTHY_VALUES = {"1", "true", "on", "yes"}
_SENSITIVE_SAVE_KEYS = {"CLOUD115_COOKIE", "TG_BOT_WEBHOOK_SECRET"}


def _append_changed_key(changed_keys: List[str], key: str) -> None:
    if key not in changed_keys:
        changed_keys.append(key)


def _request_wants_json(request: Request) -> bool:
    try:
        accept = str(request.headers.get("accept") or "").lower()
        requested_with = str(request.headers.get("x-requested-with") or "")
        return ("application/json" in accept) or (requested_with == "fetch")
    except (AttributeError, TypeError):
        logger.detail("解析请求头失败，使用默认值 wants_json=False")
        return False


def _fallback_env_value(old_env: Dict[str, str], settings: Any, key: str, *, default: Any = "") -> str:
    current = old_env.get(key)
    if current is not None:
        return str(current)
    value = getattr(settings, key, default)
    return str(value or default)


def _fallback_bool_env_value(old_env: Dict[str, str], settings: Any, key: str, *, default: bool = False) -> str:
    current = old_env.get(key)
    if current is not None:
        return str(current).strip().lower()
    return "true" if parse_bool_flag(getattr(settings, key, default), default=default) else "false"


def _get_form_list(form: Any, key: str) -> List[Any]:
    try:
        return list(form.getlist(key))  # type: ignore[attr-defined]
    except (AttributeError, TypeError):
        logger.detail(f"获取表单列表失败 - key={key}，尝试单值获取")
        value = form.get(key)
        return [value] if value is not None else []


def _normalize_qr_app(value: str, settings: Any) -> str:
    try:
        fallback = str(getattr(settings, "CLOUD115_QR_APP", "alipaymini") or "alipaymini")
    except (AttributeError, TypeError):
        fallback = "alipaymini"
    return cloud115_uc.normalize_app(value, fallback=fallback)


def _normalize_dup_mode(value: str) -> Optional[str]:
    normalized = value.strip().lower()
    if normalized in {"count", "counter", "cnt"}:
        return "count"
    if normalized in {"window", "ttl", "time"}:
        return "window"
    return None


def _clear_env_key(new_env: Dict[str, str], changed_keys: List[str], key: str) -> None:
    if key in new_env:
        new_env.pop(key, None)
        _append_changed_key(changed_keys, key)


def _normalize_dup_window(
    value: str,
    *,
    new_env: Dict[str, str],
    changed_keys: List[str],
    key: str,
) -> Optional[str]:
    if value == "":
        _clear_env_key(new_env, changed_keys, key)
        return None
    try:
        number = int(value)
        if number < 0:
            return None
        return str(number)
    except (ValueError, TypeError):
        logger.warn(
            "⚠️ CLOUD115_DUP_WINDOW_MINUTES 配置无效：必须是非负整数，已跳过本次修改（旧值保持不变）。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            当前值=value,
        )
        return None


def _normalize_allowed_user_ids(
    value: str,
    *,
    new_env: Dict[str, str],
    changed_keys: List[str],
    key: str,
) -> Optional[str]:
    if value == "":
        _clear_env_key(new_env, changed_keys, key)
        return None
    numbers = re.findall(r"\d+", value)
    seen: Set[str] = set()
    ordered: List[str] = []
    for number in numbers:
        if number in seen:
            continue
        seen.add(number)
        ordered.append(number)
    return json.dumps([int(x) for x in ordered], ensure_ascii=False)


def _normalize_text_setting(
    key: str,
    value: str,
    *,
    settings: Any,
    new_env: Dict[str, str],
    changed_keys: List[str],
) -> Optional[str]:
    if key == "CLOUD115_QR_APP":
        return _normalize_qr_app(value, settings)
    if key == "CLOUD115_DUP_MODE":
        return _normalize_dup_mode(value)
    if key == "CLOUD115_DUP_WINDOW_MINUTES":
        return _normalize_dup_window(value, new_env=new_env, changed_keys=changed_keys, key=key)
    if key == "TG_BOT_ALLOWED_USER_IDS":
        return _normalize_allowed_user_ids(value, new_env=new_env, changed_keys=changed_keys, key=key)
    return value


def _current_text_setting_value(old_env: Dict[str, str], settings: Any, key: str) -> str:
    current = old_env.get(key)
    if current is not None:
        return str(current)
    value = getattr(settings, key, "")
    if key == "TG_BOT_ALLOWED_USER_IDS" and isinstance(value, (list, tuple)):
        try:
            return json.dumps([int(x) for x in value if str(x).strip()], ensure_ascii=False)
        except Exception:
            return str(value)
    return str(value or "")


def _apply_bool_settings(form: Any, old_env: Dict[str, str], new_env: Dict[str, str], changed_keys: List[str], settings: Any) -> None:
    for key in _BOOL_SETTING_KEYS:
        values = _get_form_list(form, key)
        is_checked = any(str(v).strip().lower() in _TRUTHY_VALUES for v in values)
        current_value = _fallback_bool_env_value(old_env, settings, key)
        next_value = "true" if is_checked else "false"
        if next_value != current_value:
            new_env[key] = next_value
            _append_changed_key(changed_keys, key)


def _apply_text_settings(form: Any, old_env: Dict[str, str], new_env: Dict[str, str], changed_keys: List[str], settings: Any) -> None:
    for key in _TEXT_SETTING_KEYS:
        if key not in form:
            continue
        raw_value = str(form.get(key, "")).strip()
        if _is_ui_inline_hint_text(raw_value):
            continue
        if key in _SECRET_SETTING_KEYS and ("*" in raw_value or "＊" in raw_value):
            continue
        if key in _SECRET_SETTING_KEYS and raw_value == "":
            continue

        normalized = _normalize_text_setting(
            key,
            raw_value,
            settings=settings,
            new_env=new_env,
            changed_keys=changed_keys,
        )
        if normalized is None:
            continue
        current_value = _current_text_setting_value(old_env, settings, key)
        if normalized != current_value:
            new_env[key] = normalized
            _append_changed_key(changed_keys, key)


def _apply_dup_mode_compat(old_env: Dict[str, str], new_env: Dict[str, str], changed_keys: List[str], settings: Any) -> None:
    try:
        mode_effective = str(new_env.get("CLOUD115_DUP_MODE", "") or "").strip().lower()
        if mode_effective not in {"count", "window"}:
            return
        desired = "true" if mode_effective == "count" else "false"
        current = _fallback_bool_env_value(old_env, settings, "CLOUD115_DUP_PERSISTENT")
        if desired != current:
            new_env["CLOUD115_DUP_PERSISTENT"] = desired
            _append_changed_key(changed_keys, "CLOUD115_DUP_PERSISTENT")
    except Exception as exc:
        logger.warn_once(
            "兼容处理 CLOUD115_DUP_MODE 时发生异常：已跳过该兼容写入（不影响本次保存）。"
            "建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            exc=exc,
        )


def _build_env_changes(new_env: Dict[str, str], changed_keys: List[str]) -> Dict[str, Optional[str]]:
    changes: Dict[str, Optional[str]] = {}
    for key in changed_keys:
        changes[key] = str(new_env.get(key) or "") if key in new_env else None
    return changes


async def _write_env_changes(env_path: Any, new_env: Dict[str, str], changed_keys: List[str]) -> None:
    from core.storage import update_env_file

    log_run(logger, "▶️ 写入配置文件：开始将变更写入 .env。失败将提示并保持旧配置不变。", 配置文件=str(env_path))
    ok = await asyncio.to_thread(update_env_file, _build_env_changes(new_env, changed_keys))
    if not ok:
        raise ConfigurationError("write .env failed")
    log_ok(logger, "✅ 写入配置文件成功：.env 已更新。无需操作。", 配置文件=str(env_path))


async def _rollback_env_changes(old_env: Dict[str, str], changed_keys: List[str]) -> None:
    from core.storage import update_env_file

    rollback = _build_env_changes(old_env, changed_keys)
    await asyncio.to_thread(update_env_file, rollback)
    await asyncio.to_thread(reload_settings)


def _response_redirect(url: str = "/admin?tab=tgbot") -> RedirectResponse:
    return RedirectResponse(url=url, status_code=status.HTTP_303_SEE_OTHER)


def _set_flash_message(request: Request, title: str, body: str) -> None:
    try:
        request.session["flash"] = {"title": title, "body": body}
    except (RuntimeError, KeyError):
        logger.warn_once("⚠️ 非关键异常已忽略：设置 session flash 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")


def _error_response(request: Request, *, wants_json: bool, title: str, body: str, status_code: int) -> Union[JSONResponse, RedirectResponse]:
    if wants_json:
        return JSONResponse(status_code=status_code, content={"ok": False, "title": title, "body": body})
    _set_flash_message(request, title, body)
    return _response_redirect()


async def _success_response(
    request: Request,
    *,
    wants_json: bool,
    title: str,
    body: str,
    new_env: Dict[str, str],
) -> Union[JSONResponse, RedirectResponse]:
    if wants_json:
        try:
            await asyncio.to_thread(reload_settings)
        except (RuntimeError, OSError):
            logger.warn_once("⚠️ 非关键异常已忽略：重新加载设置失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。")
        settings = get_settings()
        allow_str = _current_text_setting_value(new_env, settings, "TG_BOT_ALLOWED_USER_IDS")
        inbound_enabled = (
            _fallback_bool_env_value(
                new_env,
                settings,
                "TG_BOT_INBOUND_ENABLED",
                default=True,
            )
            .strip()
            .lower()
            in _TRUTHY_VALUES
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
    _set_flash_message(request, title, body)
    return _response_redirect()


async def _reload_settings_or_rollback(
    *,
    request: Request,
    wants_json: bool,
    old_env: Dict[str, str],
    changed_keys: List[str],
) -> Optional[Union[JSONResponse, RedirectResponse]]:
    try:
        log_run(logger, "▶️ 配置热重载：开始重新加载并校验新配置。失败将自动回滚。")
        await asyncio.to_thread(reload_settings_strict)
        log_ok(logger, "✅ 配置热重载完成：新设置已生效（无需重启）。无需操作。")
        return None
    except Exception as exc:
        logger.fail(
            "❌ TG Bot 配置校验失败：新配置无法生效，正在自动回滚到旧配置。常见原因：列表/数字/URL 格式不正确。建议检查刚修改的字段并重新保存。",
            trace_id=get_trace_id(),
            exc_info=True,
        )
        try:
            await _rollback_env_changes(old_env, changed_keys)
        except (OSError, RuntimeError, ValueError) as rollback_exc:
            logger.fail(
                "❌ 自动回滚失败：无法恢复 .env 旧值，当前配置可能不一致。建议立即检查 .env 并手动修复。",
                原因=type(rollback_exc).__name__,
                exc_info=True,
            )
        title = "配置校验失败"
        body = f"你保存的 TG Bot 配置无法生效，已自动回滚。错误信息：{exc}"
        return _error_response(request, wants_json=wants_json, title=title, body=body, status_code=400)


async def _apply_runtime_settings_safe(request: Request, changed_keys: List[str]) -> None:
    try:
        log_run(logger, "▶️ 应用运行时配置：开始把变更写入运行时设置。部分变更可能需要重启才能完全生效。")
        await _apply_runtime_settings(request.app, changed_keys)
        log_ok(logger, "✅ 应用运行时配置成功：运行时设置已更新。无需操作。")
    except (RuntimeError, ValueError) as exc:
        logger.warn(
            "⚠️ 已保存配置但应用运行时设置失败：部分变更可能需要刷新页面或重启服务才会完全生效。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            原因=type(exc).__name__,
        )


def _log_save_summary(changed_keys: List[str], old_env: Dict[str, str], new_env: Dict[str, str]) -> None:
    try:
        changed = []
        for key in changed_keys:
            if key in _SENSITIVE_SAVE_KEYS:
                changed.append(f"{key}=<hidden>")
            else:
                changed.append(f"{key}={new_env.get(key, old_env.get(key, ''))}")
        log_ok(logger, "✅ 保存 TG Bot 配置完成：已保存变更项（敏感字段已隐藏）。如页面提示需重启，请按提示操作。", 变更项数=len(changed_keys))
    except (KeyError, ValueError, TypeError):
        log_ok(logger, "✅ 保存 TG Bot 配置完成：已保存变更项（敏感字段已隐藏）。如页面提示需重启，请按提示操作。", 变更项数=len(changed_keys))


def _setting_str(settings: Any, attr: str, default: str = "") -> str:
    try:
        return str(getattr(settings, attr, default) or default)
    except (AttributeError, TypeError):
        return default


def _setting_int(settings: Any, attr: str, default: int = 0) -> int:
    try:
        value = getattr(settings, attr, default)
        if value is None or (isinstance(value, str) and value.strip() == ""):
            return default
        return int(value)
    except (AttributeError, TypeError, ValueError):
        return default


def _setting_bool(settings: Any, attr: str, default: bool = False) -> bool:
    try:
        return parse_bool_flag(getattr(settings, attr, default), default=default)
    except (AttributeError, TypeError):
        return default


def _setting_raw_any(settings: Any, *attrs: str, default: Any = None) -> Any:
    for attr in attrs:
        try:
            value = getattr(settings, attr)
        except AttributeError:
            continue
        if isinstance(value, str) and value.strip() == "":
            continue
        if value is not None:
            return value
    return default


def _setting_int_any(settings: Any, *attrs: str, default: int = 0) -> int:
    try:
        return int(_setting_raw_any(settings, *attrs, default=default))
    except (TypeError, ValueError):
        return default


def _setting_bool_any(settings: Any, *attrs: str, default: bool = False) -> bool:
    try:
        return parse_bool_flag(_setting_raw_any(settings, *attrs, default=default), default=default)
    except TypeError:
        return default


def _setting_list(settings: Any, attr: str) -> List[Any]:
    try:
        value = getattr(settings, attr, None)
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            return list(value)
        text = str(value).strip()
        if not text:
            return []
        if text.startswith("[") and text.endswith("]"):
            try:
                parsed = json.loads(text)
            except (json.JSONDecodeError, TypeError):
                parsed = None
            if isinstance(parsed, (list, tuple)):
                return list(parsed)
        return [x.strip() for x in text.split(",") if x.strip()]
    except (AttributeError, TypeError):
        return []


def _load_allowed_user_ids(settings: Any) -> List[int]:
    allowed_user_ids: List[int] = []
    invalid_uid_count = 0
    for uid in _setting_list(settings, "TG_BOT_ALLOWED_USER_IDS"):
        try:
            allowed_user_ids.append(int(uid))
        except (ValueError, TypeError):
            invalid_uid_count += 1
    if invalid_uid_count:
        logger.warn("⚠️ TG_BOT_ALLOWED_USER_IDS 包含无效用户 ID：已忽略无法转换为整数的项。建议在管理后台重新保存以自动规范化。", 忽略数量=invalid_uid_count)
    return allowed_user_ids


def _build_config_payload(settings: Any) -> Dict[str, Any]:
    return {
        "bot_token": mask_sensitive(_setting_str(settings, "TG_BOT_TOKEN")),
        "chat_id": _setting_str(settings, "TG_CHAT_ID"),
        "bot_mode": _setting_str(settings, "TG_BOT_MODE", "polling"),
        "poll_timeout": _setting_int(settings, "TG_BOT_POLL_TIMEOUT", 25),
        "poll_drop_pending": _setting_bool(settings, "TG_BOT_POLL_DROP_PENDING_UPDATES"),
        "webhook_url": _setting_str(settings, "TG_BOT_WEBHOOK_URL"),
        "webhook_secret": mask_sensitive(_setting_str(settings, "TG_BOT_WEBHOOK_SECRET")),
        "webhook_drop_pending": _setting_bool_any(settings, "TG_BOT_WEBHOOK_DROP_PENDING_UPDATES", "TG_BOT_WEBHOOK_DROP_PENDING"),
        "webhook_return_ok": _setting_bool_any(settings, "TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR", "TG_BOT_WEBHOOK_RETURN_OK", default=True),
        "job_enabled": _setting_bool_any(settings, "TG_JOB_ENABLED", "TG_BOT_JOB_ENABLED"),
        "inbound_enabled": _setting_bool(settings, "TG_BOT_INBOUND_ENABLED", True),
        "outbox_enabled": _setting_bool_any(settings, "TG_OUTBOX_ENABLED", "TG_BOT_OUTBOX_ENABLED", default=True),
        "parse_mode": _setting_str(settings, "TG_PARSE_MODE", "Markdown"),
        "rate_limit": _setting_int_any(settings, "TG_RATE_LIMIT_MS", "TG_BOT_RATE_LIMIT", default=80),
        "allowed_user_ids": _load_allowed_user_ids(settings),
        "cloud115_cookie": mask_sensitive(_setting_str(settings, "CLOUD115_COOKIE")),
        "cloud115_qr_app": _setting_str(settings, "CLOUD115_QR_APP", "alipaymini"),
        "cloud115_dup_mode": _setting_str(settings, "CLOUD115_DUP_MODE"),
        "cloud115_dup_window": _setting_int(settings, "CLOUD115_DUP_WINDOW_MINUTES", 10),
        "cloud115_health_enabled": _setting_bool(settings, "CLOUD115_HEALTHCHECK_ENABLED", True),
        "cloud115_poll_on_submit": _setting_bool(settings, "CLOUD115_POLL_ON_SUBMIT", True),
        "features": _setting_list(settings, "TG_BOT_FEATURES"),
        "features_disabled": _setting_list(settings, "TG_BOT_FEATURES_DISABLED"),
    }


async def parse_settings_request(request: Request) -> TgBotSettingsSaveState:
    wants_json = _request_wants_json(request)
    form = await request.form()
    env_path = ENV_PATH
    log_run(logger, "▶️ 保存 TG Bot 配置：开始读取表单并计算变更项。失败将返回错误提示给前端。", 配置文件=str(env_path))

    old_env: Dict[str, str] = await asyncio.to_thread(load_env_file, env_path)
    settings = get_settings()
    return TgBotSettingsSaveState(
        request=request,
        wants_json=wants_json,
        form=form,
        env_path=env_path,
        old_env=old_env,
        new_env=dict(old_env),
        settings=settings,
    )


def normalize_settings_form(state: TgBotSettingsSaveState) -> TgBotSettingsSaveState:
    _apply_bool_settings(state.form, state.old_env, state.new_env, state.changed_keys, state.settings)
    _apply_text_settings(state.form, state.old_env, state.new_env, state.changed_keys, state.settings)
    _apply_dup_mode_compat(state.old_env, state.new_env, state.changed_keys, state.settings)
    return state


async def apply_env_diff(state: TgBotSettingsSaveState) -> TgBotSettingsSaveState:
    try:
        await _write_env_changes(state.env_path, state.new_env, state.changed_keys)
    except Exception as exc:
        logger.fail(
            "❌ 保存 TG Bot 配置失败：无法写入 .env（配置未保存）。可能原因：文件权限不足/磁盘空间不足/文件被占用。建议检查容器挂载与写权限后重试。",
            文件=str(state.env_path),
            trace_id=get_trace_id(),
            exc_info=True,
        )
        state.error_response = _error_response(
            state.request,
            wants_json=state.wants_json,
            title="保存失败",
            body=f"写入配置文件失败：{exc}",
            status_code=500,
        )
    return state


async def write_reload_or_rollback(state: TgBotSettingsSaveState) -> TgBotSettingsSaveState:
    if state.error_response is not None:
        return state

    reload_failed = await _reload_settings_or_rollback(
        request=state.request,
        wants_json=state.wants_json,
        old_env=state.old_env,
        changed_keys=state.changed_keys,
    )
    if reload_failed is not None:
        state.response = reload_failed
        return state

    await _apply_runtime_settings_safe(state.request, state.changed_keys)
    _log_save_summary(state.changed_keys, state.old_env, state.new_env)
    state.title = "已保存"
    state.body = "TG Bot 设置已保存并已尝试立即生效。"
    return state


async def build_settings_response(state: TgBotSettingsSaveState) -> Union[JSONResponse, RedirectResponse]:
    if state.error_response is not None:
        return state.error_response
    if state.response is not None:
        return state.response
    title = state.title or "已保存"
    body = state.body or "TG Bot 设置已保存并已尝试立即生效。"
    return await _success_response(
        state.request,
        wants_json=state.wants_json,
        title=title,
        body=body,
        new_env=state.new_env,
    )


async def save_settings(request: Request) -> Union[JSONResponse, RedirectResponse]:
    """Persist TG bot settings into .env and hot-reload runtime."""
    state = await parse_settings_request(request)
    state = normalize_settings_form(state)
    state = await apply_env_diff(state)
    state = await write_reload_or_rollback(state)
    return await build_settings_response(state)


def load_tgbot_settings_snapshot() -> Any:
    log_fetch(logger, "获取 TG Bot 配置：读取当前配置供前端展示。失败将返回错误提示。")
    return get_settings()


async def build_tgbot_config_response(snapshot: Any) -> Dict[str, Any]:
    return {"ok": True, "config": _build_config_payload(snapshot)}


async def config_json(request: Request) -> Dict[str, Any]:
    del request
    snapshot = load_tgbot_settings_snapshot()
    return await build_tgbot_config_response(snapshot)


def load_tgbot_info_snapshot(request: Request, *, settings: Any | None = None) -> Dict[str, Any]:
    resolved_settings = settings or get_settings()

    queue_size = 0
    try:
        worker = getattr(request.app.state, "notifier_worker", None)
        if worker and hasattr(worker, "queue_size"):
            queue_size = worker.queue_size()
    except (AttributeError, TypeError):
        pass

    return {
        "settings": resolved_settings,
        "queue_size": queue_size,
    }


def _tgbot_queue_size(snapshot: Dict[str, Any]) -> int:
    try:
        return int(snapshot.get("queue_size") or 0)
    except (TypeError, ValueError):
        return 0


def _parse_tgbot_getme_data(data: Any) -> tuple[dict[str, Any] | None, bool, str | None]:
    if not isinstance(data, dict):
        return None, True, None
    if data.get("ok") is False:
        description = str(data.get("description") or data.get("error") or "").strip()
        return None, False, f"Telegram getMe failed: {description}" if description else "Telegram getMe failed"
    if not data.get("ok"):
        return None, True, None

    result = data.get("result")
    if not isinstance(result, dict) or not result:
        return None, True, None

    first_name = result.get("first_name", "Bot")
    username = result.get("username", "")
    if not isinstance(first_name, str) or not isinstance(username, str):
        return None, True, None
    return {"first_name": first_name, "username": username, "photo_url": None}, False, None


async def _fetch_tgbot_getme_info(bot_token: str, *, http_client: Any | None = None) -> tuple[dict[str, Any] | None, bool, str | None]:
    try:
        client = http_client or await get_http_client()
        url = f"https://api.telegram.org/bot{bot_token}/getMe"
        resp = await client.get(url, timeout=10)
        if resp.status_code != 200:
            return None, False, None
        try:
            data = resp.json()
        except (TypeError, ValueError):
            return None, True, None
        return _parse_tgbot_getme_data(data)
    except Exception as exc:
        safe_error = str(exc).replace(bot_token, mask_sensitive(bot_token)) if bot_token else str(exc)
        logger.detail(f"tgbot: getMe 失败 - {type(exc).__name__}: {safe_error}")
        return None, False, None


def _tgbot_info_failure_detail(*, invalid_getme_response: bool, getme_error_detail: str | None) -> str:
    if getme_error_detail:
        return getme_error_detail
    if invalid_getme_response:
        return "Telegram getMe response invalid"
    return "Bot not connected"


async def build_tgbot_info_response(snapshot: Dict[str, Any], *, http_client: Any | None = None) -> Dict[str, Any]:
    settings = snapshot.get("settings")
    queue_size = _tgbot_queue_size(snapshot)
    bot_token = str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip()
    if not bot_token:
        return {"ok": False, "detail": "Bot token not configured"}

    bot_info, invalid_getme_response, getme_error_detail = await _fetch_tgbot_getme_info(bot_token, http_client=http_client)
    if not bot_info:
        return {"ok": False, "detail": _tgbot_info_failure_detail(invalid_getme_response=invalid_getme_response, getme_error_detail=getme_error_detail)}

    mode = str(getattr(settings, "TG_BOT_MODE", "polling") or "polling").lower()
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


async def info_json(
    request: Request,
    *,
    http_client: Any | None = None,
    settings: Any | None = None,
) -> Dict[str, Any]:
    log_fetch(logger, "获取 TG Bot 状态：读取运行时状态与连通性信息。失败将返回错误提示。")
    snapshot = load_tgbot_info_snapshot(request, settings=settings)
    return await build_tgbot_info_response(snapshot, http_client=http_client)

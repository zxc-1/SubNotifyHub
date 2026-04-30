from __future__ import annotations

from dataclasses import asdict
from typing import Any

from core.exceptions import build_degraded_context
from core.logging import get_biz_logger
from core.metrics import metrics
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_edit_message, tg_edit_message_kb, tg_send_message, tg_send_message_ret
from settings.urls import URLCategory, get_url
from tg_bot.app import message_pending_rule_flow
from tg_bot.app.auth import normalize_allowed_user_ids
from tg_bot.app.command_router import handle_command
from tg_bot.app.dispatch_audit import emit_message_audit_logs, tg_audit_max_len, tg_audit_trim
from tg_bot.app.dispatch_text_enrichment import enrich_message_text
from tg_bot.app.text_router import handle_text
from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.common.context import UpdateContext
from tg_bot.common.parser import parse_incoming_message
from tg_bot.common.session_manager import SESSION_MANAGER
from tg_bot.features.hotlist import ui_pages as hotlist_ui_pages
from tg_bot.storage.tables.pending_rule_input import delete_pending_rule_input as _delete_pending_rule_input
from tg_bot.storage.tables.pending_rule_input import get_pending_rule_input as _get_pending_rule_input

biz = get_biz_logger(__name__)

EXCEPTION_POLICY = (
    "用户拒绝=fail-fast-control-flow",
    "helper live import=degrade-with-log",
    "UI 回刷=best-effort",
    "payload dispatch=fail-fast",
)


def _owner_reason(site: str, reason: str) -> str:
    owner = site.removeprefix("tg_bot.app.dispatch_message.")
    return f"{owner}:{reason}"


def _warn_dispatch_message(
    message: str,
    *,
    site: str,
    reason: str,
    exception_policy: str,
    exc: BaseException | None = None,
    exc_info: Any = False,
    **kwargs: Any,
) -> None:
    if exc is not None and exc_info is False:
        exc_info = True
    owner_reason = _owner_reason(site, reason)
    biz.warn_once(
        message,
        key=f"tg_bot.app.dispatch_message:{owner_reason}",
        site=site,
        reason=owner_reason,
        exception_policy=exception_policy,
        degraded=asdict(
            build_degraded_context(
                source=site,
                reason=owner_reason,
                recovered_by="tg_bot.app.dispatch_message.warn_once",
                impact_scope="tg_message_entry",
            )
        ),
        exc_info=exc_info,
        **kwargs,
    )


def _c115_file_cb_prefix() -> str:
    return str(CBPrefix.C115_FILE)


def _parsed_get(parsed: Any, field: str, default: Any = None) -> Any:
    if isinstance(parsed, dict):
        return parsed.get(field, default)
    return getattr(parsed, field, default)


def _parsed_str_list(parsed: Any, field: str) -> list[str]:
    raw = _parsed_get(parsed, field, [])
    if not isinstance(raw, list):
        return []
    return [str(item).strip() for item in raw if str(item).strip()]


def _legacy_cmd_dict(parsed: Any, *, kind: str) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": kind}
    cmd = _parsed_get(parsed, "cmd")
    if cmd not in (None, ""):
        out["cmd"] = str(cmd)
    args = _parsed_get(parsed, "args", [])
    if isinstance(args, list):
        out["args"] = [str(item) for item in args]
    arg_text = _parsed_get(parsed, "arg_text")
    if arg_text not in (None, ""):
        out["arg_text"] = str(arg_text)
    return out


def _legacy_text_dict(parsed: Any, *, kind: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "text": str(_parsed_get(parsed, "text") or ""),
    }


def _legacy_url_sets_dict(parsed: Any, *, kind: str) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": kind}
    for field in (
        "share_urls",
        "telegra_urls",
        "offline_urls",
        "hdhive_urls",
        "http_other_urls",
    ):
        out[field] = _parsed_str_list(parsed, field)
    http_other_ctx = _parsed_get(parsed, "http_other_ctx", {})
    out["http_other_ctx"] = dict(http_other_ctx) if isinstance(http_other_ctx, dict) else {}
    for field in ("wp_path_id", "tmdb_id", "season"):
        value = _parsed_get(parsed, field)
        if value is not None:
            out[field] = value
    for field in ("hint_text", "hint_text_raw"):
        value = _parsed_get(parsed, field)
        if isinstance(value, str):
            out[field] = value
    return out


def _legacy_share_like_dict(parsed: Any, *, kind: str) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": kind}
    share_url = _parsed_get(parsed, "share_url")
    if share_url not in (None, ""):
        out["share_url"] = str(share_url)
    for field in ("tmdb_id", "season"):
        value = _parsed_get(parsed, field)
        if value is not None:
            out[field] = value
    for field in ("hint_text", "hint_text_raw", "text"):
        value = _parsed_get(parsed, field)
        if isinstance(value, str):
            out[field] = value
    return out


def _parsed_to_legacy_dict(parsed: Any) -> dict[str, Any]:
    if isinstance(parsed, dict):
        return parsed
    to_legacy = getattr(parsed, "to_legacy_dict", None)
    if callable(to_legacy):
        try:
            data = to_legacy()
            if isinstance(data, dict):
                return data
        except Exception as exc:
            _warn_dispatch_message(
                "⚠️ parsed.to_legacy_dict 失败：已降级使用字段级兼容转换。建议检查 parser 返回对象的兼容方法。",
                site="tg_bot.app.dispatch_message._parsed_to_legacy_dict.to_legacy_dict",
                reason="parsed_to_legacy_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            )
    kind = str(_parsed_get(parsed, "kind", "") or "")
    if not kind:
        return {}
    if kind == "cmd":
        return _legacy_cmd_dict(parsed, kind=kind)
    if kind == "text":
        return _legacy_text_dict(parsed, kind=kind)
    if kind == "url_sets":
        return _legacy_url_sets_dict(parsed, kind=kind)
    return _legacy_share_like_dict(parsed, kind=kind)


def _decode_text_bytes(data: bytes) -> str | None:
    payload = data or b""
    for encoding in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return payload.decode(encoding)
        except UnicodeDecodeError:
            continue
        except Exception:
            return None
    return None


async def _download_tg_file_bytes(*, file_id: str, settings: Any) -> bytes | None:
    fid = str(file_id or "").strip()
    if not fid:
        return None
    try:
        from ports.tg_bot_api import tg_call_json

        resp = await tg_call_json("getFile", json_payload={"file_id": fid})
    except Exception:
        biz.warn(
            "⚠️ 获取 Telegram 文件信息失败：无法调用 getFile。"
            "可能原因：网络异常、Token 无效或 Telegram 限流。"
            "影响：本次文件解析无法继续。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            文件ID=fid[:12] + "…" if len(fid) > 12 else fid,
            exc_info=True,
        )
        return None

    file_path = ""
    try:
        if isinstance(resp, dict) and isinstance(resp.get("result"), dict):
            file_path = str((resp.get("result") or {}).get("file_path") or "").strip()
    except Exception:
        file_path = ""

    if not file_path:
        biz.warn(
            "⚠️ 获取 Telegram 文件路径失败：getFile 返回缺少 file_path。"
            "可能原因：Telegram API 异常或文件已过期。"
            "影响：本次文件解析无法继续。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            文件ID=fid[:12] + "…" if len(fid) > 12 else fid,
        )
        return None

    base = str(get_url(URLCategory.TELEGRAM_API) or "https://api.telegram.org").rstrip("/")
    token = str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip()
    if not token:
        biz.warn(
            "⚠️ 无法下载 Telegram 文件：未配置 TG_BOT_TOKEN。"
            "可能原因：环境变量缺失或配置未加载。"
            "影响：本次文件解析无法继续。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return None

    try:
        from core.http import get_http_client

        client = await get_http_client()
        response = await client.get(f"{base}/file/bot{token}/{file_path.lstrip('/')}")
        response.raise_for_status()
        return bytes(response.content or b"")
    except Exception:
        biz.warn(
            "⚠️ 下载 Telegram 文件失败：无法从 Telegram 文件服务器获取内容。"
            "可能原因：网络不可达、代理问题或 Telegram 限流。"
            "影响：本次文件解析无法继续。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            地址=f"{base}/file/bot{token}/{file_path.lstrip('/')}"[:120] + "…",
            exc_info=True,
        )
        return None


def _document_payload(msg: dict[str, Any]) -> tuple[str, str, int] | None:
    document = msg.get("document")
    if not (isinstance(document, dict) and bool(document.get("file_id"))):
        return None
    file_id = str(document.get("file_id") or "").strip()
    file_name = str(document.get("file_name") or "(未命名)")
    try:
        file_size = int(document.get("file_size") or 0)
    except (ValueError, TypeError):
        file_size = 0
    return file_id, file_name, file_size


async def _announce_document_parse_start(*, chat_id: int, file_name: str, file_size: int) -> int:
    message_id = await tg_send_message_ret(chat_id, f"📥 已收到文件：{file_name}\n正在解析内容（预计几秒内）…")
    message_id_i = int(message_id or 0)
    biz.step("📥 收到文件消息：开始下载文件并解析文本内容以识别离线链接。无需操作。", 文件名=file_name, 文件大小=file_size or None)
    if not message_id_i:
        biz.warn(
            "⚠️ 发送解析进度消息失败：无法获取 message_id。"
            "可能原因：Telegram API 失败或限流。"
            "影响：解析仍会继续，但用户可能看不到进度提示。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            文件名=file_name,
        )
    return message_id_i


async def _handle_document_download_failure(*, chat_id: int, message_id: int) -> bool:
    if message_id:
        await tg_edit_message(chat_id, message_id, "⚠️ 文件读取失败：无法从 Telegram 下载文件内容。请稍后重试。")
    return True


async def _handle_document_decode_failure(*, chat_id: int, message_id: int, file_name: str, file_size: int) -> bool:
    if message_id:
        await tg_edit_message(
            chat_id,
            message_id,
            "⚠️ 文件无法按文本解析（可能是压缩包/二进制）。请转成 txt 再发送。",
        )
    biz.warn(
        "⚠️ 文件解码失败：无法按文本解析。"
        "可能原因：文件不是纯文本或编码不受支持。"
        "影响：无法识别离线链接。"
        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
        文件名=file_name,
        文件大小=file_size or None,
    )
    return True


def _merge_document_and_caption(*, decoded: str, text: str) -> str:
    if not text:
        return decoded or ""
    return ((decoded or "") + "\n" + text).strip()


def _extract_offline_urls(parsed: Any) -> list[str]:
    if str(_parsed_get(parsed, "kind", "") or "") != "url_sets":
        return []
    raw_urls = _parsed_get(parsed, "offline_urls")
    if not isinstance(raw_urls, list):
        url_sets = _parsed_get(parsed, "url_sets")
        if isinstance(url_sets, dict):
            raw_urls = url_sets.get("offline_urls")
    if not isinstance(raw_urls, list):
        return []
    return [str(item).strip() for item in raw_urls if str(item).strip()]


def _offline_url_summary(urls: list[str]) -> tuple[int, int, int]:
    magnet_n = sum(1 for url in urls if str(url).lower().startswith("magnet:?"))
    ed2k_n = sum(1 for url in urls if str(url).lower().startswith("ed2k://"))
    other_n = max(0, len(urls) - magnet_n - ed2k_n)
    return magnet_n, ed2k_n, other_n


def _build_offline_confirm_keyboard(*, token: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "✅ 提交", "callback_data": f"{_c115_file_cb_prefix()}submit:{token}"},
                {"text": "❌ 取消", "callback_data": f"{_c115_file_cb_prefix()}cancel:{token}"},
            ]
        ]
    }


def _build_offline_confirm_summary(*, total: int, magnet_n: int, ed2k_n: int, other_n: int) -> str:
    return f"🔍 解析完成：共识别到 {total} 条链接\n• 磁力 magnet：{magnet_n}\n• 电驴 ed2k：{ed2k_n}\n• 其它/不支持：{other_n}\n是否提交离线任务？（将自动去重）"


async def _finalize_document_parse(
    *,
    chat_id: int,
    user_id: int,
    message_id: int,
    file_name: str,
    urls: list[str],
    magnet_n: int,
    ed2k_n: int,
    other_n: int,
) -> bool:
    token = SESSION_MANAGER.create(
        "115file",
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        data={"urls": urls, "total": len(urls)},
        ttl_sec=20 * 60,
        sliding=True,
    )
    keyboard = _build_offline_confirm_keyboard(token=token)
    summary = _build_offline_confirm_summary(
        total=len(urls),
        magnet_n=magnet_n,
        ed2k_n=ed2k_n,
        other_n=other_n,
    )
    if message_id:
        await tg_edit_message_kb(chat_id, message_id, summary, reply_markup=keyboard)
    else:
        await tg_send_message_ret(chat_id, summary, reply_markup=keyboard)
    biz.ok("✅ 文件解析完成：已生成提交确认按钮并更新消息。无需操作。", 文件名=file_name, 总数=len(urls), 磁力数量=magnet_n, 电驴数量=ed2k_n)
    return True


def normalize_message_or_edited_message(update: dict[str, Any]) -> dict[str, Any] | None:
    message = update.get("message")
    if isinstance(message, dict):
        return message
    edited = update.get("edited_message")
    if not isinstance(edited, dict):
        return None
    text = str(edited.get("text") or edited.get("caption") or "").strip()
    return edited if text.startswith("/") else None


async def authorize_message_user(*, chat_id: int, user_id: int, chat_type: str, settings: Any) -> bool:
    if chat_type and chat_type != "private":
        return False
    if not bool(getattr(settings, "TG_BOT_INBOUND_ENABLED", False)):
        return False
    allowed_ids = normalize_allowed_user_ids(getattr(settings, "TG_BOT_ALLOWED_USER_IDS", None))
    if allowed_ids and (user_id in allowed_ids):
        return True
    allow_preview = "(空)" if not allowed_ids else ",".join(str(x) for x in sorted(allowed_ids))
    tip = (
        "🚫 未授权，无法使用机器人入站功能。\n"
        f"你的 TG user_id：{user_id}\n"
        f"当前允许的用户：{allow_preview}\n"
        "请在 UI 管理页 -> Telegram Bot -> 填入 TG_BOT_ALLOWED_USER_IDS 并保存。\n"
        "如需启用/禁用入站，可在 UI 切换 TG_BOT_INBOUND_ENABLED。"
    )
    await tg_send_message(chat_id, tip)
    return False


async def _handle_document_message(*, msg: dict[str, Any], text: str, chat_id: int, user_id: int, settings: Any) -> bool:
    payload = _document_payload(msg)
    if payload is None:
        return False
    file_id, file_name, file_size = payload
    message_id_i = await _announce_document_parse_start(chat_id=chat_id, file_name=file_name, file_size=file_size)
    raw = await _download_tg_file_bytes(file_id=file_id, settings=settings)
    if raw is None:
        return await _handle_document_download_failure(chat_id=chat_id, message_id=message_id_i)
    decoded = _decode_text_bytes(raw)
    if decoded is None:
        return await _handle_document_decode_failure(
            chat_id=chat_id,
            message_id=message_id_i,
            file_name=file_name,
            file_size=file_size,
        )
    merged_text = _merge_document_and_caption(decoded=decoded, text=text)
    parsed = parse_incoming_message(merged_text)
    urls = _extract_offline_urls(parsed)
    magnet_n, ed2k_n, other_n = _offline_url_summary(urls)
    return await _finalize_document_parse(
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id_i,
        file_name=file_name,
        urls=urls,
        magnet_n=magnet_n,
        ed2k_n=ed2k_n,
        other_n=other_n,
    )


def _load_pending_rule_input(*, chat_id: int, user_id: int) -> Any:
    return message_pending_rule_flow.load_pending_rule_input(
        chat_id=chat_id,
        user_id=user_id,
        get_pending_rule_input=_get_pending_rule_input,
        biz=biz,
    )


def _pending_rule_modules() -> tuple[Any, Any, Any, Any, Any]:
    return message_pending_rule_flow.pending_rule_modules()


def _load_pending_rule_modules_or_none() -> tuple[Any, Any, Any, Any, Any] | None:
    return message_pending_rule_flow.load_pending_rule_modules_or_none(
        modules_loader=_pending_rule_modules,
        warn=_warn_dispatch_message,
    )


def _build_pending_rule_context(
    *,
    pending: Any,
    chat_id: int,
    user_id: int,
    chat_type: str,
    text: str,
    hotlist_ui_pages: Any,
    canonical_list_url: Any,
) -> dict[str, Any]:
    return message_pending_rule_flow.build_pending_rule_context(
        pending=pending,
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        text=text,
        hotlist_ui_pages=hotlist_ui_pages,
        canonical_list_url=canonical_list_url,
    )


def _should_render_pending_rule_panel(context: dict[str, Any]) -> bool:
    return message_pending_rule_flow.should_render_pending_rule_panel(context)


def _pending_rule_year_invalid_message() -> str:
    return message_pending_rule_flow.pending_rule_year_invalid_message()


def _pending_rule_missing_subscription_message() -> str:
    return message_pending_rule_flow.pending_rule_missing_subscription_message()


def _delete_pending_rule_input_best_effort(*, chat_id: int, user_id: int) -> None:
    message_pending_rule_flow.delete_pending_rule_input_best_effort(
        chat_id=chat_id,
        user_id=user_id,
        delete_pending_rule_input=_delete_pending_rule_input,
        biz=biz,
    )


async def _render_pending_rule_panel(*, hotlist_ui_pages: Any, context: dict[str, Any], page: str) -> None:
    await message_pending_rule_flow.render_pending_rule_panel(
        hotlist_ui_pages=hotlist_ui_pages,
        context=context,
        page=page,
    )


async def _render_pending_rule_panel_best_effort(*, hotlist_ui_pages: Any, context: dict[str, Any], page: str) -> None:
    await message_pending_rule_flow.render_pending_rule_panel_best_effort(
        hotlist_ui_pages=hotlist_ui_pages,
        context=context,
        page=page,
        warn=_warn_dispatch_message,
    )


def _is_pending_rule_cancel(answer: str) -> bool:
    return message_pending_rule_flow.is_pending_rule_cancel(answer)


def _is_pending_rule_clear(answer: str) -> bool:
    return message_pending_rule_flow.is_pending_rule_clear(answer)


async def _cancel_pending_rule_input(*, hotlist_ui_pages: Any, context: dict[str, Any]) -> bool:
    return await message_pending_rule_flow.cancel_pending_rule_input(
        deps=_pending_rule_flow_deps(hotlist_ui_pages_override=hotlist_ui_pages),
        context=context,
    )


def _load_pending_rule_subscription(*, owner_id: int, list_key: str, get_subscription: Any) -> dict[str, Any] | None:
    return message_pending_rule_flow.load_pending_rule_subscription(
        owner_id=owner_id,
        list_key=list_key,
        get_subscription=get_subscription,
    )


def _load_pending_rule_rules(*, subscription: dict[str, Any], read_auto_rules: Any) -> dict[str, Any]:
    return message_pending_rule_flow.load_pending_rule_rules(
        subscription=subscription,
        read_auto_rules=read_auto_rules,
    )


def _append_pending_rule_list(rules: dict[str, Any], *, key: str, items: list[str]) -> None:
    message_pending_rule_flow.append_pending_rule_list(rules, key=key, items=items)


def _parse_pending_rule_year_range(value: str) -> tuple[int | None, int | None] | None:
    return message_pending_rule_flow.parse_pending_rule_year_range(value)


def _apply_pending_rule_year_answer(*, rules: dict[str, Any], answer: str) -> tuple[bool, str]:
    return message_pending_rule_flow.apply_pending_rule_year_answer(rules=rules, answer=answer)


def _apply_pending_rule_answer(*, rules: dict[str, Any], field: str, answer: str, normalize_keywords: Any) -> tuple[bool, str, str | None]:
    return message_pending_rule_flow.apply_pending_rule_answer(
        rules=rules,
        field=field,
        answer=answer,
        normalize_keywords=normalize_keywords,
    )


async def _complete_pending_rule_update(*, hotlist_ui_pages: Any, context: dict[str, Any], page: str) -> bool:
    return await message_pending_rule_flow.complete_pending_rule_update(
        deps=_pending_rule_flow_deps(hotlist_ui_pages_override=hotlist_ui_pages),
        context=context,
        page=page,
    )


async def _handle_pending_rule_missing_subscription(*, chat_id: int, user_id: int) -> bool:
    return await message_pending_rule_flow.handle_pending_rule_missing_subscription(
        deps=_pending_rule_flow_deps(),
        chat_id=chat_id,
        user_id=user_id,
    )


async def _handle_pending_rule_failure(*, chat_id: int, user_id: int) -> bool:
    return await message_pending_rule_flow.handle_pending_rule_failure(
        deps=_pending_rule_flow_deps(),
        chat_id=chat_id,
        user_id=user_id,
    )


def _pending_rule_flow_deps(*, hotlist_ui_pages_override: Any | None = None) -> message_pending_rule_flow.PendingRuleFlowDeps:
    return message_pending_rule_flow.PendingRuleFlowDeps(
        load_pending_rule_input=_load_pending_rule_input,
        delete_pending_rule_input_best_effort=_delete_pending_rule_input_best_effort,
        pending_rule_modules=_pending_rule_modules,
        tg_send_message=tg_send_message,
        hotlist_ui_pages=hotlist_ui_pages_override or hotlist_ui_pages,
        warn=_warn_dispatch_message,
    )


async def _handle_pending_rule_input(*, text: str, chat_id: int, user_id: int, chat_type: str) -> bool:
    return await message_pending_rule_flow.handle_pending_rule_input(
        text=text,
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        deps=_pending_rule_flow_deps(),
    )


async def dispatch_message_payload(*, msg: dict[str, Any], text: str, chat_id: int, user_id: int, chat_type: str, update_id: str) -> None:
    parsed = parse_incoming_message(text)
    kind = _parsed_get(parsed, "kind")
    max_len = tg_audit_max_len()
    if kind == "cmd":
        cmd = str(_parsed_get(parsed, "cmd") or "").strip().lstrip("/").lower()
        args = _parsed_str_list(parsed, "args")
        arg_text = str(_parsed_get(parsed, "arg_text") or "")
        try:
            biz.step("命令路由：开始解析 / 命令并匹配处理器。无需操作。", cmd=cmd, args_count=len(args))
        except Exception:
            biz.warn_once(
                "⚠️ 已忽略异常并继续执行：命令路由步骤日志失败，已降级继续（不影响主流程）。建议：如频繁出现请检查命令审计字段组装逻辑。",
                key="ignored:command_route_step",
                site="command_route_step",
                exc_info=True,
            )
        try:
            biz.ok(
                "➡️ TG 命令输入：已收到命令并开始处理。无需操作。",
                stage="tg_audit",
                update_id=update_id or None,
                chat_id=chat_id,
                user_id=user_id,
                cmd=cmd,
                arg_text=tg_audit_trim(arg_text, max_len),
                raw=tg_audit_trim(text, max_len),
            )
        except Exception:
            biz.warn_once(
                "⚠️ 已忽略异常并继续执行：命令审计日志输出失败，已降级继续（不影响主流程）。建议：如频繁出现请检查命令审计字段组装逻辑。",
                key="ignored:command_audit_log",
                site="command_audit_log",
                exc_info=True,
            )
        try:
            metrics.inc("tg_command_total", labels={"cmd": cmd})
        except (ValueError, TypeError, AttributeError) as exc:
            biz.warn_once("⚠️ 记录命令指标失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
        await handle_command(
            chat_id=chat_id,
            user_id=user_id,
            chat_type=chat_type,
            cmd=cmd,
            args=args,
            arg_text=arg_text,
        )
        return

    try:
        biz.step("文本路由：根据解析类型分发到对应文本处理器。无需操作。", text_kind=str(kind or "unknown"))
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：文本路由步骤日志失败，已降级继续（不影响主流程）。建议：如频繁出现请检查文本路由审计字段组装逻辑。",
            key="ignored:text_route_step",
            site="text_route_step",
            exc_info=True,
        )
    try:
        biz.ok(
            "➡️ TG 文本输入：已收到文本并开始解析处理。无需操作。",
            stage="tg_audit",
            update_id=update_id or None,
            chat_id=chat_id,
            user_id=user_id,
            text_kind=str(kind or "unknown"),
            raw=tg_audit_trim(text, max_len),
        )
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：文本审计日志输出失败，已降级继续（不影响主流程）。建议：如频繁出现请检查文本审计字段组装逻辑。",
            key="ignored:text_audit_log",
            site="text_audit_log",
            exc_info=True,
        )
    await handle_text(
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        parsed=_parsed_to_legacy_dict(parsed),
    )


async def process_message_update(*, update: dict[str, Any], ctx: UpdateContext) -> None:
    try:
        biz.step("Telegram 消息：开始解析 message/edited_message 并分发到命令/文本/附件处理。无需操作。", tg_update_id=ctx.update_id or None)
    except (RuntimeError, ValueError) as exc:
        biz.warn_once(
            f"⚠️ 非关键异常已忽略：记录消息步骤失败（已忽略） - 原因={type(exc).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
    try:
        metrics.inc("tg_updates_total", labels={"type": "message"})
    except (ValueError, TypeError, AttributeError) as exc:
        biz.warn_once("⚠️ 记录消息指标失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)

    msg = normalize_message_or_edited_message(update)
    if msg is None:
        return

    chat = msg.get("chat") or {}
    chat_id = chat.get("id")
    if chat_id in (None, ""):
        return
    chat_id = int(chat_id)
    user = msg.get("from") or {}
    user_id = int(user.get("id") or 0)
    chat_type = str((chat.get("type") or "")).lower()

    text = str(msg.get("text") or msg.get("caption") or "").strip()
    text = enrich_message_text(msg=msg, text=text)

    try:
        emit_message_audit_logs(msg=msg, text=text, chat_id=chat_id, user_id=user_id, chat_type=chat_type, update_id=str(ctx.update_id or ""))
    except Exception as exc:
        _warn_dispatch_message(
            "⚠️ 已忽略异常并继续执行：message 审计日志输出失败，已降级继续（不影响主流程）。建议：如频繁出现请检查消息审计字段组装逻辑。",
            site="tg_bot.app.dispatch_message.process_message_update.emit_message_audit_logs",
            reason="message_audit_failed",
            exception_policy="best-effort",
            exc=exc,
        )

    document = msg.get("document")
    has_doc = isinstance(document, dict) and bool(document.get("file_id"))
    if (not text) and (not has_doc):
        return

    settings = ctx.settings if getattr(ctx, "settings", None) is not None else get_settings()
    if not await authorize_message_user(chat_id=chat_id, user_id=user_id, chat_type=chat_type, settings=settings):
        return

    if await _handle_document_message(msg=msg, text=text, chat_id=chat_id, user_id=user_id, settings=settings):
        return
    if await _handle_pending_rule_input(text=text, chat_id=chat_id, user_id=user_id, chat_type=chat_type):
        return
    await dispatch_message_payload(msg=msg, text=text, chat_id=chat_id, user_id=user_id, chat_type=chat_type, update_id=str(ctx.update_id or ""))


__all__ = [
    "authorize_message_user",
    "dispatch_message_payload",
    "normalize_message_or_edited_message",
    "process_message_update",
]

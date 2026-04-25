from __future__ import annotations

import re
from importlib import import_module
from typing import TYPE_CHECKING, Any

from core.logging import get_biz_logger
from core.metrics import metrics
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_edit_message, tg_edit_message_kb, tg_send_message, tg_send_message_ret
from settings.urls import URLCategory, get_url

if TYPE_CHECKING:
    from ..common.context import UpdateContext

biz = get_biz_logger(__name__)


def _command_router_module():
    return import_module("tg_bot.app.command_router")


def _text_router_module():
    return import_module("tg_bot.app.text_router")


def _auth_module():
    return import_module("tg_bot.app.auth")


def _dispatch_audit_module():
    return import_module("tg_bot.app.dispatch_audit")


def _dispatch_text_enrichment_module():
    return import_module("tg_bot.app.dispatch_text_enrichment")


def _parser_module():
    return import_module("tg_bot.common.parser")


def _session_manager_module():
    return import_module("tg_bot.common.session_manager")


def _pending_rule_input_module():
    return import_module("tg_bot.storage.tables.pending_rule_input")


def _hotlist_ui_pages_module():
    return import_module("tg_bot.features.hotlist.ui_pages")


def _normalize_allowed_user_ids(*args, **kwargs):
    return _auth_module()._normalize_allowed_user_ids(*args, **kwargs)


def _emit_message_audit_logs(*args, **kwargs):
    return _dispatch_audit_module().emit_message_audit_logs(*args, **kwargs)


def _tg_audit_max_len():
    return _dispatch_audit_module().tg_audit_max_len()


def _tg_audit_trim(*args, **kwargs):
    return _dispatch_audit_module().tg_audit_trim(*args, **kwargs)


def _enrich_message_text(*args, **kwargs):
    return _dispatch_text_enrichment_module().enrich_message_text(*args, **kwargs)


def _parse_incoming_text(*args, **kwargs):
    return _parser_module().parse_incoming_text(*args, **kwargs)


def _module_override(name: str, default: Any) -> Any:
    override = globals().get(name, default)
    return default if override is default else override


def _parse_incoming_message(*args, **kwargs):
    override = _module_override("parse_incoming_text", _parse_incoming_text)
    if callable(override) and override is not _parse_incoming_text:
        return override(*args, **kwargs)
    parser_module = _parser_module()
    fn = getattr(parser_module, "parse_incoming_message", None)
    if callable(fn):
        return fn(*args, **kwargs)
    return _parse_incoming_text(*args, **kwargs)


def _get_pending_rule_input(*args, **kwargs):
    return _pending_rule_input_module().get_pending_rule_input(*args, **kwargs)


def _delete_pending_rule_input(*args, **kwargs):
    return _pending_rule_input_module().delete_pending_rule_input(*args, **kwargs)


emit_message_audit_logs = _emit_message_audit_logs
tg_audit_max_len = _tg_audit_max_len
tg_audit_trim = _tg_audit_trim
enrich_message_text = _enrich_message_text
parse_incoming_text = _parse_incoming_text
parse_incoming_message = _parse_incoming_message


class _SessionManagerProxy:
    def __getattr__(self, name: str):
        return getattr(_session_manager_module().SESSION_MANAGER, name)


SESSION_MANAGER = _SessionManagerProxy()


def _session_manager():
    sentinel = object()
    override = globals().get("SESSION_MANAGER", sentinel)
    if override is not sentinel:
        return override
    return _session_manager_module().SESSION_MANAGER


def _c115_file_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.C115_FILE)


def _parsed_get(parsed: Any, field: str, default: Any = None) -> Any:
    if isinstance(parsed, dict):
        return parsed.get(field, default)
    return getattr(parsed, field, default)


def _parsed_str_list(parsed: Any, field: str) -> list[str]:
    raw = _parsed_get(parsed, field, [])
    if not isinstance(raw, list):
        return []
    return [str(item).strip() for item in raw if str(item).strip()]


def _parsed_to_legacy_dict(parsed: Any) -> dict[str, Any]:
    if isinstance(parsed, dict):
        return parsed
    to_legacy = getattr(parsed, "to_legacy_dict", None)
    if callable(to_legacy):
        try:
            data = to_legacy()
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    kind = str(_parsed_get(parsed, "kind", "") or "")
    if not kind:
        return {}

    out: dict[str, Any] = {"kind": kind}
    if kind == "cmd":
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
    if kind == "text":
        out["text"] = str(_parsed_get(parsed, "text") or "")
        return out
    if kind == "url_sets":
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


def normalize_message_or_edited_message(update: dict) -> dict | None:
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
    allowed_ids = _normalize_allowed_user_ids(getattr(settings, "TG_BOT_ALLOWED_USER_IDS", None))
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


async def _handle_document_message(*, msg: dict, text: str, chat_id: int, user_id: int, settings: Any) -> bool:
    document = msg.get("document") if isinstance(msg, dict) else None
    if not (isinstance(document, dict) and bool(document.get("file_id"))):
        return False

    file_id = str(document.get("file_id") or "").strip()
    file_name = str(document.get("file_name") or "(未命名)")
    try:
        file_size = int(document.get("file_size") or 0)
    except (ValueError, TypeError):
        file_size = 0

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

    raw = await _download_tg_file_bytes(file_id=file_id, settings=settings)
    if raw is None:
        if message_id_i:
            await tg_edit_message(chat_id, message_id_i, "⚠️ 文件读取失败：无法从 Telegram 下载文件内容。请稍后重试。")
        return True

    decoded = _decode_text_bytes(raw)
    if decoded is None:
        if message_id_i:
            await tg_edit_message(
                chat_id,
                message_id_i,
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

    merged_text = decoded or ""
    if text:
        merged_text = (merged_text + "\n" + text).strip()

    parsed = parse_incoming_message(merged_text)
    urls: list[str] = []
    if str(_parsed_get(parsed, "kind", "") or "") == "url_sets":
        raw_urls = _parsed_get(parsed, "offline_urls")
        if not isinstance(raw_urls, list):
            url_sets = _parsed_get(parsed, "url_sets")
            if isinstance(url_sets, dict):
                raw_urls = url_sets.get("offline_urls")
        if isinstance(raw_urls, list):
            urls = [str(item).strip() for item in raw_urls if str(item).strip()]

    magnet_n = sum(1 for url in urls if str(url).lower().startswith("magnet:?"))
    ed2k_n = sum(1 for url in urls if str(url).lower().startswith("ed2k://"))
    other_n = max(0, len(urls) - magnet_n - ed2k_n)

    token = _session_manager().create(
        "115file",
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id_i,
        data={"urls": urls, "total": len(urls)},
        ttl_sec=20 * 60,
        sliding=True,
    )
    keyboard = {
        "inline_keyboard": [
            [
                {"text": "✅ 提交", "callback_data": f"{_c115_file_cb_prefix()}submit:{token}"},
                {"text": "❌ 取消", "callback_data": f"{_c115_file_cb_prefix()}cancel:{token}"},
            ]
        ]
    }
    summary = (
        f"🔍 解析完成：共识别到 {len(urls)} 条链接\n"
        f"• 磁力 magnet：{magnet_n}\n"
        f"• 电驴 ed2k：{ed2k_n}\n"
        f"• 其它/不支持：{other_n}\n"
        "是否提交离线任务？（将自动去重）"
    )
    if message_id_i:
        await tg_edit_message_kb(chat_id, message_id_i, summary, reply_markup=keyboard)
    else:
        await tg_send_message_ret(chat_id, summary, reply_markup=keyboard)
    biz.ok("✅ 文件解析完成：已生成提交确认按钮并更新消息。无需操作。", 文件名=file_name, 总数=len(urls), 磁力数量=magnet_n, 电驴数量=ed2k_n)
    return True


async def _handle_pending_rule_input(*, text: str, chat_id: int, user_id: int, chat_type: str) -> bool:
    try:
        pending = _get_pending_rule_input(chat_id=chat_id, user_id=user_id)
    except (ImportError, KeyError, TypeError, OSError) as exc:
        biz.warn_once("⚠️ 获取待处理规则输入失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
        pending = None

    if not pending:
        return False

    try:
        from douban_hotlist.rules import normalize_keywords, read_auto_rules
        from douban_hotlist.store import get_subscription, patch_subscription_filters
        from douban_hotlist.utils import canonical_list_url

        hotlist_ui_pages = _hotlist_ui_pages_module()

        owner_id = int(pending.get("owner_chat_id") or hotlist_ui_pages._owner_chat_id(chat_id))
        list_key = str(pending.get("list_key") or "").strip()
        list_url = str(pending.get("list_url") or "").strip() or canonical_list_url(list_key)
        chat_type2 = str(pending.get("chat_type") or chat_type)
        message_id2 = int(pending.get("message_id") or 0)
        token2 = str(pending.get("panel_token") or "").strip()
        field = str(pending.get("field") or "").strip().lower()
        ans = str(text or "").strip()

        if ans.lower() in ("取消", "cancel", "c", "x"):
            _delete_pending_rule_input(chat_id=chat_id, user_id=user_id)
            await tg_send_message(chat_id, "已取消输入")
            if message_id2 and token2 and list_key:
                await hotlist_ui_pages._render_rules_panel_in_message(
                    chat_id=chat_id,
                    user_id=user_id,
                    chat_type=chat_type2,
                    list_key=list_key,
                    list_url=list_url,
                    message_id=message_id2,
                    token=token2,
                    back_token=None,
                    page="main",
                )
            return True

        sub = get_subscription(chat_id=owner_id, list_key=list_key)
        filters = (sub or {}).get("filters") if isinstance(sub, dict) else {}
        if not isinstance(filters, dict):
            filters = {}
        rules = read_auto_rules(filters) or {}

        def _append_list(key: str, items: list[str]) -> None:
            cur = [str(x).strip() for x in (rules.get(key) or []) if str(x).strip()]
            seen = {x.lower() for x in cur}
            for item in items:
                value = str(item).strip()
                if (not value) or (value.lower() in seen):
                    continue
                cur.append(value)
                seen.add(value.lower())
            if cur:
                rules[key] = cur
            else:
                rules.pop(key, None)

        def _parse_year_range(value: str) -> tuple[int | None, int | None]:
            raw = str(value or "").strip()
            if not raw or raw.lower() in ("不限", "all", "any", "*", "none", "no"):
                return None, None
            raw = raw.replace("—", "-").replace("–", "-").replace("~", "-")
            if raw.startswith((">=", "≥")):
                try:
                    return int(re.sub(r"\D+", "", raw)), None
                except (ValueError, TypeError) as exc:
                    biz.warn_once("⚠️ 解析年份范围失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
                    return None, None
            if raw.startswith(("<=", "≤")):
                try:
                    return None, int(re.sub(r"\D+", "", raw))
                except (ValueError, TypeError) as exc:
                    biz.warn_once("⚠️ 解析年份范围失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
                    return None, None
            if "-" in raw:
                left, right = raw.split("-", 1)
                left = re.sub(r"\D+", "", left)
                right = re.sub(r"\D+", "", right)
                return (int(left) if left else None, int(right) if right else None)
            try:
                year = int(re.sub(r"\D+", "", raw))
                return year, None
            except (ValueError, TypeError) as exc:
                biz.warn_once("⚠️ 解析单个年份失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
                return None, None

        page = "main"
        if field == "year_range":
            page = "year"
            year_min, year_max = _parse_year_range(ans)
            if year_min is None and year_max is None:
                rules.pop("year_min", None)
                rules.pop("year_max", None)
            else:
                if year_min is not None:
                    rules["year_min"] = int(year_min)
                else:
                    rules.pop("year_min", None)
                if year_max is not None:
                    rules["year_max"] = int(year_max)
                else:
                    rules.pop("year_max", None)
        elif field in ("kw_white", "kw_black", "tag_white", "tag_black"):
            page = "kw" if field.startswith("kw_") else "tag"
            if ans.lower() in ("清空", "clear", "reset"):
                rules.pop(field, None)
            else:
                _append_list(field, normalize_keywords(ans))

        patch_subscription_filters(chat_id=owner_id, list_key=list_key, patch={"auto_rules": rules})
        _delete_pending_rule_input(chat_id=chat_id, user_id=user_id)
        await tg_send_message(chat_id, "✅ 已更新规则")
        if message_id2 and token2 and list_key:
            await hotlist_ui_pages._render_rules_panel_in_message(
                chat_id=chat_id,
                user_id=user_id,
                chat_type=chat_type2,
                list_key=list_key,
                list_url=list_url,
                message_id=message_id2,
                token=token2,
                back_token=None,
                page=page,
            )
        return True
    except Exception as exc:
        biz.warn_once("⚠️ 应用待处理榜单规则输入失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)
        try:
            _delete_pending_rule_input(chat_id=chat_id, user_id=user_id)
        except (RuntimeError, ValueError) as inner_exc:
            biz.warn_once(
                f"⚠️ 非关键异常已忽略：删除待处理规则输入失败（已忽略） - "
                f"聊天ID={chat_id}, user_id={user_id}, 原因={type(inner_exc).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
        await tg_send_message(chat_id, "⚠️ 处理失败：请重试（或用 /hotlist_rule 命令设置）")
        return True


async def dispatch_message_payload(*, msg: dict, text: str, chat_id: int, user_id: int, chat_type: str, update_id: str) -> None:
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
        await _command_router_module().handle_command(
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
    await _text_router_module().handle_text(
        chat_id=chat_id,
        user_id=user_id,
        chat_type=chat_type,
        parsed=_parsed_to_legacy_dict(parsed),
    )


async def process_message_update(*, update: dict, ctx: UpdateContext) -> None:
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
    if not isinstance(msg, dict):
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
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：message 审计日志输出失败，已降级继续（不影响主流程）。建议：如频繁出现请检查消息审计字段组装逻辑。",
            key="ignored:emit_message_audit_logs",
            site="emit_message_audit_logs",
            exc_info=True,
        )

    document = msg.get("document") if isinstance(msg, dict) else None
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

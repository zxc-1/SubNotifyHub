"""Account feature: command/view handlers."""

from __future__ import annotations

import re
import time
from datetime import datetime
from importlib import import_module
from types import ModuleType
from typing import Any, Optional

from application.usecases.subscription_entrypoints import get_native_subscription_backend, library_actor, native_selected, native_status
from domain.media_workflows.errors import MediaWorkflowError

__all__ = ["send_account_panel", "send_mediahelp_detail", "send_cloud115_detail"]

_SIZE_UNITS = {
    "b": 1,
    "kb": 1000,
    "k": 1000,
    "mb": 1000**2,
    "m": 1000**2,
    "gb": 1000**3,
    "g": 1000**3,
    "tb": 1000**4,
    "t": 1000**4,
    "pb": 1000**5,
    "p": 1000**5,
    "kib": 1024,
    "mib": 1024**2,
    "gib": 1024**3,
    "tib": 1024**4,
    "pib": 1024**5,
}


def _logging_module() -> ModuleType:
    return import_module("core.logging")


def _http_client_module() -> ModuleType:
    return import_module("forward_bridge.http_client")


def _cloud115_client_module() -> ModuleType:
    return import_module("integrations.cloud115.client")


def _settings_provider_module() -> ModuleType:
    return import_module("ports.settings_provider")


def _tg_bot_api_module() -> ModuleType:
    return import_module("ports.tg_bot_api")


def _prefixes_module() -> ModuleType:
    return import_module("tg_bot.callbacks.prefixes")


def _biz():
    return _logging_module().get_biz_logger(__name__)


def _acc_cb_prefix() -> str:
    return str(_prefixes_module().CBPrefix.ACC)


def _menu_cb_prefix() -> str:
    return str(_prefixes_module().CBPrefix.MENU)


def _kb_account(*, native: bool = False) -> dict[str, Any]:
    acc_prefix = _acc_cb_prefix()
    menu_prefix = _menu_cb_prefix()
    keyboard = {
        "inline_keyboard": [
            [
                {"text": "🧩 原生订阅状态" if native else "🧩 MediaHelp 详情", "callback_data": f"{acc_prefix}mh"},
                {"text": "📥 115 详情", "callback_data": f"{acc_prefix}115"},
            ],
            [
                {"text": "🔄 刷新", "callback_data": f"{acc_prefix}refresh"},
                {"text": "🏠 主菜单", "callback_data": f"{menu_prefix}go:main"},
            ],
        ]
    }
    if native:
        keyboard["inline_keyboard"].insert(1, [{"text": "📁 订阅默认目录", "callback_data": f"{menu_prefix}subdir:start:account"}])
    return keyboard


def _kb_back() -> dict[str, Any]:
    acc_prefix = _acc_cb_prefix()
    menu_prefix = _menu_cb_prefix()
    return {
        "inline_keyboard": [
            [
                {"text": "⬅️ 返回", "callback_data": f"{acc_prefix}back"},
                {"text": "🏠 主菜单", "callback_data": f"{menu_prefix}go:main"},
            ]
        ]
    }


def _fmt_ts(ts: float) -> str:
    try:
        if not ts:
            return ""
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError, OSError) as e:
        _biz().detail(
            "ℹ️ 时间戳格式化失败：无法将时间戳转换为可读日期格式。"
            "可能原因：时间戳值无效、超出范围或系统时间设置异常。"
            "影响：该时间将显示为空字符串，不影响其他数据显示",
            input=ts,
            reason=type(e).__name__,
        )
        return ""


def _parse_size_to_bytes(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        if re.fullmatch(r"\d+(\.\d+)?", s):
            try:
                return float(s)
            except (ValueError, TypeError) as e:
                _biz().detail(
                    "ℹ️ 数字转换失败：无法将输入字符串转换为浮点数。可能原因：输入包含非数字字符或格式不符合预期。影响：该值将被忽略，不影响其他数据处理",
                    input=s,
                    reason=type(e).__name__,
                )
                return None
        m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]{1,4})\s*$", s)
        if not m:
            return None
        num = float(m.group(1))
        unit = m.group(2).lower()
        unit = unit.replace("ib", "iB").lower()
        mul = _SIZE_UNITS.get(unit)
        if mul is None:
            unit2 = unit.replace("i", "")
            mul = _SIZE_UNITS.get(unit2)
        if mul is None:
            return None
        return num * float(mul)
    return None


def _fmt_bytes(n: Optional[float]) -> str:
    if n is None:
        return "-"
    units = [("PiB", 1024**5), ("TiB", 1024**4), ("GiB", 1024**3), ("MiB", 1024**2), ("KiB", 1024), ("B", 1)]
    x = float(n)
    for name, mul in units:
        if x >= mul and mul > 0:
            v = x / mul
            if v >= 100:
                return f"{v:.0f} {name}"
            if v >= 10:
                return f"{v:.1f} {name}"
            return f"{v:.2f} {name}"
    return f"{x:.0f} B"


def _deep_pick(obj: Any, keys: list[str], *, max_depth: int = 4) -> Optional[Any]:
    lk = [k.lower() for k in keys]

    def walk(o: Any, depth: int) -> Optional[Any]:
        if depth > max_depth:
            return None
        if isinstance(o, dict):
            for k, v in o.items():
                if str(k).lower() in lk:
                    return v
            for v in o.values():
                r = walk(v, depth + 1)
                if r is not None:
                    return r
        elif isinstance(o, list):
            for it in o:
                r = walk(it, depth + 1)
                if r is not None:
                    return r
        return None

    return walk(obj, 0)


def _extract_used_total(resp: Any, *, used_keys: list[str], total_keys: list[str]) -> tuple[Optional[float], Optional[float]]:
    used_raw = _deep_pick(resp, used_keys)
    total_raw = _deep_pick(resp, total_keys)
    used = _parse_size_to_bytes(used_raw)
    total = _parse_size_to_bytes(total_raw)
    return used, total


def _fmt_used_total(used: Optional[float], total: Optional[float]) -> str:
    if used is None or total is None or total <= 0:
        return f"{_fmt_bytes(used)}/{_fmt_bytes(total)}"
    pct = used / total * 100.0
    return f"{_fmt_bytes(used)}/{_fmt_bytes(total)} ({pct:.2f}%)"


def _deep_pick_package(obj: Any) -> Any:
    if isinstance(obj, dict):
        if "package" in obj and isinstance(obj.get("package"), dict):
            return obj.get("package")
        for value in obj.values():
            got = _deep_pick_package(value)
            if got is not None:
                return got
    return None


def _quota_package_payload(resp: Any) -> Any:
    pkg = None
    if isinstance(resp, dict):
        pkg = resp.get("package")
        if pkg is None and isinstance(resp.get("data"), dict):
            pkg = (resp.get("data") or {}).get("package")
    return pkg if isinstance(pkg, dict) else _deep_pick_package(resp)


def _quota_int(info: dict[str, Any], field: str, *, default: int, label: str, impact: str) -> int:
    try:
        return int(info.get(field) or default)
    except (ValueError, TypeError) as e:
        _biz().detail(
            f"ℹ️ {label}解析失败：无法将 {field} 字段转换为整数。可能原因：API 返回的数据格式异常或字段值为空。影响：{impact}",
            input=info.get(field),
            reason=type(e).__name__,
        )
        return default


def _quota_row(info: Any) -> dict[str, Any] | None:
    if not isinstance(info, dict):
        return None
    count = _quota_int(info, "count", default=0, label="配额总数", impact="该配额包将使用默认值 0，不影响其他配额包的显示")
    used = _quota_int(info, "used", default=0, label="配额已用", impact="该配额包将使用默认值 0，不影响其他配额包的显示")
    surplus = _quota_int(
        info,
        "surplus",
        default=max(0, count - used),
        label="配额剩余",
        impact="将使用计算值（总数-已用）作为剩余配额",
    )
    if count <= 0 and used <= 0 and surplus <= 0:
        return None
    return {"name": str(info.get("name") or "").strip(), "count": count, "used": used, "surplus": surplus}


def _quota_rank(row: dict[str, Any]) -> tuple[int, int, int]:
    name = str(row.get("name") or "").lower()
    vip = 0 if ("vip" in name or "会员" in name) else 1
    return (vip, -int(row.get("count") or 0), -int(row.get("surplus") or 0))


def _fmt_quota_packages(resp: Any) -> str:
    try:
        pkg = _quota_package_payload(resp)
        if not isinstance(pkg, dict) or not pkg:
            return "（暂无数据）"

        rows: list[dict[str, Any]] = []
        for _, info in pkg.items():
            row = _quota_row(info)
            if row is not None:
                rows.append(row)

        if not rows:
            return "（暂无数据）"

        rows.sort(key=_quota_rank)
        r = rows[0]
        return f"总量 {r['count']}，已用 {r['used']}，剩余 {r['surplus']}"
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        _biz().warn_once(
            "⚠️ 非关键异常已忽略：⚠️ 获取 115 账号配额信息失败：API 返回格式异常（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            原因=type(e).__name__,
        )
        return "（获取失败）"


async def _check_cloud115_login(cookie: str) -> tuple[bool, str, Optional[int]]:
    if not (cookie or "").strip():
        return False, "未配置 cookie", None
    client = None
    try:
        client = _cloud115_client_module().Cloud115Client(cookie)
        items = await client.get_downpath(force_refresh=True)
        n = len(items) if isinstance(items, list) else None
        return True, "OK", n
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:120]}", None
    finally:
        if client is not None:
            try:
                await client.close()
            except (RuntimeError, OSError) as e:
                _biz().detail(
                    "ℹ️ Cloud115 客户端关闭失败：无法正常关闭 HTTP 连接。可能原因：网络连接已断开或客户端状态异常。影响：可能产生资源泄漏警告，但不影响功能",
                    reason=type(e).__name__,
                )


async def _native_account_text(user_id: int) -> str:
    status = native_status()
    if not status["ready"]:
        return f"🧩 原生订阅\n- 状态：{status['reason']}"
    try:
        backend = get_native_subscription_backend()
        capabilities = await backend.capabilities()
    except MediaWorkflowError as exc:
        return f"🧩 原生订阅\n- 状态：{exc.code}"
    binding = next((entry for entry in capabilities.get("target_bindings", []) if entry["state"] == "verified"), None)
    if not binding:
        return "🧩 原生订阅\n- 状态：可用\n- 115：请在本地配置 115 Cookie 并验证账号绑定（CREDENTIAL_UNAVAILABLE）"
    try:
        target = await backend.directory_defaults(library_actor("tg", str(user_id)))
    except MediaWorkflowError as exc:
        directory = f"暂不可用（{exc.code}）"
    else:
        directory = "根目录" if target["root_id"] == "0" else str(target["root_id"])
    return f"🧩 原生订阅\n- 状态：可用\n- 115：已绑定 {binding.get('account_hint') or binding['binding_id']}\n- 订阅默认目录：{directory}"


async def _send_native_account(chat_id: int, user_id: int, edit_message_id: int | None, *, detail: bool = False) -> None:
    api = _tg_bot_api_module()
    text = await _native_account_text(user_id)
    keyboard = _kb_back() if detail else _kb_account(native=True)
    if edit_message_id:
        await api.tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=keyboard)
    else:
        await api.tg_send_message(chat_id, text, reply_markup=keyboard)


async def send_account_panel(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    s = _settings_provider_module().get_settings()
    if native_selected(s):
        await _send_native_account(chat_id, user_id, edit_message_id)
        return
    http_client_module = _http_client_module()
    tg_bot_api_module = _tg_bot_api_module()

    configured = bool(str(getattr(s, "MEDIAHELP_TOKEN", "") or "").strip())
    have = False
    try:
        have = bool(http_client_module.have_token())
    except Exception:
        _biz().detail(
            "ℹ️ 检查 MediaHelp 令牌失败：无法验证 MediaHelp 登录状态。可能原因：网络连接异常或 MediaHelp 服务不可用。影响：将显示未登录状态，不影响其他功能",
            exc_info=True,
        )

    mh_line = "❌ 未登录（未配置）"
    if have:
        tok_time = float(getattr(http_client_module, "MEDIAHELP_TOKEN_TIME", 0.0) or 0.0)
        mh_line = f"✅ 已登录（最近更新：{_fmt_ts(tok_time) or 'unknown'}）"
    elif configured:
        mh_line = "⚠️ 已配置但当前未处于登录态（可能已过期/需重登）"

    cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
    c115_line = "❌ 未登录（未配置）"
    if cookie:
        ok, reason, _ = await _check_cloud115_login(cookie)
        if ok:
            dir_mode = str(getattr(s, "CLOUD115_DIR_MODE", "default") or "default").strip()
            wp = str(getattr(s, "CLOUD115_TARGET_WP_PATH_ID", "") or "").strip()
            wp_name = str(getattr(s, "CLOUD115_TARGET_WP_PATH_NAME", "") or "").strip()
            if dir_mode == "custom" and wp:
                dir_label = f"{wp_name} (cid={wp})" if wp_name else f"cid={wp}"
            else:
                dir_label = "115 默认目录"
            c115_line = f"✅ 已登录（离线目录：{dir_label}）"
        else:
            c115_line = f"⚠️ cookie 可能失效（{reason}）"

    text = f"🧾 账号信息\n- MediaHelp：{mh_line}\n- 115：{c115_line}\n\n提示：点下面按钮查看详情 / 刷新状态。"
    kb = _kb_account()
    if edit_message_id:
        await tg_bot_api_module.tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_bot_api_module.tg_send_message(chat_id, text, reply_markup=kb)


async def send_mediahelp_detail(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    s = _settings_provider_module().get_settings()
    if native_selected(s):
        await _send_native_account(chat_id, user_id, edit_message_id, detail=True)
        return
    http_client_module = _http_client_module()
    tg_bot_api_module = _tg_bot_api_module()

    base = str(getattr(s, "MEDIAHELP_BASE", "") or "").strip()
    configured = bool(str(getattr(s, "MEDIAHELP_TOKEN", "") or "").strip())
    have = bool(http_client_module.have_token())

    ttl = int(getattr(s, "FORWARD_BRIDGE_TOKEN_TTL", 29 * 86400) or 29 * 86400)
    tok_time = float(getattr(http_client_module, "MEDIAHELP_TOKEN_TIME", 0.0) or 0.0)
    age = int(time.time() - tok_time) if tok_time else None

    auto_relogin = bool(getattr(http_client_module, "MEDIAHELP_LOGIN_USERNAME", None) and getattr(http_client_module, "MEDIAHELP_LOGIN_PASSWORD", None))

    text = (
        "🧩 MediaHelp 详情\n"
        f"- Base：{base or '（未设置）'}\n"
        f"- 已配置 token：{'是' if configured else '否'}\n"
        f"- 运行态登录：{'✅ 是' if have else '❌ 否'}\n"
        f"- token TTL：{ttl // 86400} 天\n"
        f"- 最近 token 更新时间：{_fmt_ts(tok_time) or 'unknown'}\n"
        f"- token 已存在时长：{(str(age) + ' 秒') if age is not None else 'unknown'}\n"
        f"- 401 自动重登：{'✅ 可用' if auto_relogin else '⚠️ 仅在本次进程内有效（需先测试登录/登录一次）'}\n"
    )
    kb = _kb_back()
    if edit_message_id:
        await tg_bot_api_module.tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_bot_api_module.tg_send_message(chat_id, text, reply_markup=kb)


async def send_cloud115_detail(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    del user_id

    s = _settings_provider_module().get_settings()
    tg_bot_api_module = _tg_bot_api_module()
    cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
    ok, reason, n = await _check_cloud115_login(cookie)

    storage_line = ""
    quota_line = ""
    if ok and cookie:
        try:
            client = _cloud115_client_module().Cloud115Client(cookie)
            try:
                st = await client.get_storage_info()
                used, total = _extract_used_total(
                    st,
                    used_keys=[
                        "used",
                        "used_size",
                        "use_size",
                        "space_used",
                        "used_space",
                        "usedStorage",
                        "usedstorage",
                    ],
                    total_keys=[
                        "total",
                        "total_size",
                        "space_total",
                        "all",
                        "all_size",
                        "total_space",
                        "totalStorage",
                        "totalstorage",
                    ],
                )
                storage_line = f"- 存储：{_fmt_used_total(used, total)}\n"
            except Exception as e:
                storage_line = f"- 存储：获取失败（{type(e).__name__}）\n"

            try:
                qp = await client.get_quota_package_info()
                quota_line = "- 云下载：" + _fmt_quota_packages(qp) + "\n"
            except Exception:
                try:
                    off = await client.get_offline_space()
                    used, total = _extract_used_total(
                        off,
                        used_keys=[
                            "used",
                            "used_size",
                            "space_used",
                            "use_size",
                            "lixian_used",
                            "lixian_use",
                            "offlinespaceused",
                            "spaceuse",
                        ],
                        total_keys=[
                            "total",
                            "total_size",
                            "space_total",
                            "all",
                            "lixian_total",
                            "offlinespacetotal",
                            "spacetotal",
                        ],
                    )
                    quota_line = f"- 云下载：{_fmt_used_total(used, total)}\n"
                except (ValueError, TypeError, KeyError, AttributeError) as e:
                    _biz().detail(
                        "ℹ️ 云下载配额解析失败：无法从 API 响应中提取配额信息。可能原因：API 返回格式变更或字段缺失。影响：将显示获取失败提示，不影响其他功能",
                        reason=type(e).__name__,
                    )
                    quota_line = f"- 云下载：获取失败（{type(e).__name__}）\n"
            try:
                await client.close()
            except (RuntimeError, OSError) as e:
                _biz().detail(
                    "ℹ️ Cloud115 客户端关闭失败：无法正常关闭 HTTP 连接。可能原因：网络连接已断开或客户端状态异常。影响：可能产生资源泄漏警告，但不影响功能",
                    reason=type(e).__name__,
                )
        except (RuntimeError, OSError, ValueError) as e:
            _biz().detail(
                "ℹ️ 115 详情获取失败：无法获取存储或配额信息。可能原因：网络连接异常、API 限流或 cookie 失效。影响：详情页面可能显示不完整，但不影响核心功能",
                reason=type(e).__name__,
            )

    text = (
        "📥 115 详情\n"
        f"- 已配置 cookie：{'是' if cookie else '否'}\n"
        f"- 登录状态：{'✅ OK' if ok else '❌ 失效/未登录'}\n"
        f"- 验证信息：{reason}\n"
        f"- 📁 目录列表：{n if n is not None else '-'} 项\n"
        f"{storage_line}"
        f"{quota_line}"
        "\n"
        "提示：如果失效，请先 /115login 刷新。"
    )
    kb = _kb_back()
    if edit_message_id:
        await tg_bot_api_module.tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_bot_api_module.tg_send_message(chat_id, text, reply_markup=kb)


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))

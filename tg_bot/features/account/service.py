from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from core.logging import get_biz_logger
from forward_bridge import http_client as mhc
from forward_bridge.http_client import have_token as mh_have_token
from integrations.cloud115.client import Cloud115Client
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_edit_message_kb, tg_send_message
from tg_bot.callbacks.prefixes import CBPrefix

biz = get_biz_logger(__name__)

# --------------------- size helpers ---------------------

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


def _parse_size_to_bytes(v: Any) -> Optional[float]:
    """Parse size from int/float or '12.3GB'/'12.3 GiB' string to bytes."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        # pure digits
        if re.fullmatch(r"\d+(\.\d+)?", s):
            try:
                return float(s)
            except (ValueError, TypeError) as e:
                biz.detail(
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
        unit = unit.replace("ib", "iB").lower()  # normalize e.g. GiB
        mul = _SIZE_UNITS.get(unit)
        if mul is None:
            # try common forms like 'gib'
            unit2 = unit.replace("i", "")  # giB -> gb
            mul = _SIZE_UNITS.get(unit2)
        if mul is None:
            return None
        return num * float(mul)
    return None


def _fmt_bytes(n: Optional[float]) -> str:
    if n is None:
        return "-"
    # choose binary units (GiB) for readability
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


def _deep_pick(obj: Any, keys: List[str], *, max_depth: int = 4) -> Optional[Any]:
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


def _extract_used_total(resp: Any, *, used_keys: List[str], total_keys: List[str]) -> Tuple[Optional[float], Optional[float]]:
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


def _fmt_quota_packages(resp: Any) -> str:
    """Format 115 quota-package info into a compact one-liner.

    Goal: show a single human-friendly summary like:
      1500（已用 989，剩余 511）
    Prefer VIP/会员 package when multiple exist.
    """
    try:
        pkg = None
        if isinstance(resp, dict):
            pkg = resp.get("package")
            if pkg is None and isinstance(resp.get("data"), dict):
                pkg = (resp.get("data") or {}).get("package")
        if not isinstance(pkg, dict):
            # fall back to deep pick
            def _deep_pick(o: Any) -> Any:
                if isinstance(o, dict):
                    if "package" in o and isinstance(o.get("package"), dict):
                        return o.get("package")
                    for v in o.values():
                        got = _deep_pick(v)
                        if got is not None:
                            return got
                return None

            pkg = _deep_pick(resp)
        if not isinstance(pkg, dict) or not pkg:
            return "（暂无数据）"

        rows: List[Dict[str, Any]] = []
        for _, info in pkg.items():
            if not isinstance(info, dict):
                continue
            name = str(info.get("name") or "").strip()
            try:
                count = int(info.get("count") or 0)
            except (ValueError, TypeError) as e:
                biz.detail(
                    "ℹ️ 配额总数解析失败：无法将 count 字段转换为整数。"
                    "可能原因：API 返回的数据格式异常或字段值为空。"
                    "影响：该配额包将使用默认值 0，不影响其他配额包的显示",
                    input=info.get("count"),
                    reason=type(e).__name__,
                )
                count = 0
            try:
                used = int(info.get("used") or 0)
            except (ValueError, TypeError) as e:
                biz.detail(
                    "ℹ️ 配额已用解析失败：无法将 used 字段转换为整数。"
                    "可能原因：API 返回的数据格式异常或字段值为空。"
                    "影响：该配额包将使用默认值 0，不影响其他配额包的显示",
                    input=info.get("used"),
                    reason=type(e).__name__,
                )
                used = 0
            try:
                surplus = int(info.get("surplus") or max(0, count - used))
            except (ValueError, TypeError) as e:
                biz.detail(
                    "ℹ️ 配额剩余解析失败：无法将 surplus 字段转换为整数。"
                    "可能原因：API 返回的数据格式异常或字段值为空。"
                    "影响：将使用计算值（总数-已用）作为剩余配额",
                    input=info.get("surplus"),
                    reason=type(e).__name__,
                )
                surplus = max(0, count - used)

            if count <= 0 and used <= 0 and surplus <= 0:
                continue

            rows.append({"name": name, "count": count, "used": used, "surplus": surplus})

        if not rows:
            return "（暂无数据）"

        def _rank(r: Dict[str, Any]) -> Tuple[int, int, int]:
            nm = str(r.get("name") or "").lower()
            vip = 0 if ("vip" in nm or "会员" in nm) else 1
            # prefer larger total, then larger surplus
            return (vip, -int(r.get("count") or 0), -int(r.get("surplus") or 0))

        rows.sort(key=_rank)
        r = rows[0]
        return f"总量 {r['count']}，已用 {r['used']}，剩余 {r['surplus']}"
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        biz.detail(
            "⚠️ 获取 115 账号配额信息失败：API 返回格式异常（已忽略）",
            原因=type(e).__name__,
        )
        return "（获取失败）"


# --------------------------------------------------------


# Callback prefix (PUBLIC API)
# NOTE: Dispatcher and other modules should depend on the public name.
ACC_CB_PREFIX = CBPrefix.ACC

# Backward-compat alias (internal / older code may still reference this)
_ACC_CB_PREFIX = ACC_CB_PREFIX


def _kb_account() -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "🧩 MediaHelp 详情", "callback_data": f"{ACC_CB_PREFIX}mh"},
                {"text": "📥 115 详情", "callback_data": f"{ACC_CB_PREFIX}115"},
            ],
            [
                {"text": "🔄 刷新", "callback_data": f"{ACC_CB_PREFIX}refresh"},
                {"text": "🏠 主菜单", "callback_data": f"{CBPrefix.MENU}go:main"},
            ],
        ]
    }


def _kb_back() -> Dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": "⬅️ 返回", "callback_data": f"{ACC_CB_PREFIX}back"},
                {"text": "🏠 主菜单", "callback_data": f"{CBPrefix.MENU}go:main"},
            ]
        ]
    }


def _fmt_ts(ts: float) -> str:
    try:
        if not ts:
            return ""
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError, OSError) as e:
        biz.detail(
            "ℹ️ 时间戳格式化失败：无法将时间戳转换为可读日期格式。"
            "可能原因：时间戳值无效、超出范围或系统时间设置异常。"
            "影响：该时间将显示为空字符串，不影响其他数据显示",
            input=ts,
            reason=type(e).__name__,
        )
        return ""


async def _check_cloud115_login(cookie: str) -> Tuple[bool, str, Optional[int]]:
    """Best-effort verify 115 cookie by calling downpath API."""
    if not (cookie or "").strip():
        return False, "未配置 cookie", None
    try:
        client = Cloud115Client(cookie)
        items = await client.get_downpath(force_refresh=True)
        try:
            await client.close()
        except (RuntimeError, OSError) as e:
            biz.detail(
                "ℹ️ Cloud115 客户端关闭失败：无法正常关闭 HTTP 连接。可能原因：网络连接已断开或客户端状态异常。影响：可能产生资源泄漏警告，但不影响功能",
                reason=type(e).__name__,
            )
        n = len(items) if isinstance(items, list) else None
        return True, "OK", n
    except Exception as e:
        # most common: cookie invalid / need relogin
        return False, f"{type(e).__name__}: {str(e)[:120]}", None


def mediahelp_need_config_or_relogin_msg() -> str:
    s = get_settings()
    if not str(getattr(s, "MEDIAHELP_TOKEN", "") or "").strip():
        return "❌ 未配置 MediaHelp TOKEN（从未登录/未写入），请先在 UI 里登录"
    return "⚠️ MediaHelp token 可能已过期/需重登（将尝试 401 自动重登，失败请在 UI 里重新登录）"


async def send_account_panel(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    s = get_settings()

    # MediaHelp status
    configured = bool(str(getattr(s, "MEDIAHELP_TOKEN", "") or "").strip())
    have = False
    try:
        have = bool(mh_have_token())
    except Exception:
        biz.detail(
            "ℹ️ 检查 MediaHelp 令牌失败：无法验证 MediaHelp 登录状态。可能原因：网络连接异常或 MediaHelp 服务不可用。影响：将显示未登录状态，不影响其他功能",
            exc_info=True,
        )

    mh_line = "❌ 未登录（未配置）"
    if have:
        mh_line = f"✅ 已登录（最近更新：{_fmt_ts(getattr(mhc, 'MEDIAHELP_TOKEN_TIME', 0.0) or 0.0) or 'unknown'}）"
    elif configured:
        mh_line = "⚠️ 已配置但当前未处于登录态（可能已过期/需重登）"

    # 115 status (best-effort verify)
    cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
    c115_line = "❌ 未登录（未配置）"
    if cookie:
        ok, reason, n = await _check_cloud115_login(cookie)
        if ok:
            dir_mode = str(getattr(s, "CLOUD115_DIR_MODE", "default") or "default").strip()
            wp = str(getattr(s, "CLOUD115_TARGET_WP_PATH_ID", "") or "").strip()
            wp_name = str(getattr(s, "CLOUD115_TARGET_WP_PATH_NAME", "") or "").strip()
            if dir_mode == "custom" and wp:
                dir_label = f"{wp_name} (cid={wp})" if wp_name else f"cid={wp}"
            else:
                dir_label = "115 默认目录"
            # Summary panel: keep it human-readable; show counts in detail page only.
            c115_line = f"✅ 已登录（离线目录：{dir_label}）"
        else:
            c115_line = f"⚠️ cookie 可能失效（{reason}）"

    text = f"🧾 账号信息\n- MediaHelp：{mh_line}\n- 115：{c115_line}\n\n提示：点下面按钮查看详情 / 刷新状态。"
    kb = _kb_account()
    if edit_message_id:
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)


async def send_mediahelp_detail(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    s = get_settings()
    base = str(getattr(s, "MEDIAHELP_BASE", "") or "").strip()
    configured = bool(str(getattr(s, "MEDIAHELP_TOKEN", "") or "").strip())
    have = bool(mh_have_token())

    ttl = int(getattr(s, "FORWARD_BRIDGE_TOKEN_TTL", 29 * 86400) or 29 * 86400)
    tok_time = float(getattr(mhc, "MEDIAHELP_TOKEN_TIME", 0.0) or 0.0)
    age = int(time.time() - tok_time) if tok_time else None

    auto_relogin = bool(getattr(mhc, "MEDIAHELP_LOGIN_USERNAME", None) and getattr(mhc, "MEDIAHELP_LOGIN_PASSWORD", None))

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
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)


async def send_cloud115_detail(chat_id: int, user_id: int, *, edit_message_id: Optional[int] = None) -> None:
    s = get_settings()
    cookie = str(getattr(s, "CLOUD115_COOKIE", "") or "").strip()
    ok, reason, n = await _check_cloud115_login(cookie)

    storage_line = ""
    quota_line = ""
    if ok and cookie:
        try:
            client = Cloud115Client(cookie)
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
                # Fallback to older endpoint if the new one fails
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
                    biz.detail(
                        "ℹ️ 云下载配额解析失败：无法从 API 响应中提取配额信息。可能原因：API 返回格式变更或字段缺失。影响：将显示获取失败提示，不影响其他功能",
                        reason=type(e).__name__,
                    )
                    quota_line = f"- 云下载：获取失败（{type(e).__name__}）\n"
            try:
                await client.close()
            except (RuntimeError, OSError) as e:
                biz.detail(
                    "ℹ️ Cloud115 客户端关闭失败：无法正常关闭 HTTP 连接。可能原因：网络连接已断开或客户端状态异常。影响：可能产生资源泄漏警告，但不影响功能",
                    reason=type(e).__name__,
                )
        except (RuntimeError, OSError, ValueError) as e:
            # keep silent; ok is already best-effort
            biz.detail(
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
        await tg_edit_message_kb(chat_id, edit_message_id, text, reply_markup=kb)
    else:
        await tg_send_message(chat_id, text, reply_markup=kb)


async def process_account_callback(cb: Dict[str, Any]) -> None:
    data = str(cb.get("data") or "")
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    chat_id = int(chat.get("id") or 0)
    msg_id = int(msg.get("message_id") or 0)

    user = cb.get("from") or {}
    user_id = int(user.get("id") or 0)

    if not chat_id or not msg_id:
        return

    act = data[len(ACC_CB_PREFIX) :]
    biz.detail(
        "ℹ️ 账户回调处理开始：用户点击了账户面板按钮。说明：正在处理账户相关的回调操作",
        act=act,
    )
    try:
        if act in ("refresh", "back", ""):
            await send_account_panel(chat_id, user_id, edit_message_id=msg_id)
        elif act == "mh":
            await send_mediahelp_detail(chat_id, user_id, edit_message_id=msg_id)
        elif act == "115":
            await send_cloud115_detail(chat_id, user_id, edit_message_id=msg_id)
        else:
            await send_account_panel(chat_id, user_id, edit_message_id=msg_id)
        biz.ok("账户回调处理完成")
    except (RuntimeError, ValueError, KeyError) as e:
        biz.warning(
            "⚠️ 账户回调处理失败：无法完成用户请求的操作。可能原因：网络异常、API 错误或数据格式问题。影响：用户可能看到错误提示，建议重试",
            chat_id=chat_id,
            user_id=user_id,
            reason=type(e).__name__,
        )

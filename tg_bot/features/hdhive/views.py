"""HDHive formatting / view helpers."""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, List, Optional, Tuple

from .constants import PAN_ICONS, PAN_NAMES


def _prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.HDHIVE)


def _join_resource_value(v: Any, sep: str = "/") -> str:
    if not v:
        return ""
    if isinstance(v, list):
        items = [str(x).strip() for x in v if str(x).strip()]
        return sep.join(items)
    return str(v).strip()


def _resource_lock_label(res: dict) -> str:
    points = res.get("unlock_points")
    is_unlocked = bool(res.get("is_unlocked", False))
    if points is None or points == 0:
        return "🆓"
    if is_unlocked:
        return "🔓"
    return f"🔒{points}分"


def _resource_nickname(res: dict) -> str:
    nickname = ((res.get("user") or {}) if isinstance(res.get("user"), dict) else {}).get("nickname")
    return (nickname or "").strip()


def _resource_line1(res: dict) -> str:
    parts = [
        _resource_lock_label(res),
        _resource_nickname(res),
        _join_resource_value(res.get("video_resolution")),
        _join_resource_value(res.get("share_size"), sep=" "),
    ]
    return " · ".join([p for p in parts if p])


def _resource_line2(res: dict) -> str:
    sub_lang = _join_resource_value(res.get("subtitle_language"))
    sub_type = _join_resource_value(res.get("subtitle_type"))
    subtitle = "·".join([x for x in [sub_lang, sub_type] if x])
    parts = [subtitle, _join_resource_value(res.get("source"))]
    return " · ".join([p for p in parts if p])


def _compose_resource_label(line1: str, line2: str) -> str:
    label = line1 + (f"\n{line2}" if line2 else "")
    return _truncate_resource_label(label, line1, line2)


def _truncate_line2(line2: str, *, max_line2: int) -> str:
    if max_line2 >= len(line2):
        return line2
    if max_line2 >= 3:
        return line2[: max(0, max_line2 - 3)] + "..."
    return "..."


def _truncate_resource_label(label: str, line1: str, line2: str) -> str:
    if len(label) <= 64:
        return label
    if line2:
        max_line2 = max(0, 64 - len(line1) - 1)
        line2 = _truncate_line2(line2, max_line2=max_line2)
        label = line1 + f"\n{line2}"
    if len(label) > 64:
        line1 = line1[:61] + "..."
        label = line1 + (f"\n{line2}" if line2 else "")
    return label


def _resource_label(res: dict, idx: int) -> str:
    """Build an inline-keyboard label for a single resource."""
    line1 = _resource_line1(res)
    line2 = _resource_line2(res)
    label = _compose_resource_label(line1, line2)

    return f"{idx + 1}. {label}"


def build_security_challenge_prompt(tok: str, page_url: str) -> Tuple[str, Dict[str, Any]]:
    text = "⚠️ HDHive 账号触发安全验证\n\n请在浏览器中登录机器人配置的同一 HDHive 账号并完成验证，然后返回点击“已完成，重新解析”。"
    keyboard = {
        "inline_keyboard": [
            [{"text": "🌐 打开 HDHive 完成验证", "url": page_url}],
            [{"text": "🔄 已完成，重新解析", "callback_data": f"{_prefix()}retry:{tok}"}],
        ]
    }
    return text, keyboard


def build_main_menu(tok: str, group_data: dict, media_info: dict) -> Tuple[str, Dict[str, Any]]:
    title = media_info.get("name", "未知")
    year = media_info.get("year", "")
    header = f"🎬 {title}" + (f" ({year})" if year else "")

    total = sum(len(r) for r in group_data.values() if r)
    free = sum(1 for r in group_data.values() for item in r if not item.get("unlock_points"))
    header += f"\n\n📊 共 {total} 个资源 · {free} 个免费\n\n选择网盘查看资源:"

    rows: List[List[Dict[str, str]]] = []
    for pan_type, resources in group_data.items():
        if not resources:
            continue
        icon = PAN_ICONS.get(pan_type, "📁")
        name = PAN_NAMES.get(pan_type, pan_type)
        free_count = sum(1 for r in resources if not r.get("unlock_points"))
        label = f"{icon} {name}  ({len(resources)}个"
        if free_count:
            label += f" · {free_count}免费"
        label += ")"
        rows.append([{"text": label, "callback_data": f"{_prefix()}pan:{tok}:{pan_type}"}])

    return header, {"inline_keyboard": rows}


def build_pan_menu(
    tok: str,
    pan_type: str,
    resources: list,
    media_info: dict,
) -> Tuple[str, Dict[str, Any]]:
    icon = PAN_ICONS.get(pan_type, "📁")
    name = PAN_NAMES.get(pan_type, pan_type)
    title = media_info.get("name", "")
    year = media_info.get("year", "")

    header = f"🎬 {title}" + (f" ({year})" if year else "")
    header += f"\n{icon} {name} · 共 {len(resources)} 个资源\n"

    rows: List[List[Dict[str, str]]] = []
    for i, res in enumerate(resources):
        rows.append(
            [
                {
                    "text": _resource_label(res, i),
                    "callback_data": f"{_prefix()}res:{tok}:{pan_type}:{i}",
                }
            ]
        )
    rows.append([{"text": "⬅️ 返回网盘列表", "callback_data": f"{_prefix()}back:{tok}"}])

    return header, {"inline_keyboard": rows}


def build_result_message(
    tok: str,
    url: str,
    pan_type: str,
    res_info: Optional[dict] = None,
) -> Tuple[str, Dict[str, Any]]:
    pan_name = PAN_NAMES.get(pan_type, pan_type)
    pan_icon = PAN_ICONS.get(pan_type, "📁")

    # 没拿到链接时顶上不写「获取成功」
    lines = ["✅ 获取成功\n" if url else "⚠️ 未获取到链接\n"]
    if res_info:
        resolution = res_info.get("video_resolution") or []
        size = res_info.get("share_size") or ""
        info_parts = []
        if resolution:
            info_parts.append(" ".join(resolution))
        if size:
            info_parts.append(size)
        if info_parts:
            lines.append(f"📋 {' · '.join(info_parts)}")

    lines.append(f"{pan_icon} {pan_name}")
    if url:
        lines.append(f"\n🔗 链接:\n{url}")
    else:
        lines.append("\n可以返回资源列表再点一次重试。")

    kb = {
        "inline_keyboard": [
            [{"text": "⬅️ 返回资源列表", "callback_data": f"{_prefix()}pan:{tok}:{pan_type}"}],
        ]
    }
    return "\n".join(lines), kb


def build_unlock_uncertain_message(*, retry_checks_first: bool) -> str:
    """解锁请求可能已经到了 HDHive、但没拿到确定结果时的回执。"""

    lines = [
        "⚠️ 解锁结果不确定\n",
        "解锁请求可能已经到了 HDHive（可能已经扣了积分），但没拿到确定的结果。为了不重复扣分，没有自动重试。",
    ]
    if retry_checks_first:
        lines.append("\n过一两分钟点「返回资源列表」再点这个资源：会先查一次是不是已经解锁，已经解锁的直接给链接，不会再扣分。")
    else:
        lines.append("\n请先到 HDHive 网页上看看这个资源是不是已经解锁；没有解锁再回来重试（重试会再发一次解锁请求）。")
    return "\n".join(lines)


def build_115_auto_message(url: str, media_info: dict) -> str:
    title = media_info.get("name", "")
    lines = ["📦 检测到 115 分享链接，自动转存处理中..."]
    if title:
        lines.append(f"🎬 {title}")
    lines.append(f"🔗 {url}")
    return "\n".join(lines)


def build_unlock_confirm(
    tok: str,
    res: dict,
    pan_type: str,
) -> Tuple[str, Dict[str, Any]]:
    points = res.get("unlock_points", 0)
    pan_name = PAN_NAMES.get(pan_type, pan_type)
    pan_icon = PAN_ICONS.get(pan_type, "📁")
    slug = res.get("slug", "")

    resolution = res.get("video_resolution") or []
    size = res.get("share_size") or ""
    remark = res.get("remark") or ""
    user = (res.get("user") or {}).get("nickname", "")

    lines = [f"🔒 付费资源 · 需要 {points} 积分\n"]
    lines.append(f"{pan_icon} {pan_name}")
    if resolution:
        lines.append(f"🎞 画质: {' '.join(resolution)}")
    if size:
        lines.append(f"📦 大小: {size}")
    if remark:
        lines.append(f"📝 备注: {remark}")
    if user:
        lines.append(f"👤 分享: {user}")
    lines.append(f"\n确认花费 {points} 积分解锁?")

    kb = {
        "inline_keyboard": [
            [{"text": f"🔓 确认解锁 (-{points}分)", "callback_data": f"{_prefix()}unlock:{tok}:{pan_type}:{slug}"}],
            [{"text": "⬅️ 返回", "callback_data": f"{_prefix()}pan:{tok}:{pan_type}"}],
        ]
    }
    return "\n".join(lines), kb

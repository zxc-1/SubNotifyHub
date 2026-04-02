"""HDHive formatting / view helpers."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from .constants import PAN_ICONS, PAN_NAMES

_P = "hdhive:"


def _resource_label(res: dict, idx: int) -> str:
    """Build an inline-keyboard label for a single resource.

    Target mobile-friendly 2-line style (close to HDHive UI):
      🆓 白可乐 · 4K · 22.91GB
      简中·内嵌 · WEB-DL/WEBRip

    Notes:
      - We avoid silent truncation: only shorten when absolutely necessary.
      - Keep the index prefix on the first line for easy tapping.
    """

    def _join(v, sep: str = "/") -> str:
        if not v:
            return ""
        if isinstance(v, list):
            items = [str(x).strip() for x in v if str(x).strip()]
            return sep.join(items)
        return str(v).strip()

    # --- line 1: 免费/解锁状态 + 分享者 + 分辨率 + 大小 ---
    line1_parts: list[str] = []
    line2_parts: list[str] = []

    points = res.get("unlock_points")
    is_unlocked = bool(res.get("is_unlocked", False))
    if points is None or points == 0:
        line1_parts.append("🆓")
    elif is_unlocked:
        line1_parts.append("🔓")
    else:
        line1_parts.append(f"🔒{points}分")

    nickname = ((res.get("user") or {}) if isinstance(res.get("user"), dict) else {}).get("nickname")
    nickname = (nickname or "").strip()
    if nickname:
        line1_parts.append(nickname)

    resolution = _join(res.get("video_resolution"))
    if resolution:
        line1_parts.append(resolution)

    size = _join(res.get("share_size"), sep=" ")
    if size:
        line1_parts.append(size)

    # --- line 2: 字幕信息 + 来源 ---
    sub_lang = _join(res.get("subtitle_language"))
    sub_type = _join(res.get("subtitle_type"))
    subtitle = "·".join([x for x in [sub_lang, sub_type] if x])
    if subtitle:
        line2_parts.append(subtitle)

    source = _join(res.get("source"))
    if source:
        line2_parts.append(source)

    line1 = " · ".join([p for p in line1_parts if p])
    line2 = " · ".join([p for p in line2_parts if p])

    # Telegram inline keyboard buttons generally support '\n' (client-dependent).
    label = line1 + (f"\n{line2}" if line2 else "")

    # Conservative truncation (keep both lines if possible).
    # Empirically, keeping under ~64 chars avoids most mobile UI issues.
    if len(label) > 64:
        # Prefer shortening the second line first.
        if line2:
            max_line2 = max(0, 64 - len(line1) - 1)  # -1 for '\n'
            if max_line2 < len(line2):
                line2 = (line2[: max(0, max_line2 - 3)] + "...") if max_line2 >= 3 else "..."
                label = line1 + f"\n{line2}"
        # If still too long, shorten line1.
        if len(label) > 64:
            line1 = line1[:61] + "..."
            label = line1 + (f"\n{line2}" if line2 else "")

    return f"{idx + 1}. {label}"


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
        rows.append([{"text": label, "callback_data": f"{_P}pan:{tok}:{pan_type}"}])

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
                    "callback_data": f"{_P}res:{tok}:{pan_type}:{i}",
                }
            ]
        )
    rows.append([{"text": "⬅️ 返回网盘列表", "callback_data": f"{_P}back:{tok}"}])

    return header, {"inline_keyboard": rows}


def build_result_message(
    tok: str,
    url: str,
    pan_type: str,
    res_info: Optional[dict] = None,
) -> Tuple[str, Dict[str, Any]]:
    pan_name = PAN_NAMES.get(pan_type, pan_type)
    pan_icon = PAN_ICONS.get(pan_type, "📁")

    lines = ["✅ 获取成功\n"]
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
        lines.append("\n⚠️ 未获取到链接")

    kb = {
        "inline_keyboard": [
            [{"text": "⬅️ 返回资源列表", "callback_data": f"{_P}pan:{tok}:{pan_type}"}],
        ]
    }
    return "\n".join(lines), kb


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
            [{"text": f"🔓 确认解锁 (-{points}分)", "callback_data": f"{_P}unlock:{tok}:{pan_type}:{slug}"}],
            [{"text": "⬅️ 返回", "callback_data": f"{_P}pan:{tok}:{pan_type}"}],
        ]
    }
    return "\n".join(lines), kb

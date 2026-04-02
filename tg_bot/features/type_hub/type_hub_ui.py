"""UI builders for TypeHub selection."""

from __future__ import annotations

from typing import Any, Dict


def build_type_hub_text(*, share_n: int, offline_n: int, hdhive_n: int) -> str:
    parts: list[str] = [
        "⚠️ 检测到多种可处理类型，为避免误操作，请先选择要处理的类型：",
        f"• 115 分享：{int(share_n)}",
        f"• 离线链接：{int(offline_n)}",
        f"• HDHive：{int(hdhive_n)}",
        "\n提示：默认不处理，点击按钮后才会开始执行。",
    ]
    return "\n".join(parts)


def _btn(text: str, data: str) -> Dict[str, Any]:
    return {"text": text, "callback_data": data}


def build_type_hub_keyboard(prefix: str, tok: str) -> Dict[str, Any]:
    # Default highlight: HDHive
    return {
        "inline_keyboard": [
            [_btn("⭐ HDHive（推荐）", f"{prefix}hdhive:{tok}")],
            [_btn("115 分享", f"{prefix}share:{tok}")],
            [_btn("离线链接", f"{prefix}offline:{tok}")],
            [_btn("关闭", f"{prefix}close:{tok}")],
        ]
    }

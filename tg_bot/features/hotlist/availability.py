from __future__ import annotations

from core.logging import get_biz_logger
from ports.settings_provider import get_settings

biz = get_biz_logger(__name__)

HOTLIST_DISABLED_MESSAGE = "热榜功能未启用：请先开启 HOTLIST_ENABLED 后再使用热榜订阅。"


def is_hotlist_enabled() -> bool:
    try:
        return bool(getattr(get_settings(), "HOTLIST_ENABLED", True))
    except Exception as exc:
        biz.warn_once(
            "⚠️ 读取 HOTLIST_ENABLED 失败：按启用处理以避免误关闭热榜入口。建议检查配置加载链路。",
            exc=exc,
        )
        return True

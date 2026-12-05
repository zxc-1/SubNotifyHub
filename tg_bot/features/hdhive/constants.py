"""HDHive constants."""

from __future__ import annotations

# 12-05 起是 https://re0.me（HDHive 改名 RE0，hdhive.com 已停放）；和认链接的规则放在一处
from tg_bot.common.url_patterns import HDHIVE_BASE_URL

PAN_ICONS = {
    "115": "📦",
    "quark": "🟡",
    "aliPan": "☁️",
    "baiDu": "💙",
    "139": "📱",
    "189": "🌐",
    "uc": "🟠",
    "xunLei": "⚡",
    "unknown": "📁",
}

PAN_NAMES = {
    "115": "115网盘",
    "quark": "夸克网盘",
    "aliPan": "阿里云盘",
    "baiDu": "百度网盘",
    "139": "移动云盘",
    "189": "天翼云盘",
    "uc": "UC网盘",
    "xunLei": "迅雷云盘",
    "unknown": "其他网盘",
}

HDHIVE_GO_API_URL = f"{HDHIVE_BASE_URL}/go-api"

# Pinned ids are best-effort defaults captured from recent HDHive deploys.
# NOTE: HDHive uses Next.js Server Actions and these IDs can change after deploy.
# For resilience, always prefer discovery/override when available.
LOGIN_ACTION_ID = "601b3d756d92fd06665db124f6a4781e6b8ebb4b91"
ENCRYPT_ACTION_ID = "404dc3b24fb3a7787dc925f7d584ad8235041358c0"
DECRYPT_ACTION_ID = "400a522dd3ff68225e3ae22c749019c359cda78e6a"

# Daily check-in (captured from a recent deploy; see action_discovery for fallback)
CHECKIN_ACTION_ID = "40349db0b4f567fdbdfb01e0f09b7ac16f741a07db"

HDHIVE_SESSION_TTL_SEC = 10 * 60
HDHIVE_SCOPE = "hdhive"

# 115 链接识别
SHARE_115_DOMAINS = ("115.com/s/", "115cdn.com/s/", "anxia.com/s/")

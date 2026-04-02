"""HDHive constants."""

from __future__ import annotations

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

HDHIVE_BASE_URL = "https://hdhive.com"
HDHIVE_GO_API_URL = f"{HDHIVE_BASE_URL}/go-api"

# Pinned ids are best-effort defaults captured from recent HDHive deploys.
# NOTE: HDHive uses Next.js Server Actions and these IDs can change after deploy.
# For resilience, always prefer discovery/override when available.
LOGIN_ACTION_ID = "6060c3ecb66b9a14335c9bc3408a649acf0b8e0ced"
ENCRYPT_ACTION_ID = "4009ae744a7d94ccc9b0f0ff4e3f5bc55d39a111ad"
DECRYPT_ACTION_ID = "40c9c3d9fd41a3ddb01539b93b112ebf0dd6e5f98f"

# Daily check-in (captured from a recent deploy; see action_discovery for fallback)
CHECKIN_ACTION_ID = "40349db0b4f567fdbdfb01e0f09b7ac16f741a07db"

HDHIVE_SESSION_TTL_SEC = 10 * 60
HDHIVE_SCOPE = "hdhive"

# 115 链接识别
SHARE_115_DOMAINS = ("115.com/s/", "115cdn.com/s/", "anxia.com/s/")

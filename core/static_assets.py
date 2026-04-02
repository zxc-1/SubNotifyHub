"""Static asset versioning helpers.

We use filename hashing ("方案 A") to avoid any cache layer that ignores query
strings (e.g., ?v=...).

Build step generates:
- static/asset-manifest.json
- hashed copies under static/(js|css) like foo.<hash>.js

Templates should reference assets via static_url('js/foo.js') so the URL changes
when content changes.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Dict

from core.logging import get_biz_logger_adapter

_log = get_biz_logger_adapter("emby_notifier.static")


@lru_cache(maxsize=1)
def _manifest() -> Dict[str, str]:
    root = Path(__file__).resolve().parents[1]
    p = root / "static" / "asset-manifest.json"
    try:
        if not p.exists():
            _log.warn_once(
                "⚠️ 静态资源清单缺失：将回退到未哈希的静态路径（可能导致缓存问题）。建议：发布前运行 scripts/build_asset_manifest.py 生成 asset-manifest.json。",
                key="static_manifest_missing",
                path=str(p),
            )
            return {}
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        _log.warn_once(
            "⚠️ 读取静态资源清单失败：将回退到未哈希的静态路径（可能导致缓存问题）。建议：检查 asset-manifest.json 格式并重新生成。",
            key="static_manifest_read_failed",
            path=str(p),
            exc_info=True,
        )
        return {}


def static_url(rel_path: str) -> str:
    """Return cache-busting URL for a static asset.

    Args:
        rel_path: path relative to /static, e.g. "js/common.js".

    Returns:
        URL path starting with /static/.
    """

    rp = (rel_path or "").lstrip("/").strip()
    if not rp:
        return "/static/"

    mp = _manifest()
    hashed = mp.get(rp)
    if hashed:
        return f"/static/{hashed}"

    _log.warn_once(
        "⚠️ 静态资源未命中清单：将使用未哈希路径（可能导致缓存更新不及时）。建议：重新生成 asset-manifest.json。",
        key=f"static_manifest_miss:{rp}",
        path=rp,
    )
    return f"/static/{rp}"

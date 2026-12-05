"""Lightweight smoke test.

Usage:
  python -m core.smoke

This intentionally avoids network calls. It mainly checks that:
  - critical modules can be imported
  - settings can be loaded
  - key runtime initializers don't trigger import-time side effects
"""

from __future__ import annotations

from core.logging import get_biz_logger_adapter
from settings.runtime import get_settings

from .selfcheck import run_selfcheck

logger = get_biz_logger_adapter(__name__)


def main() -> int:
    try:
        run_selfcheck()
    except Exception as e:
        print(f"SELF CHECK FAILED: {e}")
        return 2

    try:
        s = get_settings()
        # Touch some commonly used fields to ensure pydantic is happy
        _ = getattr(s, "SERVER_NAME", None)
    except Exception as e:
        print(f"SETTINGS FAILED: {e}")
        return 3

    if getattr(s, "MEDIA_SUBSCRIPTION_BACKEND", "mediahelp") == "mediahelp":
        # Optional: init MediaHelp runtime lazily (should not crash)
        try:
            from forward_bridge.http_client import init_mediahelp_runtime

            init_mediahelp_runtime(load_disk=False, load_settings=True)
        except (ImportError, RuntimeError) as e:
            # Non-fatal: forward bridge might be disabled in some deployments.
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：MediaHelp运行时初始化失败（已忽略） - 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )

    print(f"OK emby-notifier {s.APP_VERSION}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

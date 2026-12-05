"""Admin router entrypoint.

This module exports a single `router` object consumed by core.bootstrap.

v1.5.7.14 refactor:
- Avoid "import side effects" for route registration.
- Each routes_*.py owns an independent APIRouter.
- This entrypoint composes them via include_router(), which is more explicit
  and reduces cyclic-import risks.
"""

from fastapi import APIRouter

from .routes_auth import router as auth_router
from .routes_cloud115 import router as cloud115_router
from .routes_config import router as config_router
from .routes_crawler import router as crawler_router
from .routes_crawler_api import router as crawler_api_router
from .routes_crawler_import_api import router as crawler_import_api_router
from .routes_crawler_live_api import router as crawler_live_api_router
from .routes_crawler_preview_api import router as crawler_preview_api_router
from .routes_crawler_tasks_api import router as crawler_tasks_api_router
from .routes_dashboard_api import router as dashboard_api_router
from .routes_deadletter import router as deadletter_router
from .routes_dedup import router as dedup_router
from .routes_dedup_api import router as dedup_api_router
from .routes_failed_updates import router as failed_updates_router
from .routes_hdhive import router as hdhive_router
from .routes_hotlist import router as hotlist_router
from .routes_hotlist_automation import router as hotlist_automation_router
from .routes_media_analysis import router as media_analysis_router
from .routes_media_automations import router as media_automations_router
from .routes_media_cloud_accounts import router as media_cloud_accounts_router
from .routes_media_config_tools import router as media_config_tools_router
from .routes_media_deliveries import router as media_deliveries_router
from .routes_media_directory_actions import router as media_directory_actions_router
from .routes_media_emby import router as media_emby_router
from .routes_media_imports import router as media_imports_router
from .routes_media_jobs import router as media_jobs_router
from .routes_media_library import router as media_library_router
from .routes_media_life_monitor import router as media_life_monitor_router
from .routes_media_maintenance import router as media_maintenance_router
from .routes_media_organization import router as media_organization_router
from .routes_media_organization_settings import router as media_organization_settings_router
from .routes_media_plans import router as media_plans_router
from .routes_media_re0 import router as media_re0_router
from .routes_media_rename_tools import router as media_rename_tools_router
from .routes_media_search import router as media_search_router
from .routes_media_share_analyses import router as media_share_analyses_router
from .routes_media_share_playback import router as media_share_playback_router
from .routes_media_strm import router as media_strm_router
from .routes_media_strm_conversion import router as media_strm_conversion_router
from .routes_media_strm_tasks import router as media_strm_tasks_router
from .routes_media_subscription_lifecycle import router as media_subscription_lifecycle_router
from .routes_media_subscriptions import router as media_subscriptions_router
from .routes_media_system import router as media_system_router
from .routes_media_task_center import router as media_task_center_router
from .routes_media_telegram import router as media_telegram_router
from .routes_media_telegram_commands import router as media_telegram_commands_router
from .routes_mediahelp import router as mediahelp_router
from .routes_netdisk_rapid import router as netdisk_rapid_router
from .routes_pages import router as pages_router
from .routes_session import router as session_router
from .routes_ui import router as ui_router
from .routes_ws import router as ws_router

router = APIRouter()

# Order matters only for route matching precedence (static over dynamic).
router.include_router(pages_router)
router.include_router(ui_router)
router.include_router(auth_router)
router.include_router(session_router)
router.include_router(hdhive_router)
router.include_router(cloud115_router)
router.include_router(mediahelp_router)
router.include_router(media_system_router)
router.include_router(media_telegram_router, prefix="/api/media")
router.include_router(media_telegram_commands_router)
router.include_router(media_jobs_router)
router.include_router(media_deliveries_router)
router.include_router(media_imports_router)
router.include_router(media_search_router)
router.include_router(media_re0_router)
router.include_router(media_share_analyses_router)
router.include_router(media_subscriptions_router)
router.include_router(media_share_playback_router)
router.include_router(media_subscription_lifecycle_router)
router.include_router(media_task_center_router)
router.include_router(media_library_router)
router.include_router(media_life_monitor_router)
router.include_router(media_directory_actions_router)
router.include_router(media_emby_router)
router.include_router(media_maintenance_router)
router.include_router(media_config_tools_router)
router.include_router(media_rename_tools_router)
router.include_router(media_analysis_router)
router.include_router(media_cloud_accounts_router)
router.include_router(media_organization_router)
router.include_router(media_automations_router)
router.include_router(media_organization_settings_router)
router.include_router(media_plans_router)
router.include_router(media_strm_router)
router.include_router(media_strm_conversion_router)
router.include_router(media_strm_tasks_router)
router.include_router(netdisk_rapid_router)
router.include_router(failed_updates_router)
router.include_router(deadletter_router)
router.include_router(hotlist_router)
router.include_router(hotlist_automation_router)
router.include_router(dashboard_api_router)
router.include_router(dedup_router)
router.include_router(dedup_api_router)
router.include_router(config_router)
router.include_router(crawler_router)
router.include_router(crawler_api_router)
router.include_router(crawler_tasks_api_router)
router.include_router(crawler_import_api_router)
router.include_router(crawler_live_api_router)
router.include_router(crawler_preview_api_router)
# WebSocket 实时推送端点（/ws）：放在 admin router 内以复用 SessionMiddleware 认证。
router.include_router(ws_router)


__all__ = ["router"]

# -*- coding: utf-8 -*-
"""Dedup API routes module.

This module provides all API endpoints for the dedup feature.
Routes are organized by functional domain for better maintainability.

Usage:
    from services.dedup.api import router
    app.include_router(router, prefix="/api/dedup")
"""

from __future__ import annotations

from fastapi import APIRouter

from .base import _error_response, _success_response, get_admin_user, log_fetch, logger
from .batch import router as batch_router
from .clean import router as clean_router
from .config import router as config_router
from .export import router as export_router
from .files import router as files_router
from .groups import router as groups_router
from .history import router as history_router
from .monitor import router as monitor_router
from .notify import router as notify_router
from .operations import router as operations_router
from .pending import router as pending_router
from .scan import router as scan_router
from .schedule import router as schedule_router
from .sources import router as sources_router
from .templates import router as templates_router
from .whitelist import router as whitelist_router

# Main router that combines all sub-routers
router = APIRouter(prefix="/api/dedup", tags=["dedup"])

# Include all sub-routers
router.include_router(scan_router)
router.include_router(groups_router)
router.include_router(clean_router)
router.include_router(monitor_router)
router.include_router(config_router)
router.include_router(whitelist_router)
router.include_router(operations_router)
router.include_router(pending_router)
router.include_router(schedule_router)
router.include_router(templates_router)
router.include_router(notify_router)
router.include_router(history_router)
router.include_router(batch_router)
router.include_router(files_router)
router.include_router(export_router)
router.include_router(sources_router)

__all__ = [
    "router",
    "_success_response",
    "_error_response",
    "logger",
    "log_fetch",
    "get_admin_user",
]

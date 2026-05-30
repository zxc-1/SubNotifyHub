#!/usr/bin/env python3
"""管理配置页（admin_config）服务端烟测。

跑法：
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 \
        scripts/smoke_admin_config.py

不需要浏览器。使用 FastAPI TestClient 内联调用，验证：
  1. /admin/config 页面 200（SPA 入口）
  2. /admin/api/config/get 200 + envelope 含 config 字段
  3. /admin/api/config/save 空 payload 200（envelope success=True，no-op）

退出码：0 通过；非 0 表示失败。失败行会在 stderr 打印。
"""

# ruff: noqa: E402
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# 在 import settings/bootstrap 之前重定向必须写盘的路径，避免 /data 只读引起 lifespan 启动失败
_TMP_DIR = tempfile.mkdtemp(prefix="snh-smoke-")
os.environ.setdefault("ADMIN_PASSWORD_FILE", os.path.join(_TMP_DIR, "admin.json"))

from fastapi import Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from core.bootstrap import create_app

CHECKS: list[tuple[str, Callable[[], None]]] = []
FAILED: list[str] = []


def check(label: str) -> Callable[[Callable[[], None]], Callable[[], None]]:
    def deco(fn: Callable[[], None]) -> Callable[[], None]:
        CHECKS.append((label, fn))
        return fn

    return deco


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "smoke"

    app.dependency_overrides[get_admin_user] = _admin_user
    return TestClient(app)


@check("/admin/config SPA 入口 200")
def _check_spa_entry() -> None:
    with _make_client() as c:
        r = c.get("/admin/config")
        if r.status_code != 200:
            FAILED.append(f"GET /admin/config -> {r.status_code}")
            return
        html = r.text
        # SPA 入口应包含 Vue 挂载点或 Vite 产物标记
        if '<div id="app">' not in html and '<script type="module"' not in html:
            FAILED.append("admin/config SPA 入口缺少 Vue 挂载点或 module script")


@check("/admin/api/config/get 返回 envelope 含 config")
def _check_config_get() -> None:
    with _make_client() as c:
        r = c.get("/admin/api/config/get")
        if r.status_code != 200:
            FAILED.append(f"GET /admin/api/config/get -> {r.status_code}")
            return
        obj: dict[str, Any] = r.json()
        # admin-api.js 的 normalizeEnvelope 同时兼容 ok / success
        if obj.get("success") is False:
            FAILED.append(f"config/get envelope success=False: {obj.get('error')}")
            return
        data = obj.get("data") if "data" in obj else obj
        if not isinstance(data, dict) or "config" not in data:
            FAILED.append("config/get envelope missing 'config' key")
            return
        config = data["config"]
        for grp in ("settings", "notifier", "telegram", "cloud115", "forward", "hdhive"):
            if grp not in config:
                FAILED.append(f"config/get missing group: {grp}")


@check("/admin/api/config/save 空 payload 不副作用")
def _check_config_save_noop() -> None:
    with _make_client() as c:
        r = c.post("/admin/api/config/save", json={})
        if r.status_code != 200:
            FAILED.append(f"POST /admin/api/config/save -> {r.status_code}")
            return
        obj = r.json()
        if obj.get("success") is False:
            err = obj.get("error") or {}
            FAILED.append(f"config/save empty payload rejected: {err.get('message')}")


def main() -> int:
    print("=" * 60)
    print("admin_config server-side smoke test")
    print("=" * 60)
    for label, fn in CHECKS:
        try:
            fn()
            print(f"  [OK] {label}")
        except Exception as exc:  # noqa: BLE001 — smoke 入口允许吞捕获以聚合失败
            FAILED.append(f"{label}: {exc!r}")
            print(f"  [ERR] {label}: {exc!r}")
    print("-" * 60)
    if FAILED:
        print(f"FAILED ({len(FAILED)}):", file=sys.stderr)
        for line in FAILED:
            print(f"  - {line}", file=sys.stderr)
        return 1
    print("ALL PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

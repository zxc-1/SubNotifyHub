#!/usr/bin/env python3
"""管理配置页（admin_config）服务端烟测。

跑法：
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 \
        scripts/smoke_admin_config.py

不需要浏览器。使用 FastAPI TestClient 内联调用，验证：
  1. /admin/config 页面 200 + 关键 marker（rail / workspace / main.js）
  2. /admin/api/config/get 200 + envelope 含 config 字段
  3. /admin/api/config/save 空 payload 200（envelope success=True，no-op）
  4. static/admin_config/ 静态文件齐全（style.css + main.js + 8 个 page）
  5. 模板中所有 static_url('admin_config/...') 路径都能命中真实文件

退出码：0 通过；非 0 表示失败。失败行会在 stderr 打印。
"""

# ruff: noqa: E402
from __future__ import annotations

import os
import re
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


@check("static/admin_config 资源齐全")
def _check_static_assets() -> None:
    base = PROJECT_ROOT / "static" / "admin_config"
    required = [
        "style.css",
        "src/main.js",
        "src/api/client.js",
        "src/api/config.js",
        "src/api/tests.js",
        "src/api/cloud115.js",
        "src/api/meta.js",
        "src/store/state.js",
        "src/utils/dom.js",
        "src/utils/escape.js",
        "src/utils/format.js",
        "src/utils/diff.js",
        "src/utils/fieldRegistry.js",
        "src/styles/tokens.css",
        "src/styles/base.css",
    ]
    for rel in required:
        p = base / rel
        if not p.exists():
            FAILED.append(f"missing static file: {p.relative_to(PROJECT_ROOT)}")
    # 8 个 service panel
    for sid in ("emby", "tmdb", "webhook", "notifier", "telegram", "cloud115", "forward", "hdhive"):
        p = base / "src" / "pages" / f"{sid}.js"
        if not p.exists():
            FAILED.append(f"missing service panel: pages/{sid}.js")


@check("templates/pages/admin_config.html 渲染含必要骨架")
def _check_html_skeleton() -> None:
    with _make_client() as c:
        r = c.get("/admin/config")
        if r.status_code != 200:
            FAILED.append(f"GET /admin/config -> {r.status_code}")
            return
        html = r.text
        markers = [
            'id="serviceRail"',
            'id="workspace"',
            'id="cmdPalette"',
            'id="dirtyDock"',
            'id="diffModal"',
            'id="cloud115QrModal"',
            'id="toastStack"',
            "admin_config/style.css",
            "admin_config/src/main.js",
            # hdhive 逻辑已迁到 admin_config/src/pages/hdhive.js，不再单独 <script> 引 hdhive_ui.js
            "__CLOUD115_QR_APP_OPTIONS__",
        ]
        for m in markers:
            if m not in html:
                FAILED.append(f"admin_config.html missing marker: {m}")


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


@check("模板中 admin_config 静态路径全部存在")
def _check_template_static_paths_exist() -> None:
    html_path = PROJECT_ROOT / "templates" / "pages" / "admin_config.html"
    text = html_path.read_text(encoding="utf-8")
    paths = re.findall(r"static_url\(\s*['\"]((?:admin_config|js|css)/[^'\"]+)['\"]\s*\)", text)
    if not paths:
        FAILED.append("template has no static_url(...) references")
        return
    for rel in paths:
        target = PROJECT_ROOT / "static" / rel
        if not target.exists():
            FAILED.append(f"template references missing static asset: {rel}")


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

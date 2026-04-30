from __future__ import annotations

from fastapi.testclient import TestClient

from core.bootstrap import create_app


def test_crawler_subscription_scan_routes_require_admin_login() -> None:
    checks = [
        ("GET", "/admin/crawler/subscriptions/scan_status"),
        ("POST", "/admin/crawler/subscriptions/scan_now"),
        ("POST", "/admin/crawler/subscriptions/sub-1/run_now"),
        ("GET", "/admin/crawler/subscription_scans"),
        ("GET", "/admin/crawler/subscription_scans/scan-1"),
        ("GET", "/admin/crawler/subscription_scans/scan-1/tasks"),
    ]

    with TestClient(create_app()) as client:
        for method, path in checks:
            response = client.request(method, path)

            assert response.status_code == 401, path

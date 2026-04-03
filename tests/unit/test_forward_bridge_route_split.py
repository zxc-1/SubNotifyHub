from pathlib import Path


def test_forward_routes_imports_auth_router() -> None:
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")
    assert "from forward_bridge.routes_auth import auth_router" in text
    assert "async def handle_login_access_token" not in text
    assert "async def login_access_token" not in text


def test_forward_routes_imports_subscription_router() -> None:
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")
    assert "from forward_bridge.routes_subscription import subscription_router" in text
    assert "async def handle_forward_subscribe" not in text
    assert "async def handle_forward_unsubscribe" not in text


def test_forward_routes_imports_background_jobs() -> None:
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")
    assert "from forward_bridge.jobs import ensure_sub_job, ensure_unsub_job" in text
    assert "async def _bg_ensure_sub" not in text
    assert "async def _bg_ensure_unsub" not in text


def test_forward_routes_imports_presenter() -> None:
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")
    assert "from forward_bridge.presenters import build_forward_response" in text
    assert "def _resp(" not in text

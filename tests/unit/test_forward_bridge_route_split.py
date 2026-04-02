import importlib
from pathlib import Path

from fastapi.routing import APIRoute

from forward_bridge import routes, routes_auth, routes_subscription
from forward_bridge.config import verify_forward_token
from forward_bridge.models import ForwardDataResponse, ForwardResponse


def _find_api_routes(path: str, method: str) -> list[APIRoute]:
    matches: list[APIRoute] = []
    for route in routes.app.routes:
        if not isinstance(route, APIRoute):
            continue
        methods = set(route.methods or set()) - {"HEAD", "OPTIONS"}
        if route.path == path and method in methods:
            matches.append(route)
    return matches


def _assert_single_api_route(
    path: str,
    method: str,
    *,
    endpoint_module: str,
    response_model,
    dependency_calls: tuple[object, ...],
) -> None:
    matches = _find_api_routes(path, method)
    assert len(matches) == 1

    route = matches[0]
    assert route.endpoint.__module__ == endpoint_module
    assert route.response_model is response_model
    actual_dependencies = [dep.call for dep in route.dependant.dependencies]
    assert actual_dependencies == list(dependency_calls)


def test_forward_routes_imports_auth_router() -> None:
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")

    assert "from forward_bridge.routes_auth import auth_router" in text
    assert "async def handle_login_access_token" not in text
    assert "async def login_access_token" not in text
    _assert_single_api_route(
        "/api/v1/login/access-token",
        "POST",
        endpoint_module="forward_bridge.routes_auth",
        response_model=None,
        dependency_calls=(routes.ensure_enabled, verify_forward_token),
    )
    assert routes.handle_login_access_token is routes_auth.handle_login_access_token
    assert routes.login_access_token is routes_auth.login_access_token


def test_forward_routes_imports_subscription_router() -> None:
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")

    assert "from forward_bridge.routes_subscription import subscription_router" in text
    assert "async def handle_forward_user_subscribe_list" not in text
    assert "async def forward_user_subscribe_list" not in text
    assert "async def handle_forward_subscribe" not in text
    assert "async def forward_subscribe" not in text
    assert "async def handle_forward_unsubscribe" not in text
    assert "async def forward_unsubscribe" not in text
    assert "async def handle_forward_unsubscribe_by_mediaid" not in text
    assert "async def forward_unsubscribe_by_mediaid" not in text
    assert "async def handle_forward_subscribe_status" not in text
    assert "async def forward_subscribe_status" not in text
    _assert_single_api_route(
        "/api/v1/subscribe/user/{username}",
        "GET",
        endpoint_module="forward_bridge.routes_subscription",
        response_model=ForwardDataResponse,
        dependency_calls=(verify_forward_token, routes.ensure_enabled),
    )
    _assert_single_api_route(
        "/api/v1/subscribe/",
        "POST",
        endpoint_module="forward_bridge.routes_subscription",
        response_model=ForwardResponse,
        dependency_calls=(verify_forward_token, routes.ensure_enabled),
    )
    _assert_single_api_route(
        "/api/v1/subscribe/",
        "DELETE",
        endpoint_module="forward_bridge.routes_subscription",
        response_model=ForwardResponse,
        dependency_calls=(verify_forward_token, routes.ensure_enabled),
    )
    _assert_single_api_route(
        "/api/v1/subscribe/media/{mediaid}",
        "DELETE",
        endpoint_module="forward_bridge.routes_subscription",
        response_model=ForwardDataResponse,
        dependency_calls=(verify_forward_token, routes.ensure_enabled),
    )
    _assert_single_api_route(
        "/api/v1/subscribe/media/{mediaid}",
        "GET",
        endpoint_module="forward_bridge.routes_subscription",
        response_model=ForwardDataResponse,
        dependency_calls=(verify_forward_token, routes.ensure_enabled),
    )
    assert routes.handle_forward_user_subscribe_list is routes_subscription.handle_forward_user_subscribe_list
    assert routes.forward_user_subscribe_list is routes_subscription.forward_user_subscribe_list
    assert routes.handle_forward_subscribe is routes_subscription.handle_forward_subscribe
    assert routes.forward_subscribe is routes_subscription.forward_subscribe
    assert routes.handle_forward_unsubscribe is routes_subscription.handle_forward_unsubscribe
    assert routes.forward_unsubscribe is routes_subscription.forward_unsubscribe
    assert routes.handle_forward_unsubscribe_by_mediaid is routes_subscription.handle_forward_unsubscribe_by_mediaid
    assert routes.forward_unsubscribe_by_mediaid is routes_subscription.forward_unsubscribe_by_mediaid
    assert routes.handle_forward_subscribe_status is routes_subscription.handle_forward_subscribe_status
    assert routes.forward_subscribe_status is routes_subscription.forward_subscribe_status


def test_forward_routes_imports_background_jobs() -> None:
    jobs = importlib.import_module("forward_bridge.jobs")
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")

    assert "from forward_bridge.jobs import ensure_sub_job, ensure_unsub_job" in text
    assert "async def _bg_ensure_sub" not in text
    assert "async def _bg_ensure_unsub" not in text
    assert routes.ensure_sub_job is jobs.ensure_sub_job
    assert routes.ensure_unsub_job is jobs.ensure_unsub_job


def test_forward_routes_imports_presenter() -> None:
    presenters = importlib.import_module("forward_bridge.presenters")
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")

    assert "from forward_bridge.presenters import build_forward_response" in text
    assert "def _resp(" not in text
    assert routes._resp is presenters.build_forward_response

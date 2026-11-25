from __future__ import annotations

import asyncio
from typing import Any

from fastapi.testclient import TestClient

from forward_bridge import config as forward_config
from forward_bridge import route_dependencies, routes


def test_forward_bridge_subscription_route_requires_token_and_schedules_background_job(monkeypatch) -> None:
    seen: dict[str, Any] = {
        "ensure_calls": [],
        "task_names": [],
        "register_calls": [],
        "mark_pending": [],
        "claim_pending": [],
        "cancel_task": [],
        "state_started": 0,
        "state_shutdown": 0,
    }

    async def fake_start() -> None:
        seen["state_started"] += 1

    async def fake_shutdown() -> None:
        seen["state_shutdown"] += 1

    async def fake_mark_pending(key, kind: str) -> None:
        seen["mark_pending"].append((key, kind))

    async def fake_claim_pending(key, kind: str) -> bool:
        seen["claim_pending"].append((key, kind))
        return True

    async def fake_register_task(key, kind: str, task) -> None:
        seen["register_calls"].append((key, kind, task))
        await task

    async def fake_cancel_task(key) -> None:
        seen["cancel_task"].append(key)

    async def fake_ensure_sub_job(payload, tmdb_id: int, season: int | None):
        seen["ensure_calls"].append(
            {
                "payload_tmdbid": payload.tmdbid,
                "payload_season": payload.season,
                "tmdb_id": tmdb_id,
                "season": season,
            }
        )

    def fake_create_task_logged(coro, *, name: str, log):
        seen["task_names"].append(name)
        loop = asyncio.get_running_loop()
        task = loop.create_task(coro, name=name)
        return task

    monkeypatch.setattr(route_dependencies, "get_forward_bridge_enabled", lambda: True)
    monkeypatch.setattr(routes, "get_forward_bridge_debug", lambda: False)
    monkeypatch.setattr(forward_config, "get_forward_bridge_token", lambda: "integration-token")
    monkeypatch.setattr(routes._STATE, "start", fake_start)
    monkeypatch.setattr(routes._STATE, "shutdown", fake_shutdown)
    monkeypatch.setattr(routes._STATE, "pending_active", lambda key, kind=None: False)
    monkeypatch.setattr(routes._STATE, "task_kind", lambda key: None)
    monkeypatch.setattr(routes._STATE, "mark_pending", fake_mark_pending)
    monkeypatch.setattr(routes._STATE, "claim_pending", fake_claim_pending)
    monkeypatch.setattr(routes._STATE, "register_task", fake_register_task)
    monkeypatch.setattr(routes._STATE, "cancel_task", fake_cancel_task)
    monkeypatch.setattr(routes._STATE, "clear_pending", lambda key: None)
    monkeypatch.setattr(routes, "ensure_sub_job", fake_ensure_sub_job)
    monkeypatch.setattr(routes, "create_task_logged", fake_create_task_logged)

    with TestClient(routes.app) as client:
        unauthorized = client.post(
            "/api/v1/subscribe/",
            json={"tmdbid": "321", "season": 2, "name": "Demo Show", "type": "tv"},
        )
        assert unauthorized.status_code == 401
        assert unauthorized.json()["detail"] == "invalid or missing forward token"

        accepted = client.post(
            "/api/v1/subscribe/",
            headers={"X-Forward-Token": "integration-token"},
            json={"tmdbid": "321", "season": 2, "name": "Demo Show", "type": "tv"},
        )

        assert accepted.status_code == 200
        assert accepted.json()["ok"] is True
        assert accepted.json()["message"] == "accepted"

    assert seen["state_started"] == 1
    assert seen["state_shutdown"] == 1
    assert seen["mark_pending"] == []
    assert seen["claim_pending"] == [((321, 2, "tv"), "sub")]
    assert seen["task_names"] == ["forward_bg_sub:321:2"]
    assert len(seen["register_calls"]) == 1
    assert seen["register_calls"][0][0] == (321, 2, "tv")
    assert seen["register_calls"][0][1] == "sub"
    assert seen["ensure_calls"] == [
        {
            "payload_tmdbid": "321",
            "payload_season": 2,
            "tmdb_id": 321,
            "season": 2,
        }
    ]


def test_forward_bridge_subscription_route_merges_duplicate_pending_request(monkeypatch) -> None:
    ttl_refreshes: list[tuple[tuple[int, int | None], str]] = []
    register_calls: list[tuple[tuple[int, int | None], str, object]] = []

    async def fake_mark_pending(key, kind: str) -> None:
        ttl_refreshes.append((key, kind))

    async def fake_register_task(key, kind: str, task) -> None:
        register_calls.append((key, kind, task))

    async def fake_start() -> None:
        return None

    async def fake_shutdown() -> None:
        return None

    monkeypatch.setattr(route_dependencies, "get_forward_bridge_enabled", lambda: True)
    monkeypatch.setattr(forward_config, "get_forward_bridge_token", lambda: "integration-token")
    monkeypatch.setattr(routes._STATE, "start", fake_start)
    monkeypatch.setattr(routes._STATE, "shutdown", fake_shutdown)
    monkeypatch.setattr(routes._STATE, "pending_active", lambda key, kind=None: kind == "sub")
    monkeypatch.setattr(routes._STATE, "task_kind", lambda key: "sub")
    monkeypatch.setattr(routes._STATE, "mark_pending", fake_mark_pending)
    monkeypatch.setattr(routes._STATE, "register_task", fake_register_task)

    async def boom_ensure_sub_job(payload, tmdb_id: int, season: int | None):
        raise AssertionError("duplicate pending request should not create a new background job")

    monkeypatch.setattr(routes, "ensure_sub_job", boom_ensure_sub_job)

    with TestClient(routes.app) as client:
        accepted = client.post(
            "/api/v1/subscribe/",
            headers={"X-Forward-Token": "integration-token"},
            json={"tmdbid": "654", "season": 1, "name": "Duplicate Show", "type": "tv"},
        )

    assert accepted.status_code == 200
    assert accepted.json()["ok"] is True
    assert accepted.json()["message"] == "accepted"
    assert ttl_refreshes == [((654, 1, "tv"), "sub")]
    assert register_calls == []


def test_forward_bridge_subscription_route_returns_runtime_policy_fields_when_task_creation_fails(monkeypatch) -> None:
    claim_calls: list[tuple[tuple[int, int | None], str]] = []
    cleared_keys: list[tuple[int, int | None]] = []

    async def fake_start() -> None:
        return None

    async def fake_shutdown() -> None:
        return None

    async def fake_mark_pending(key, kind: str) -> None:
        del key, kind
        return None

    async def fake_claim_pending(key, kind: str) -> bool:
        claim_calls.append((key, kind))
        return True

    async def fake_clear_pending(key) -> None:
        cleared_keys.append(key)

    monkeypatch.setattr(route_dependencies, "get_forward_bridge_enabled", lambda: True)
    monkeypatch.setattr(forward_config, "get_forward_bridge_token", lambda: "integration-token")
    monkeypatch.setattr(routes._STATE, "start", fake_start)
    monkeypatch.setattr(routes._STATE, "shutdown", fake_shutdown)
    monkeypatch.setattr(routes._STATE, "pending_active", lambda key, kind=None: False)
    monkeypatch.setattr(routes._STATE, "task_kind", lambda key: None)
    monkeypatch.setattr(routes._STATE, "mark_pending", fake_mark_pending)
    monkeypatch.setattr(routes._STATE, "claim_pending", fake_claim_pending)
    monkeypatch.setattr(routes._STATE, "clear_pending", fake_clear_pending)
    monkeypatch.setattr(routes, "create_task_logged", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("task scheduling exploded")))

    with TestClient(routes.app) as client:
        response = client.post(
            "/api/v1/subscribe/",
            headers={"X-Forward-Token": "integration-token"},
            json={"tmdbid": "777", "season": 1, "name": "Broken Show", "type": "tv"},
        )

    assert response.status_code == 500
    body = response.json()
    assert claim_calls == [((777, 1, "tv"), "sub")]
    assert cleared_keys == [(777, 1, "tv")]
    assert body["ok"] is False
    assert body["code"] == "forward.bridge.subscribe_task_failed"
    assert body["data"]["detail"] == "task scheduling exploded"
    assert body["data"]["error_code"] == "forward.bridge.subscribe_task_failed"
    assert body["data"]["error_category"] == "integration"
    assert body["data"]["error_class"] == "真故障异常"
    assert body["data"]["handling_semantics"] == "fail-fast"
    assert body["data"]["failure_stage"] == "forward_bridge"


def test_forward_bridge_subscription_route_rejects_non_positive_tmdbid(monkeypatch) -> None:
    async def fake_start() -> None:
        return None

    async def fake_shutdown() -> None:
        return None

    monkeypatch.setattr(route_dependencies, "get_forward_bridge_enabled", lambda: True)
    monkeypatch.setattr(forward_config, "get_forward_bridge_token", lambda: "integration-token")
    monkeypatch.setattr(routes._STATE, "start", fake_start)
    monkeypatch.setattr(routes._STATE, "shutdown", fake_shutdown)
    monkeypatch.setattr(routes, "create_task_logged", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("must not schedule invalid tmdbid")))

    with TestClient(routes.app) as client:
        response = client.post(
            "/api/v1/subscribe/",
            headers={"X-Forward-Token": "integration-token"},
            json={"tmdbid": "0", "season": 1, "name": "Invalid Show", "type": "tv"},
        )

    assert response.status_code == 422
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "INVALID_TMDBID"
    assert "positive" in body["data"]["detail"]


def test_forward_bridge_subscription_route_rejects_minus_one_tmdbid(monkeypatch) -> None:
    async def fake_start() -> None:
        return None

    async def fake_shutdown() -> None:
        return None

    monkeypatch.setattr(route_dependencies, "get_forward_bridge_enabled", lambda: True)
    monkeypatch.setattr(forward_config, "get_forward_bridge_token", lambda: "integration-token")
    monkeypatch.setattr(routes._STATE, "start", fake_start)
    monkeypatch.setattr(routes._STATE, "shutdown", fake_shutdown)
    monkeypatch.setattr(routes, "create_task_logged", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("must not schedule invalid tmdbid")))

    with TestClient(routes.app) as client:
        response = client.post(
            "/api/v1/subscribe/",
            headers={"X-Forward-Token": "integration-token"},
            json={"tmdbid": "-1", "season": 1, "name": "Invalid Show", "type": "tv"},
        )

    assert response.status_code == 422
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "INVALID_TMDBID"
    assert "positive" in body["data"]["detail"]


def test_forward_bridge_unsubscribe_route_returns_runtime_policy_fields_when_task_creation_fails(monkeypatch) -> None:
    claim_calls: list[tuple[tuple[int, int | None], str]] = []
    cleared_keys: list[tuple[int, int | None]] = []

    async def fake_start() -> None:
        return None

    async def fake_shutdown() -> None:
        return None

    async def fake_mark_pending(key, kind: str) -> None:
        assert key == (888, 2, "tv")
        assert kind == "unsub"

    async def fake_claim_pending(key, kind: str) -> bool:
        claim_calls.append((key, kind))
        return True

    async def fake_clear_pending(key) -> None:
        cleared_keys.append(key)

    monkeypatch.setattr(route_dependencies, "get_forward_bridge_enabled", lambda: True)
    monkeypatch.setattr(forward_config, "get_forward_bridge_token", lambda: "integration-token")
    monkeypatch.setattr(routes._STATE, "start", fake_start)
    monkeypatch.setattr(routes._STATE, "shutdown", fake_shutdown)
    monkeypatch.setattr(routes._STATE, "pending_active", lambda key, kind=None: False)
    monkeypatch.setattr(routes._STATE, "task_kind", lambda key: None)
    monkeypatch.setattr(routes._STATE, "mark_pending", fake_mark_pending)
    monkeypatch.setattr(routes._STATE, "claim_pending", fake_claim_pending)
    monkeypatch.setattr(routes._STATE, "clear_pending", fake_clear_pending)
    monkeypatch.setattr(routes, "create_task_logged", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("unsubscribe scheduling exploded")))

    with TestClient(routes.app) as client:
        response = client.request(
            "DELETE",
            "/api/v1/subscribe/",
            headers={"X-Forward-Token": "integration-token"},
            json={"tmdbid": "888", "season": 2, "name": "Broken Show", "type": "tv"},
        )

    assert response.status_code == 500
    assert claim_calls == [((888, 2, "tv"), "unsub")]
    assert cleared_keys == [(888, 2, "tv")]
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "forward.bridge.unsubscribe_task_failed"
    assert body["data"]["detail"] == "unsubscribe scheduling exploded"
    assert body["data"]["error_code"] == "forward.bridge.unsubscribe_task_failed"
    assert body["data"]["error_category"] == "integration"
    assert body["data"]["error_class"] == "真故障异常"
    assert body["data"]["handling_semantics"] == "fail-fast"
    assert body["data"]["failure_stage"] == "forward_bridge"


def test_forward_bridge_unsubscribe_route_rejects_non_positive_tmdbid(monkeypatch) -> None:
    async def fake_start() -> None:
        return None

    async def fake_shutdown() -> None:
        return None

    monkeypatch.setattr(route_dependencies, "get_forward_bridge_enabled", lambda: True)
    monkeypatch.setattr(forward_config, "get_forward_bridge_token", lambda: "integration-token")
    monkeypatch.setattr(routes._STATE, "start", fake_start)
    monkeypatch.setattr(routes._STATE, "shutdown", fake_shutdown)
    monkeypatch.setattr(routes, "create_task_logged", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("must not schedule invalid tmdbid")))

    with TestClient(routes.app) as client:
        response = client.request(
            "DELETE",
            "/api/v1/subscribe/",
            headers={"X-Forward-Token": "integration-token"},
            json={"tmdbid": "-5", "season": 2, "name": "Invalid Show", "type": "tv"},
        )

    assert response.status_code == 422
    body = response.json()
    assert body["ok"] is False
    assert body["code"] == "INVALID_TMDBID"
    assert "positive" in body["data"]["detail"]

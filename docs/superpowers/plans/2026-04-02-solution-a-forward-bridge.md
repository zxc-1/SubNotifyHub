# Solution A Forward Bridge Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `forward_bridge/routes.py` 里的 auth、subscription、jobs、presenter 责任拆开，让主 routes 文件只保留 router 装配。

**Architecture:** 本计划只处理 forward bridge 域。`PR-A7` 先拆 auth / subscription routers，`PR-A8` 再拆后台 jobs 与 response presenter。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, FastAPI, pytest, forward properties tests
**Execution Environment:** 先在仓库根目录执行 `python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文所有 `python3 -m pytest -q ...` 与 `python3 - <<'PY'` 命令都默认在这个已激活的 Python 3.12 dev 环境里运行，不要直接用系统默认 `python3`。

---

## File Map

- Modify: `forward_bridge/routes.py`
- Create: `forward_bridge/routes_auth.py`
- Create: `forward_bridge/routes_subscription.py`
- Create: `forward_bridge/jobs.py`
- Create: `forward_bridge/presenters.py`
- Create: `tests/unit/test_forward_bridge_route_split.py`

### Task 1: PR-A7 抽出 auth routes

**Files:**
- Modify: `forward_bridge/routes.py`
- Create: `forward_bridge/routes_auth.py`
- Create: `tests/unit/test_forward_bridge_route_split.py`

- [ ] **Step 1: 写失败测试，锁定 `login_access_token` 与 `handle_login_access_token` 不再留在主 routes**

```python
from pathlib import Path


def test_forward_routes_imports_auth_router() -> None:
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")
    assert "from forward_bridge.routes_auth import auth_router" in text
    assert "async def handle_login_access_token" not in text
    assert "async def login_access_token" not in text
```

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `python3 -m pytest -q tests/unit/test_forward_bridge_route_split.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# forward_bridge/routes_auth.py
from fastapi import APIRouter, Request

auth_router = APIRouter()


async def _handle_login_access_token_impl(request: Request, username: str, password: str) -> JSONResponse:
    base = get_mediahelp_base()
    if not base:
        raise HTTPException(status_code=503, detail="MEDIAHELP_BASE is not set (forward-bridge enabled)")
    if not username or not password:
        return JSONResponse(_resp(False, "username or password empty", code="USERNAME_OR_PASSWORD_EMPTY"), status_code=422)
    ok = await login_mediahelp(username, password)
    if not ok:
        return JSONResponse(_resp(False, "login to MediaHelp failed", code="MEDIAHELP_LOGIN_FAILED"), status_code=401)
    await asyncio.to_thread(persist_mediahelp_token_to_env, source="forward_test_login")
    await refresh_sub_cache(force=True)
    return JSONResponse({"access_token": "forward-mediahelp-bridge", "token_type": "bearer", "ok": True, "msg": "ok", "data": {}}, status_code=200)


@auth_router.post("/login/access-token")
async def handle_login_access_token(request: Request):
    form = await request.form()
    username = (form.get("username") or "").strip()
    password = (form.get("password") or "").strip()
    return await _handle_login_access_token_impl(request=request, username=username, password=password)


@auth_router.post("/access-token")
async def login_access_token(request: Request):
    return await handle_login_access_token(request)


# forward_bridge/routes.py
from forward_bridge.routes_auth import auth_router
router.include_router(auth_router)
```

把 auth 路由相关 import 一并迁到 `routes_auth.py`，主文件只保留 `include_router(...)`。

- [ ] **Step 4: 复跑 auth 定向回归**

Run: `python3 -m pytest -q tests/unit/test_forward_bridge_route_split.py tests/property/test_forward_properties.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add forward_bridge/routes.py forward_bridge/routes_auth.py tests/unit/test_forward_bridge_route_split.py
git commit -m "refactor: extract forward bridge auth routes"
```

### Task 2: PR-A7 抽出 subscription routes

**Files:**
- Modify: `forward_bridge/routes.py`
- Create: `forward_bridge/routes_subscription.py`
- Modify: `tests/unit/test_forward_bridge_route_split.py`

- [ ] **Step 1: 写失败测试，锁定 subscribe/unsubscribe handler 不再留在主 routes**

```python
from pathlib import Path


def test_forward_routes_imports_subscription_router() -> None:
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")
    assert "from forward_bridge.routes_subscription import subscription_router" in text
    assert "async def handle_forward_subscribe" not in text
    assert "async def handle_forward_unsubscribe" not in text
```

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `python3 -m pytest -q tests/unit/test_forward_bridge_route_split.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# forward_bridge/routes_subscription.py
from fastapi import APIRouter

subscription_router = APIRouter()


async def _handle_forward_user_subscribe_list_impl(username: str, refresh: bool = False) -> JSONResponse:
    await refresh_sub_cache(force=bool(refresh))
    items = []
    for tmdb_id, entry in get_subscriptions_snapshot().items():
        items.append(
            {
                "tmdb_id": tmdb_id,
                "name": entry.get("name"),
                "uuid": entry.get("uuid"),
                "cron": entry.get("cron"),
                "selected_seasons": entry.get("selected_seasons") or [],
                "full_season": not bool(entry.get("selected_seasons") or []),
            }
        )
    return JSONResponse(_resp(True, data=items), status_code=200)


@subscription_router.get("/users/{username}/subscriptions")
async def handle_forward_user_subscribe_list(username: str, refresh: bool = False):
    return await _handle_forward_user_subscribe_list_impl(username=username, refresh=refresh)


async def _handle_forward_subscribe_impl(payload: ForwardSubscribePayload) -> JSONResponse:
    tmdb_id = int(payload.tmdb_id)
    season = payload.season
    await _STATE.mark_pending(_pending_key(tmdb_id, season), kind="sub")
    create_task_logged(ensure_sub_job(payload, tmdb_id, season), name="forward_subscribe", log=biz)
    return JSONResponse(_resp(True, "accepted", {"tmdb_id": tmdb_id, "season": season}), status_code=202)


@subscription_router.post("/subscribe")
async def handle_forward_subscribe(payload: ForwardSubscribePayload):
    return await _handle_forward_subscribe_impl(payload)
```

同一轮里一并迁 `handle_forward_unsubscribe(...)`、`handle_forward_unsubscribe_by_mediaid(...)`、`handle_forward_subscribe_status(...)`，但不要动它们的 URL / payload 契约。

- [ ] **Step 4: 复跑 subscription 回归**

Run: `python3 -m pytest -q tests/unit/test_forward_bridge_route_split.py tests/property/test_forward_properties.py tests/contract/test_forward_bridge_legacy_attr_boundary.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add forward_bridge/routes.py forward_bridge/routes_subscription.py tests/unit/test_forward_bridge_route_split.py
git commit -m "refactor: extract forward bridge subscription routes"
```

### Task 3: PR-A8 抽出后台 jobs

**Files:**
- Modify: `forward_bridge/routes.py`
- Create: `forward_bridge/jobs.py`
- Modify: `tests/unit/test_forward_bridge_route_split.py`

- [ ] **Step 1: 写失败测试，锁定 `_bg_ensure_sub` / `_bg_ensure_unsub` 不再留在主 routes**

```python
from pathlib import Path


def test_forward_routes_imports_background_jobs() -> None:
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")
    assert "from forward_bridge.jobs import ensure_sub_job, ensure_unsub_job" in text
    assert "async def _bg_ensure_sub" not in text
    assert "async def _bg_ensure_unsub" not in text
```

- [ ] **Step 2: 跑定向测试确认会红**

Run: `python3 -m pytest -q tests/unit/test_forward_bridge_route_split.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# forward_bridge/jobs.py
from __future__ import annotations

from typing import Optional


async def ensure_sub_job(payload: ForwardSubscribePayload, tmdb_id: int, season: Optional[int]) -> None:
    key = _pending_key(tmdb_id, season)
    ok, detail = await ensure_mediahelp_subscription_from_payload(payload)
    if not ok:
        await _STATE.clear_pending(key)
        await notify_mediahelp("forward_subscribe_failed", {"tmdb_id": tmdb_id, "season": season, "detail": detail})
        return
    create_task_logged(refresh_sub_cache(force=True), name="refresh_sub_cache", log=biz)
    await _STATE.clear_pending(key)


async def ensure_unsub_job(tmdb_id: int, season: Optional[int]) -> None:
    key = _pending_key(tmdb_id, season)
    if season is not None:
        result = await unsubscribe_with_season(int(tmdb_id), int(season))
        ok = bool(result.get("ok"))
        detail = result.get("detail") or result.get("message") or ""
    else:
        ok, detail = await mh_delete_subscription(int(tmdb_id))
    if not ok:
        await _STATE.clear_pending(key)
        await notify_mediahelp("forward_unsubscribe_failed", {"tmdb_id": tmdb_id, "season": season, "detail": detail})
        return
    create_task_logged(refresh_sub_cache(force=True), name="refresh_sub_cache", log=biz)
    await _STATE.clear_pending(key)
```

`routes.py` 只负责 `create_task_logged(...)` 或等价调度调用，不再直接拥有后台任务实现。

- [ ] **Step 4: 复跑 forward job 相关回归**

Run: `python3 -m pytest -q tests/unit/test_forward_bridge_route_split.py tests/property/test_forward_properties.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add forward_bridge/routes.py forward_bridge/jobs.py tests/unit/test_forward_bridge_route_split.py
git commit -m "refactor: extract forward bridge background jobs"
```

### Task 4: PR-A8 抽出 response presenter 并薄化 root routes

**Files:**
- Modify: `forward_bridge/routes.py`
- Create: `forward_bridge/presenters.py`
- Modify: `tests/unit/test_forward_bridge_route_split.py`

- [ ] **Step 1: 写失败测试，锁定 `_resp(...)` 不再留在主 routes**

```python
from pathlib import Path


def test_forward_routes_imports_presenter() -> None:
    text = Path("forward_bridge/routes.py").read_text(encoding="utf-8")
    assert "from forward_bridge.presenters import build_forward_response" in text
    assert "def _resp(" not in text
```

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `python3 -m pytest -q tests/unit/test_forward_bridge_route_split.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# forward_bridge/presenters.py
from __future__ import annotations

from typing import Any


def build_forward_response(ok: bool, message: str = "", data: Any | None = None, *, code: str | None = None) -> dict[str, Any]:
    trace_id = ""
    try:
        trace_id = get_trace_id()
    except (AttributeError, ValueError) as e:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：获取 trace_id 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            原因=type(e).__name__,
        )
    base = dict(ok=bool(ok), message=str(message or ""), trace_id=trace_id)
    if code:
        base["code"] = str(code)
    return ForwardDataResponse(**base, data=data).model_dump() if data is not None else ForwardResponse(**base).model_dump()
```

主 `routes.py` 最终只保留 router include、enabled check 和对 jobs/presenter 的调用。

- [ ] **Step 4: 复跑 forward 全量相关回归**

Run: `python3 -m pytest -q tests/unit/test_forward_bridge_route_split.py tests/property/test_forward_properties.py tests/unit/test_unified_config_api.py tests/contract/test_forward_bridge_legacy_attr_boundary.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add forward_bridge/routes.py forward_bridge/presenters.py tests/unit/test_forward_bridge_route_split.py
git commit -m "refactor: extract forward bridge presenter and thin routes"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版每个 PR 只有一个大 Task，route / jobs / presenter 一锅端。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。
- Iteration 3 (`2026-04-03`): Approved，统一补齐 Python 3.12 dev 环境前置与 buildability 约束后，active plan set reviewer 已确认无新的阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-forward-bridge.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。

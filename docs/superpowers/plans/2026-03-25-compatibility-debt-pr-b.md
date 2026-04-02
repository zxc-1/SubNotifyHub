# Compatibility Debt PR-B Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 收口 `CD-001 + CD-003`，把 `forward_bridge` 的旧 `/api/v1/*` 路由入口改为薄委托，并锁定 legacy token 属性只能留在 `forward_bridge.http_client` facade 中。

**Architecture:** 不改变对外 `/api/v1/*` 契约，不新增新路由，不碰 schema。实现上把 [forward_bridge/routes.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/forward_bridge/routes.py) 中每个公开路由对应的真实处理逻辑提取成 canonical handler，装饰器路由函数只做参数接收和委托；同时把 `subscription/execute` 这类 `v1` 路径构造收口到 [forward_bridge/mh_api.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/forward_bridge/mh_api.py)，并补测试锁住“旧入口薄化”“legacy attr 不得被主干直接引用”这两个约束。

**Tech Stack:** Python 3.12, FastAPI, pytest, ruff, rg, existing forward_bridge modules

---

### Task 1: 为路由薄委托先写失败测试

**Files:**
- Create: `tests/unit/test_forward_bridge_route_delegation_prb.py`
- Reference: `forward_bridge/routes.py`

- [ ] **Step 1: 写 `login_access_token` 薄委托失败测试**

```python
import asyncio
from unittest.mock import AsyncMock, MagicMock

from forward_bridge import routes


def run_async(coro):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def test_login_access_token_delegates_to_canonical_handler(monkeypatch):
    request = MagicMock()
    sentinel = {"ok": True, "message": "delegated"}
    handler = AsyncMock(return_value=sentinel)
    monkeypatch.setattr(routes, "handle_login_access_token", handler)

    result = run_async(routes.login_access_token(request))

    assert result is sentinel
    handler.assert_awaited_once_with(request)
```

- [ ] **Step 2: 运行单测确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_route_delegation_prb.py -k login_access_token_delegates`
Expected: FAIL，原因是 `routes` 里还没有 `handle_login_access_token`

- [ ] **Step 3: 再写其余 5 个公开路由的薄委托测试**

覆盖以下函数：

- `forward_user_subscribe_list`
- `forward_subscribe`
- `forward_unsubscribe`
- `forward_unsubscribe_by_mediaid`
- `forward_subscribe_status`

每个测试只断言一件事：公开路由函数把原参数 그대로委托给对应 canonical handler。

- [ ] **Step 4: 运行整组路由薄委托测试，确认仍是红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_route_delegation_prb.py`
Expected: FAIL，失败点集中在 canonical handler 尚未定义

### Task 2: 为 legacy attr 边界先写失败测试

**Files:**
- Create: `tests/contract/test_forward_bridge_legacy_attr_boundary.py`
- Reference: `forward_bridge/http_client.py`
- Reference: `forward_bridge/auth_state.py`

- [ ] **Step 1: 写 contract 测试，禁止主干直接从 `forward_bridge.http_client` 读取 legacy attr**

```python
from pathlib import Path
import re

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = (
    "MEDIAHELP_TOKEN",
    "MEDIAHELP_TOKEN_TIME",
    "MEDIAHELP_LOGIN_USERNAME",
    "MEDIAHELP_LOGIN_PASSWORD",
)


def test_forward_bridge_internal_modules_do_not_import_legacy_http_client_attrs():
    offenders = []
    for path in (PROJECT_ROOT / "forward_bridge").glob("*.py"):
        if path.name == "http_client.py":
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for token in FORBIDDEN:
            if re.search(rf"http_client\\.{token}\\b", text) or re.search(rf"from\\s+\\.http_client\\s+import .*\\b{token}\\b", text):
                offenders.append(path.name)
                break
    assert not offenders, offenders
```

- [ ] **Step 2: 运行 contract 测试确认先红或至少具备锁门价值**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_forward_bridge_legacy_attr_boundary.py`
Expected: 如果当前已有违规则 FAIL；如果已经无违规则 PASS，但这一步仍保留，因为它先于生产代码存在，满足 TDD 的锁门价值

- [ ] **Step 3: 如果 contract 已经绿，补一条更具体的 facade 约束**

增加断言：

- `forward_bridge/http_client.py` 必须继续声明 `__getattr__`
- 其他 `forward_bridge/*.py` 不得定义这些 legacy attr 常量

- [ ] **Step 4: 再跑 contract 测试**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_forward_bridge_legacy_attr_boundary.py`
Expected: PASS

### Task 3: 最小实现 canonical handler，让旧路由变薄

**Files:**
- Modify: `forward_bridge/routes.py`
- Test: `tests/unit/test_forward_bridge_route_delegation_prb.py`

- [ ] **Step 1: 在 `routes.py` 中声明 6 个 canonical handler**

新增函数名：

- `handle_login_access_token`
- `handle_forward_user_subscribe_list`
- `handle_forward_subscribe`
- `handle_forward_unsubscribe`
- `handle_forward_unsubscribe_by_mediaid`
- `handle_forward_subscribe_status`

签名与原公开路由保持一致。

- [ ] **Step 2: 把原公开路由函数改为单行或极薄委托**

示例目标形态：

```python
@app.post("/api/v1/login/access-token", ...)
async def login_access_token(request: Request):
    return await handle_login_access_token(request)
```

要求：

- decorator 不动
- 路由函数名不动
- 原业务逻辑整体下沉到 canonical handler

- [ ] **Step 3: 运行薄委托测试确认转绿**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_route_delegation_prb.py`
Expected: PASS

- [ ] **Step 4: 运行 forward_bridge 既有配置相关回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_unified_config_api.py tests/property/test_unified_config_properties.py tests/property/test_forward_properties.py`
Expected: PASS

- [ ] **Step 5: 如测试失败，仅做最小修复**

允许修复范围：

- `forward_bridge/routes.py`
- 新增测试文件

不允许顺手改：

- `tg_bot/storage/*`
- `notifier/*`
- `settings/*`

### Task 4: 收口 `subscription/execute` 的 `v1` 路径构造

**Files:**
- Modify: `forward_bridge/mh_api.py`
- Modify: `forward_bridge/endpoints.py`
- Test: `tests/unit/test_forward_bridge_route_delegation_prb.py`

- [ ] **Step 1: 先写一个最小测试锁定 execute URL 构造走共享 helper**

在 `tests/unit/test_forward_bridge_route_delegation_prb.py` 新增测试，断言：

- monkeypatch `forward_bridge.endpoints` 中从 `mh_api` 导入的 execute URL helper
- `mh_execute_subscription("demo")` 会调用这个 helper，而不是自己硬拼 `"/api/v1/subscription/..."`

- [ ] **Step 2: 运行这条测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_route_delegation_prb.py -k execute`
Expected: FAIL，因为共享 helper 尚未存在或尚未被使用

- [ ] **Step 3: 在 `mh_api.py` 增加 execute URL helper**

建议新增：

```python
def build_subscription_execute_url(uuid: str) -> str:
    return _mh_url(f"/api/v1/subscription/{uuid}/execute")
```

- [ ] **Step 4: 在 `endpoints.py` 改用共享 helper**

目标：`mh_execute_subscription()` 不再自己直接拼接 `"/api/v1/subscription/{uuid}/execute"`

- [ ] **Step 5: 跑 execute 测试和相关回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_route_delegation_prb.py -k execute`
Expected: PASS

### Task 5: 做 PR-B 收尾校验

**Files:**
- Modify: `docs/compatibility-debt-evidence-pr-a.md`
- Modify: `docs/compatibility-debt-ledger.md`
- Modify: `forward_bridge/routes.py`
- Modify: `forward_bridge/mh_api.py`
- Modify: `forward_bridge/endpoints.py`
- Create: `tests/unit/test_forward_bridge_route_delegation_prb.py`
- Create: `tests/contract/test_forward_bridge_legacy_attr_boundary.py`

- [ ] **Step 1: 回填 PR-A 证据附录中的已解问题**

在 [docs/compatibility-debt-evidence-pr-a.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/compatibility-debt-evidence-pr-a.md) 对 `CD-001`、`CD-003` 补一行：

- `PR-B 已将公开路由薄化为 canonical handler 委托`
- `PR-B 已新增 contract，锁定 legacy attr 只允许留在 facade`

- [ ] **Step 2: 回填主台账的当前动作**

把 `CD-001`、`CD-003` 的 `当前证据` 或 `推荐动作` 追加一句：

- `PR-B 已落地薄委托 / contract 锁门`

- [ ] **Step 3: 运行本轮最小验证集合**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_forward_bridge_route_delegation_prb.py \
  tests/contract/test_forward_bridge_legacy_attr_boundary.py \
  tests/unit/test_unified_config_api.py \
  tests/property/test_unified_config_properties.py \
  tests/property/test_forward_properties.py
```

Expected: PASS

- [ ] **Step 4: 对改动文件跑定向 ruff**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  forward_bridge/routes.py \
  forward_bridge/mh_api.py \
  forward_bridge/endpoints.py \
  tests/unit/test_forward_bridge_route_delegation_prb.py \
  tests/contract/test_forward_bridge_legacy_attr_boundary.py
```

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add \
  forward_bridge/routes.py \
  forward_bridge/mh_api.py \
  forward_bridge/endpoints.py \
  tests/unit/test_forward_bridge_route_delegation_prb.py \
  tests/contract/test_forward_bridge_legacy_attr_boundary.py \
  docs/compatibility-debt-evidence-pr-a.md \
  docs/compatibility-debt-ledger.md \
  docs/superpowers/plans/2026-03-25-compatibility-debt-pr-b.md
git commit -m "refactor: thin forward bridge legacy routes"
```

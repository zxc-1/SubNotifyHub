# Crawler Run Handler Follow-Ups Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 串行收口 `services/crawler/run_handlers.py` 中的 `run_plan_once` 与 `test_115` 两个后续热点，让异常语义、cookie 解析边界和 cloud115 probe 调用链都可测试、可回滚、可审计。

**Architecture:** 第一刀只处理 `run_plan_once` 的 transport 异常语义，在 `crawler.runtime` 暴露显式“计划不存在”异常，并由 handler 显式映射到 HTTP 404 / 500。第二刀再处理 `test_115` 的输入解析与 probe 编排边界，在 `run_handlers.py` 抽 cookie 解析 helper，并让 `services.cloud115.usecases` 只接收“已解析 cookie”这一个输入。两个任务共享 `services/crawler/run_handlers.py` 写集，所以实现、review、验证都必须严格串行。

**Tech Stack:** Python 3.12、FastAPI `HTTPException`、pytest、monkeypatch、`uv`

---

## Working Agreements

- 本计划只覆盖 [2026-04-05-crawler-run-handler-followups-design.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/docs/superpowers/specs/2026-04-05-crawler-run-handler-followups-design.md) 中已批准的两个后续热点。
- `services/crawler/run_handlers.py::run_plan_once` 仍保留 broad-exception baseline；本计划禁止修改 [broad_exception_paths.txt](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tools/baselines/broad_exception_paths.txt) 中该条目。
- 允许并行的只有只读分析、文档评审和结果整理；两个实现任务都不得并行派发 implementer。
- 每一刀都必须走：`implementer -> spec review -> code quality review -> fresh verification -> commit`。
- fresh verification 由主代理在 reviewer 全部通过后重新执行，未重新跑验证前不得宣称“完成”。

## File Map

- Modify: [services/crawler/run_handlers.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/services/crawler/run_handlers.py)
  - `run_plan_once`：别名导入 runtime 函数，显式映射 `HTTPException / PlanNotFound / Exception`
  - `test_115`：抽 `_resolve_test_115_cookie(...)`，让主函数只保留边界编排
- Modify: [crawler/runtime.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/crawler/runtime.py)
  - 为 `run_plan_once` 提供显式“计划不存在”异常，替代裸 `ValueError`
- Modify: [services/cloud115/usecases.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/services/cloud115/usecases.py)
  - 新增“显式 cookie probe”内部 helper，供 `Cloud115Usecase.test_cookie(cookie=...)` 调用
  - 保留模块级无参 `test_cookie()` 兼容 wrapper，继续服务现有 admin route 调用点
  - 锁定显式 cookie probe 链只使用“已解析 cookie”，不在内部重复做 env/settings fallback
- Modify: [tests/unit/test_crawler_admin_handlers_pr10.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tests/unit/test_crawler_admin_handlers_pr10.py)
  - 补 `CrawlerAdminUsecase.run_plan_once()` delegation test
  - 补 `CrawlerAdminUsecase.test_115()` delegation test
- Create: [tests/unit/test_crawler_run_handlers_run_plan_once.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tests/unit/test_crawler_run_handlers_run_plan_once.py)
  - 直接锁住 `run_plan_once` handler 的成功、404、500 和 `HTTPException` 直通
- Create: [tests/unit/test_crawler_run_handlers_115.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tests/unit/test_crawler_run_handlers_115.py)
  - 直接锁住 `test_115` 的 cookie 优先级、缺参错误和 probe 委托
- Create: [tests/unit/test_cloud115_usecases_test_cookie.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tests/unit/test_cloud115_usecases_test_cookie.py)
  - 直接打 `Cloud115Usecase.test_cookie(cookie=...)` 真实调用链，防止签名失配与 fallback 回流
- Read Only Reference: [tests/unit/test_crawler_runs_endpoints_pr2.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tests/unit/test_crawler_runs_endpoints_pr2.py)
- Read Only Reference: [tests/unit/test_crawler_admin_chains_pr123.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tests/unit/test_crawler_admin_chains_pr123.py)
- Read Only Reference: [admin/routes_config.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/admin/routes_config.py)
- Read Only Reference: [admin/routes_cloud115.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/admin/routes_cloud115.py)

## Task 1: `run_plan_once` 异常语义收口

**Files:**
- Modify: [crawler/runtime.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/crawler/runtime.py)
- Modify: [services/crawler/run_handlers.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/services/crawler/run_handlers.py)
- Modify: [tests/unit/test_crawler_admin_handlers_pr10.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tests/unit/test_crawler_admin_handlers_pr10.py)
- Create: [tests/unit/test_crawler_run_handlers_run_plan_once.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tests/unit/test_crawler_run_handlers_run_plan_once.py)

- [ ] **Step 1: 写 direct handler 红测，锁住 4 条 transport 语义**

```python
@pytest.mark.asyncio
async def test_run_plan_once_maps_plan_not_found_to_404(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.runtime as crawler_runtime
    import services.crawler.run_handlers as run_handlers

    plan_not_found_error = getattr(crawler_runtime, "PlanNotFoundError", RuntimeError)

    async def _fake_run_plan_once(_state: Any, *, plan_id: str) -> dict[str, Any]:
        raise plan_not_found_error(plan_id)

    monkeypatch.setattr(crawler_runtime, "run_plan_once", _fake_run_plan_once)

    with pytest.raises(HTTPException) as exc_info:
        await run_handlers.run_plan_once(request=_make_request(), plan_id="missing", resp_ok=_resp_ok)

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["error"] == "plan_not_found"
```

同文件还要补：
- 成功 path：`resp_ok` 收到 runtime 返回值
- `HTTPException` 直通
- 未知异常继续映射为 `plan_run_once_failed` 500

- [ ] **Step 2: 在 `test_crawler_admin_handlers_pr10.py` 补 usecase delegation 红测**

```python
@pytest.mark.asyncio
async def test_run_plan_once_delegates_to_run_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.run_handlers as run_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return {"ok": True, "data": {"delegated": "run_plan_once"}}

    monkeypatch.setattr(run_handlers, "run_plan_once", _fake_handler)
    resp = await uc.run_plan_once(plan_id="plan-404")

    assert resp["data"]["delegated"] == "run_plan_once"
    assert seen["plan_id"] == "plan-404"
    assert seen["request"] is request
```

- [ ] **Step 3: 运行红测，确认当前实现确实缺 `PlanNotFound -> 404` 语义**

Run:

```bash
uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_run_handlers_run_plan_once.py tests/unit/test_crawler_admin_handlers_pr10.py -k 'run_plan_once' -q
```

Expected:
- `test_crawler_run_handlers_run_plan_once.py` 至少有 1 条失败，失败点是当前 handler 只能统一抛 500
- delegation test 通过或失败都行，但必须记录实际现象

- [ ] **Step 4: 做最小实现，显式区分“计划不存在”和“未知错误”**

实现要求：
- 在 `crawler/runtime.py` 中新增显式异常，例如：

```python
class PlanNotFoundError(RuntimeError):
    """`run_plan_once` 在计划不存在时抛出的显式异常。"""
```

- `run_plan_once(...)` 读取不到计划时改为：

```python
if not plan:
    raise PlanNotFoundError(str(plan_id))
```

- 在 `services/crawler/run_handlers.py` 中避免同名遮蔽：

```python
from crawler import runtime as crawler_runtime
```

或等价 helper 包装，但最终行为必须满足：
- `HTTPException`：原样抛出
- `PlanNotFoundError`：抛 404，`detail["error"] == "plan_not_found"`
- 其他异常：继续抛 500，`detail["error"] == "plan_run_once_failed"`

- [ ] **Step 5: 跑绿新增测试**

Run:

```bash
uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_run_handlers_run_plan_once.py tests/unit/test_crawler_admin_handlers_pr10.py -k 'run_plan_once' -q
```

Expected:
- 目标测试全部通过

- [ ] **Step 6: 跑 characterization + baseline 守卫，确认没有顺手把别的东西打歪**

Run:

```bash
uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_runs_endpoints_pr2.py tests/unit/test_crawler_admin_chains_pr123.py -k 'run_once' -q
```

Run:

```bash
uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/contract/test_no_broad_exception_outside_boundaries.py -q
```

Run:

```bash
git diff --check
```

Expected:
- 端到端链路相关定向测试通过
- broad-exception contract 继续通过，且不需要修改 baseline 文件
- `git diff --check` 无格式错误

- [ ] **Step 7: 等待双 reviewer + fresh verification 通过后再提交**

Commit:

```bash
git add crawler/runtime.py services/crawler/run_handlers.py tests/unit/test_crawler_run_handlers_run_plan_once.py tests/unit/test_crawler_admin_handlers_pr10.py
git commit -m "refactor(crawler): 收口 run_plan_once 异常语义边界"
```

## Task 2: `test_115` 输入解析与 probe 调用链收口

**Files:**
- Modify: [services/crawler/run_handlers.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/services/crawler/run_handlers.py)
- Modify: [services/cloud115/usecases.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/services/cloud115/usecases.py)
- Modify: [tests/unit/test_crawler_admin_handlers_pr10.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tests/unit/test_crawler_admin_handlers_pr10.py)
- Create: [tests/unit/test_crawler_run_handlers_115.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tests/unit/test_crawler_run_handlers_115.py)
- Create: [tests/unit/test_cloud115_usecases_test_cookie.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/tests/unit/test_cloud115_usecases_test_cookie.py)

- [ ] **Step 1: 写 direct handler 红测，先把 cookie 解析边界钉住**

```python
@pytest.mark.asyncio
async def test_test_115_prefers_explicit_cookie_over_env(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.cloud115.usecases as cloud115_usecases
    import services.crawler.run_handlers as run_handlers

    seen: dict[str, Any] = {}

    class DummyUsecase:
        def __init__(self, request: Any) -> None:
            self.request = request

        async def test_cookie(self, *, cookie: str) -> dict[str, Any]:
            seen["cookie"] = cookie
            return {"ok": True, "cookie": cookie}

    monkeypatch.setattr(cloud115_usecases, "Cloud115Usecase", DummyUsecase)
    monkeypatch.setenv("CLOUD115_COOKIE", "env-cookie")

    result = await run_handlers.test_115(
        request=_make_request(),
        cookie=" explicit-cookie ",
        resp_err=_resp_err,
    )

    assert seen["cookie"] == "explicit-cookie"
    assert result == {"ok": True, "cookie": "explicit-cookie"}
```

同文件还要补：
- 空入参时读取 `CLOUD115_COOKIE`
- 显式 cookie 和 env 都为空时返回 `MISSING_COOKIE`
- probe 结果原样透传

- [ ] **Step 2: 在 `test_crawler_admin_handlers_pr10.py` 补 `CrawlerAdminUsecase.test_115()` delegation 红测**

```python
@pytest.mark.asyncio
async def test_test_115_delegates_to_run_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.run_handlers as run_handlers

    request = _make_request()
    uc = CrawlerAdminUsecase(request)
    seen: dict[str, Any] = {}

    async def _fake_handler(**kwargs: Any) -> dict[str, Any]:
        seen.update(kwargs)
        return {"ok": True, "data": {"delegated": "test_115"}}

    monkeypatch.setattr(run_handlers, "test_115", _fake_handler)
    resp = await uc.test_115("cookie-1")

    assert resp["data"]["delegated"] == "test_115"
    assert seen["cookie"] == "cookie-1"
    assert seen["request"] is request
```

- [ ] **Step 3: 写 service-level 红测，直接锁住 `Cloud115Usecase.test_cookie(cookie=...)` 真实调用链**

```python
@pytest.mark.asyncio
async def test_cloud115_usecase_test_cookie_uses_explicit_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.cloud115 import usecases as cloud115_usecases

    seen: dict[str, Any] = {}

    class DummyClient:
        def __init__(self, cookie: str, *, timeout: float) -> None:
            seen["cookie"] = cookie
            seen["timeout"] = timeout

        async def list_downpath(self, force_refresh: bool = False) -> list[Any]:
            return []

        async def close(self) -> None:
            seen["closed"] = True

    monkeypatch.setattr(
        cloud115_usecases,
        "get_settings",
        lambda: SimpleNamespace(CLOUD115_COOKIE="env-cookie", CLOUD115_API_TIMEOUT_SEC=12.0),
    )
    monkeypatch.setattr(cloud115_usecases, "Cloud115Client", DummyClient)

    uc = cloud115_usecases.Cloud115Usecase(request=SimpleNamespace())
    result = await uc.test_cookie(cookie="explicit-cookie")

    assert result["ok"] is True
    assert seen["cookie"] == "explicit-cookie"
```

同一个文件还要再补一条兼容回归：

```python
@pytest.mark.asyncio
async def test_module_level_test_cookie_still_uses_settings_cookie_for_admin_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.cloud115 import usecases as cloud115_usecases

    seen: dict[str, Any] = {}

    class DummyClient:
        def __init__(self, cookie: str, *, timeout: float) -> None:
            seen["cookie"] = cookie

        async def list_downpath(self, force_refresh: bool = False) -> list[Any]:
            return []

        async def close(self) -> None:
            return None

    monkeypatch.setattr(
        cloud115_usecases,
        "get_settings",
        lambda: SimpleNamespace(CLOUD115_COOKIE="env-cookie", CLOUD115_API_TIMEOUT_SEC=12.0),
    )
    monkeypatch.setattr(cloud115_usecases, "Cloud115Client", DummyClient)

    result = await cloud115_usecases.test_cookie()

    assert result["ok"] is True
    assert seen["cookie"] == "env-cookie"
```

这两条测试合起来要同时证明：
- 显式 cookie 调用链不会回退到 settings cookie
- 现有 `admin/routes_config.py` / `admin/routes_cloud115.py` 的无参调用面仍然兼容

- [ ] **Step 4: 运行红测，确认当前签名失配或边界混杂会暴露出来**

Run:

```bash
uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_run_handlers_115.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_cloud115_usecases_test_cookie.py -k 'test_115 or test_cookie' -q
```

Expected:
- 新增 service-level test 至少有 1 条失败，失败点应体现当前 `test_cookie(cookie=...)` 签名不匹配
- 若兼容 wrapper 测试也失败，同样要记录实际现象

- [ ] **Step 5: 做最小实现，切开输入解析与 probe 链**

实现要求：
- 在 `services/crawler/run_handlers.py` 中新增私有 helper：

```python
def _resolve_test_115_cookie(cookie: str) -> str:
    ...
```

它只负责：
- `cookie` 入参 `strip()`
- `CLOUD115_COOKIE` fallback
- 空字符串归一化

`test_115(...)` 主函数只允许保留：
- 解析 cookie
- 缺参返回 `resp_err("MISSING_COOKIE", ...)`
- 实例化 `Cloud115Usecase`
- 调 `uc.test_cookie(cookie=resolved_cookie)`

同时在 `services/cloud115/usecases.py` 中新增内部显式 probe helper，例如：

```python
async def _test_cookie_with_cookie(*, cookie: str) -> Dict[str, Any]:
    ...
```

实现时必须满足：
- 显式传入的 cookie 优先级高于 settings / env
- 一旦进入 `_test_cookie_with_cookie(cookie=...)` 或等价显式链路，内部不得再次读取 `CLOUD115_COOKIE` 作为 fallback
- `Cloud115Usecase.test_cookie(cookie=...)` 必须调用显式 helper，而不是再走无参 wrapper
- 现有模块级 `test_cookie()` 必须保留为兼容 wrapper，继续从 settings 取 cookie 后转调显式 helper，避免改炸现有 admin routes

- [ ] **Step 6: 跑绿新增测试**

Run:

```bash
uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_run_handlers_115.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_cloud115_usecases_test_cookie.py -k 'test_115 or test_cookie' -q
```

Expected:
- 目标测试全部通过

- [ ] **Step 7: 跑关联回归，确认没有把 cloud115 现有调用面搞崩**

Run:

```bash
uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/unit/test_crawler_run_handlers_115.py tests/unit/test_cloud115_usecases_test_cookie.py tests/unit/test_cloud115_template_and_usecase_live_prefixes_pr82.py -q
```

Run:

```bash
uv run --no-project --python /opt/homebrew/bin/python3.12 --with-requirements requirements/requirements-dev.txt pytest tests/contract/test_no_broad_exception_outside_boundaries.py -q
```

Run:

```bash
git diff --check
```

Expected:
- 新增 handler/service test 通过
- cloud115 既有 usecase/live-export 定向回归通过
- 无参兼容 wrapper 测试继续通过，说明现有 admin route 调用面未被破坏
- broad-exception contract 继续通过
- `git diff --check` 无格式错误

- [ ] **Step 8: 等待双 reviewer + fresh verification 通过后再提交**

Commit:

```bash
git add services/crawler/run_handlers.py services/cloud115/usecases.py tests/unit/test_crawler_run_handlers_115.py tests/unit/test_cloud115_usecases_test_cookie.py tests/unit/test_crawler_admin_handlers_pr10.py
git commit -m "fix(crawler): 收口 test_115 cookie 解析与 probe 边界"
```

## Review Loop

### Plan Review

1. 写完本计划后，派发一个只读 reviewer 子代理审查整份计划：
   - 输入：本计划路径、spec 路径
   - 目标：检查完整性、spec 对齐、任务颗粒度、是否足够零上下文可执行
2. 若 reviewer 返回 `Issues Found`：
   - 由主代理修计划
   - 再次派发 reviewer 审整份计划
3. 若 reviewer 返回 `Approved`：
   - 将计划状态同步到 `task_plan.md / progress.md`

### Per-Task Review Order

每个实现任务都必须使用 fresh subagent，顺序固定如下：

1. implementer 子代理按当前 Task 文本落补丁与本地自检
2. spec reviewer 子代理检查“有没有偏离 spec / plan”
3. 如 spec reviewer 有问题，回同一个 implementer 修复，再做 spec re-review
4. code quality reviewer 子代理检查实现质量、边界、测试质量
5. 如 code quality reviewer 有问题，回同一个 implementer 修复，再做质量 re-review
6. 主代理 fresh verification：
   - 重新执行任务定义里的验证命令
   - 只有主代理亲自复跑通过，才允许提交
7. 提交后立即关闭本任务 implementer / reviewer 子代理，避免闲置代理悬挂

## Execution Handoff

计划文件写好并 review 通过后，执行方式固定为：

- 使用 `superpowers:subagent-driven-development`
- 实现顺序固定：
  1. Task 1 `run_plan_once`
  2. Task 2 `test_115`
- Task 2 只有在 Task 1 完成、验证通过、已提交之后才能开始
- 任一任务如果出现 reviewer 循环超过 3 轮、写集扩大或验证结果与 spec 冲突，立即暂停并回到主代理重新定界

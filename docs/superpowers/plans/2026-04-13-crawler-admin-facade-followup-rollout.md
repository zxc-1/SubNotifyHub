# Crawler Admin Facade Follow-up Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `services/crawler/usecases.py` 从“管理面大杂烩”收成真正的薄 facade，移除 sibling private import、dict 型依赖拼装和 runtime snapshot glue 回流。

**Architecture:** 这份计划是 `2026-04-12-hotspot-governance-crawler-admin-entry-rollout.md` 的 follow-up，不重做旧 plan 已完成的 route factory / runtime snapshot owner，而是继续往下收：把 `usecases.py` 拆成 `response/runtime/deps/facade` 几个显式 owner，并用 typed dataclass 取代动态 dict 依赖。

**Tech Stack:** Python 3.12、pytest、FastAPI admin usecases、repo-local modularity guardrails

---

**Parent Spec:** `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`

## File Map

- Create: `services/crawler/usecase_response.py`
- Create: `services/crawler/usecase_runtime.py`
- Create: `services/crawler/usecase_deps.py`
- Create: `tests/unit/test_crawler_usecases_private_import_boundary.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_plan.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_subscription.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_run.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_factory.py`
- Modify: `services/crawler/usecases.py`
- Modify: `services/crawler/admin_runtime_snapshot.py`
- Modify: `services/crawler/admin_service_factory.py`
- Modify: `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- Modify: `tests/unit/test_crawler_admin_chains_pr123.py`
- Modify: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Modify: `tests/unit/test_crawler_runs_endpoints_pr2.py`
- Modify: `tests/unit/test_crawler_usecases_pr3.py`
- Modify: `tests/unit/test_crawler_admin_factory_contract.py`
- Modify: `tests/contract/test_crawler_admin_facade_contract.py`

### Task 1: 先锁 sibling private import 边界，别再偷用 `admin_runtime_snapshot` 的下划线符号

**Files:**
- Create: `tests/unit/test_crawler_usecases_private_import_boundary.py`
- Modify: `services/crawler/usecases.py`
- Modify: `services/crawler/admin_runtime_snapshot.py`
- Test: `tests/unit/test_crawler_usecases_private_import_boundary.py`

- [ ] **Step 1: 写失败测试，锁 `usecases.py` 不再直接 import 私有 helper**

```python
from pathlib import Path


def test_crawler_usecases_does_not_import_private_snapshot_symbols() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")
    assert "from services.crawler.admin_runtime_snapshot import (" not in source or "_as_float" not in source
    assert "_read_overrides" not in source
    assert "_sanitize_ui_config_tree" not in source
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_crawler_usecases_private_import_boundary.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，给 `admin_runtime_snapshot.py` 补 public API**

```python
def as_float(value: Any) -> float: ...
def as_int(value: Any) -> int: ...
def build_ui_config() -> dict[str, Any]: ...
def overrides_store() -> CrawlerOverridesStore: ...
```

要求：
- `usecases.py` 只 import public API
- 原私有符号暂时保留给旧测试，但新代码不得继续使用

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_crawler_usecases_private_import_boundary.py \
  tests/unit/test_crawler_usecases_pr3.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add services/crawler/usecases.py services/crawler/admin_runtime_snapshot.py tests/unit/test_crawler_usecases_private_import_boundary.py tests/unit/test_crawler_usecases_pr3.py
git commit -m "refactor(crawler): 去除 usecases 私有符号耦合"
```

### Task 2: 把 response/runtime glue 从 `usecases.py` 抽成显式 owner

**Files:**
- Create: `services/crawler/usecase_response.py`
- Create: `services/crawler/usecase_runtime.py`
- Modify: `services/crawler/usecases.py`
- Modify: `tests/unit/test_crawler_admin_chains_pr123.py`
- Modify: `tests/unit/test_crawler_runs_endpoints_pr2.py`
- Test: `tests/contract/test_crawler_admin_facade_contract.py`
- Test: `tests/unit/test_crawler_admin_factory_contract.py`
- Test: `tests/unit/test_crawler_admin_chains_pr123.py`
- Test: `tests/unit/test_crawler_runs_endpoints_pr2.py`

- [ ] **Step 1: 写失败测试，锁 `usecases.py` 不再持有 `_resp_ok/_resp_err/_get_pool/_maybe_await`**

```python
from pathlib import Path


def test_crawler_usecases_no_longer_owns_runtime_and_response_helpers() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")
    assert "def _resp_ok(" not in source
    assert "def _resp_err(" not in source
    assert "async def _get_pool(" not in source
    assert "async def _maybe_await(" not in source
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_crawler_admin_facade_contract.py \
  tests/unit/test_crawler_admin_factory_contract.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，新增 `usecase_response.py` 与 `usecase_runtime.py`**

```python
def resp_ok(...) -> dict[str, Any]: ...
def resp_err(...) -> dict[str, Any]: ...
async def get_pool(request: Request) -> Any: ...
async def maybe_await(value: Any) -> Any: ...
```

要求：
- `CrawlerAdminUsecase` 只依赖这些 public helper
- route / factory 测试仍保持现有行为

- [ ] **Step 4: 复跑相关测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_crawler_admin_facade_contract.py \
  tests/unit/test_crawler_admin_factory_contract.py \
  tests/unit/test_crawler_admin_chains_pr123.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add services/crawler/usecase_response.py services/crawler/usecase_runtime.py services/crawler/usecases.py tests/contract/test_crawler_admin_facade_contract.py tests/unit/test_crawler_admin_factory_contract.py
git commit -m "refactor(crawler): 拆分 admin facade runtime 与 response owner"
```

### Task 3: 用 typed dataclass 收口 handler deps，别再一把 `dict[str, Any]` 糊过去

**Files:**
- Create: `services/crawler/usecase_deps.py`
- Modify: `services/crawler/usecases.py`
- Modify: `services/crawler/admin_service_factory.py`
- Modify: `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- Modify: `tests/unit/test_crawler_admin_factory_contract.py`
- Modify: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_plan.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_subscription.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_run.py`
- Create: `tests/unit/test_crawler_admin_handlers_pr10_factory.py`
- Test: `tests/unit/test_crawler_admin_factory_contract.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Test: `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10_plan.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10_subscription.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10_run.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10_factory.py`

- [ ] **Step 1: 写失败测试，锁 `usecases.py` 不再返回无类型 deps dict**

```python
from pathlib import Path


def test_crawler_usecases_builds_typed_dep_objects_instead_of_raw_dicts() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")
    assert "def _handler_common(self) -> dict[str, Any]" not in source
    assert "def _query_handler_deps(self) -> dict[str, Any]" not in source
```

- [ ] **Step 2: 跑测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_crawler_admin_factory_contract.py \
  tests/unit/test_crawler_admin_handlers_pr10.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，新增 typed deps dataclass**

```python
@dataclass(slots=True)
class CrawlerRouteDeps:
    request: Request
    get_pool: Callable[..., Any]
    resp_ok: Callable[..., dict[str, Any]]
    resp_err: Callable[..., dict[str, Any]]
```

要求：
- `usecases.py` 对外仍保留原方法名
- 内部改为组装 typed deps，再传给 handler/service

- [ ] **Step 4: 复跑测试**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_crawler_admin_factory_contract.py \
  tests/unit/test_crawler_admin_handlers_pr10.py \
  tests/unit/test_crawler_admin_handlers_pr10_plan.py \
  tests/unit/test_crawler_admin_handlers_pr10_subscription.py \
  tests/unit/test_crawler_admin_handlers_pr10_run.py \
  tests/unit/test_crawler_admin_handlers_pr10_factory.py \
  tests/unit/crawler/test_crawler_usecases_config_migration.py \
  tests/unit/test_crawler_usecases_pr3.py
PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths \
  services/crawler/usecases.py \
  services/crawler/usecase_response.py \
  services/crawler/usecase_runtime.py \
  services/crawler/usecase_deps.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add services/crawler/usecase_deps.py services/crawler/usecases.py services/crawler/admin_service_factory.py tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_crawler_admin_factory_contract.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_handlers_pr10_plan.py tests/unit/test_crawler_admin_handlers_pr10_subscription.py tests/unit/test_crawler_admin_handlers_pr10_run.py tests/unit/test_crawler_admin_handlers_pr10_factory.py
git commit -m "refactor(crawler): 用 typed deps 收口 admin facade"
```

### Checkpoint B 显式测试边界补记

**Task 2 / Task 3 关联测试写集：**
- `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- `tests/unit/test_crawler_admin_chains_pr123.py`
- `tests/unit/test_crawler_admin_handlers_pr10.py`
- `tests/unit/test_crawler_runs_endpoints_pr2.py`

**允许的 modularity 最小拆分落点：**
- `tests/unit/test_crawler_admin_handlers_pr10_plan.py`
- `tests/unit/test_crawler_admin_handlers_pr10_subscription.py`
- `tests/unit/test_crawler_admin_handlers_pr10_run.py`
- `tests/unit/test_crawler_admin_handlers_pr10_factory.py`

要求：
- 上述 4 个已修改测试文件属于本 rollout 的显式任务边界，不得再以“相关测试”概括带过。
- 如果后续为通过 `tools.check_modularity` 必须拆分 `tests/unit/test_crawler_admin_handlers_pr10.py`，只能落到以上 4 个文件，且必须保持原断言语义、mock seam 与测试收集结果。

**Checkpoint B remediation 状态：**
- `2026-04-19` 已完成当前批次 remediation：
  - `tests/unit/test_crawler_admin_handlers_pr10.py` 已按 `plan / subscription / run / factory` 4 个显式文件拆分
  - remediation 子集 `pytest` 已保持 `93` 个测试项收集稳定
  - `tools.check_modularity` 与 `tools.run_guardrails --mode local` 已恢复通过

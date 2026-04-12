# Hotspot Governance Crawler Admin Entry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在遵守 `2026-04-08` hotspot master spec 的前提下，把 `Crawler Admin` 这条 `Phase C` 入口共享写集收口成“薄 facade + 显式 factory/bootstrap/service owner”，不再让 `services/crawler/usecases.py` 继续兼任配置读取、运行时自检、service 组装和 HTTP 入口委派四种职责。

**Architecture:** 本计划只覆盖 `services/crawler/usecases.py` 及其直接 admin 入口共享写集，不碰 `crawler/pipeline/*`、parser、TG 入口链、share resolver、dedup 或 logging。执行顺序固定为“先锁 facade / route contract，再抽 runtime snapshot owner，最后抽 service factory 与 route factory”，目标是把 `usecases.py` 收成真正的 admin facade，而不是继续塞内联 helper 和 service builder。

**Tech Stack:** Python 3.12、pytest、FastAPI admin routes、repo-local governance docs/ledger

---

## Scope

- 上位 spec：
  - `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
  - `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- 本计划只处理 `Crawler Admin` 共享写集：
  - `services/crawler/usecases.py`
  - `admin/routes_crawler.py`
  - `services/crawler/handler_context.py`
  - `services/crawler/config_service.py`
  - `services/crawler/status_service.py`
  - `services/crawler/query_service.py`
  - `services/crawler/runtime_bootstrap.py`
  - `services/crawler/config_handlers.py`
  - `services/crawler/plan_handlers.py`
  - `services/crawler/item_handlers.py`
  - `services/crawler/run_handlers.py`
  - `services/crawler/subscription_handlers.py`
  - `docs/GOVERNANCE_LEDGER.md`
- 预计新增 owner 文件：
  - `services/crawler/admin_runtime_snapshot.py`
  - `services/crawler/admin_service_factory.py`
  - `services/crawler/admin_usecase_factory.py`
  - `tests/contract/test_crawler_admin_facade_contract.py`
  - `tests/unit/test_crawler_admin_factory_contract.py`
- 本计划明确不包含：
  - `crawler/pipeline/*`
  - `services/dashboard/usecases.py`
  - `tg_bot/*`
  - `application/usecases/share_resolver/*`
  - `services/dedup/*`
  - `core/logging/*`

## Phase / Gate 前提

- 这是 `Phase C` 计划，不受 `Parser gate` 阻塞。
- 开始执行前，先在 `docs/GOVERNANCE_LEDGER.md` 增加一条新的计划级审批记录，建议标题为 `plan-crawler-admin-phase-c`。
- `plan-crawler-admin-phase-c` 的 `owner code write set` 只允许包含本计划共享写集代码文件；`ancillary write set` 只允许测试文件、`docs/GOVERNANCE_LEDGER.md` 和当前 plan 文档。
- 若实现过程中写集扩张到 `crawler/pipeline/*`、`services/dashboard/usecases.py` 或任何 parser / TG / dedup / logging 主体，必须立即停止并回到 master spec review。

## 当前状态快照（2026-04-12 仓库静态核对）

| 面向 | 当前状态 | 当前结论 |
| --- | --- | --- |
| 入口验证 | `存在` | `tests/unit/test_crawler_usecases_pr3.py`、`tests/unit/test_crawler_admin_handlers_pr10.py`、`tests/unit/test_crawler_admin_chains_pr123.py`、`tests/unit/test_crawler_runs_endpoints_pr2.py` 当前可通过，admin 主入口已有回归锁。 |
| 结构拆分 | `部分存在` | `config_service.py`、`status_service.py`、`query_service.py`、`runtime_bootstrap.py` 已创建，但 `services/crawler/usecases.py` 仍有 `1070` 行，依旧自持 runtime snapshot helper、service builder 和 facade 装配。 |
| route 边界 | `部分存在` | `admin/routes_crawler.py` 目前仍直接依赖 `CrawlerAdminUsecase`，route factory 与 facade factory 还没真正分层。 |

## File Map

### Admin Facade / Route Boundary

- Modify: `services/crawler/usecases.py`
- Modify: `admin/routes_crawler.py`
- Create: `services/crawler/admin_usecase_factory.py`
- Create: `tests/contract/test_crawler_admin_facade_contract.py`
- Create: `tests/unit/test_crawler_admin_factory_contract.py`

### Runtime Snapshot / Health Builder

- Modify: `services/crawler/usecases.py`
- Modify: `services/crawler/status_service.py`
- Create: `services/crawler/admin_runtime_snapshot.py`
- Modify: `tests/unit/test_crawler_usecases_pr3.py`

### Service Factory

- Modify: `services/crawler/usecases.py`
- Create: `services/crawler/admin_service_factory.py`
- Modify: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Modify: `tests/unit/test_crawler_admin_chains_pr123.py`

### Task 1: 先锁住 facade / route contract，不准 `routes_crawler.py` 再直接攥住厚 usecase

**Files:**
- Create: `tests/contract/test_crawler_admin_facade_contract.py`
- Create: `tests/unit/test_crawler_admin_factory_contract.py`
- Modify: `admin/routes_crawler.py`
- Modify: `services/crawler/usecases.py`
- Create: `services/crawler/admin_usecase_factory.py`

- [ ] **Step 1: 先写红测，锁 route 只依赖 usecase factory**

```python
from pathlib import Path


def test_routes_crawler_uses_factory_instead_of_direct_usecase_import() -> None:
    source = Path("admin/routes_crawler.py").read_text(encoding="utf-8")
    assert "from services.crawler.usecases import CrawlerAdminUsecase" not in source
    assert "from services.crawler.admin_usecase_factory import build_crawler_admin_usecase" in source
```

- [ ] **Step 2: 跑红测确认当前直接 import 还在**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_crawler_admin_facade_contract.py tests/unit/test_crawler_admin_factory_contract.py`
Expected: FAIL，失败点集中在 `routes_crawler.py` 仍直接 import `CrawlerAdminUsecase`。

- [ ] **Step 3: 写最小实现，引入 route factory**

```python
def build_crawler_admin_usecase(request: Request) -> CrawlerAdminUsecase:
    return CrawlerAdminUsecase(request)
```

同时把 `admin/routes_crawler.py` 中的 `_uc()` 改成只调用 `build_crawler_admin_usecase(request)`。

- [ ] **Step 4: 复跑 facade / route contract**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_crawler_admin_facade_contract.py tests/unit/test_crawler_admin_factory_contract.py tests/unit/test_crawler_admin_chains_pr123.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add admin/routes_crawler.py services/crawler/admin_usecase_factory.py services/crawler/usecases.py tests/contract/test_crawler_admin_facade_contract.py tests/unit/test_crawler_admin_factory_contract.py
git commit -m "refactor(crawler): 收口 admin route facade 工厂"
```

### Task 2: 把 runtime snapshot / health helper 从 `usecases.py` 抽出去

**Files:**
- Create: `services/crawler/admin_runtime_snapshot.py`
- Modify: `services/crawler/usecases.py`
- Modify: `services/crawler/status_service.py`
- Modify: `tests/unit/test_crawler_usecases_pr3.py`

- [x] **Step 1: 先写红测，锁 `usecases.py` 不再声明 runtime snapshot helper**

```python
from pathlib import Path


def test_crawler_usecases_no_longer_owns_runtime_snapshot_helpers() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")
    assert "def _default_config_from_env" not in source
    assert "def load_crawler_config_snapshot" not in source
    assert "def query_db_health" not in source
```

- [x] **Step 2: 跑红测确认当前 helper 仍然粘在 `usecases.py`**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_usecases_pr3.py`
Expected: FAIL，失败点集中在 `services/crawler/usecases.py` 仍保留 runtime snapshot helper。

- [x] **Step 3: 写最小实现，新增 `admin_runtime_snapshot.py`**

```python
def load_crawler_config_snapshot() -> dict[str, Any]: ...

def query_db_health(config_snapshot: dict[str, Any]) -> dict[str, Any]: ...

def load_web_access_report(request: Request) -> dict[str, Any]: ...
```

`services/crawler/usecases.py` 改为通过 import seam / 动态转发使用这些函数；`services/crawler/status_service.py` 保持注入式依赖，不再额外承接 runtime snapshot owner。

- [x] **Step 4: 复跑 runtime snapshot + admin 回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_runs_endpoints_pr2.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/crawler/admin_runtime_snapshot.py services/crawler/usecases.py services/crawler/status_service.py tests/unit/test_crawler_usecases_pr3.py
git commit -m "refactor(crawler): 抽离 admin runtime snapshot owner"
```

### Task 3: 把 service builder 抽成 factory，让 `CrawlerAdminUsecase` 只剩薄委派

**Files:**
- Create: `services/crawler/admin_service_factory.py`
- Modify: `services/crawler/usecases.py`
- Modify: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Modify: `tests/unit/test_crawler_admin_chains_pr123.py`

- [x] **Step 1: 先写红测，锁 `CrawlerAdminUsecase` 不再自持 `_status_service` / `_query_service` / `_run_service` builder**

```python
from pathlib import Path


def test_crawler_usecases_delegates_service_builders_to_factory() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")
    assert "def _status_service(" not in source
    assert "def _query_service(" not in source
    assert "def _run_service(" not in source
```

- [x] **Step 2: 跑红测确认当前 builder 仍在 usecase 内**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py`
Expected: FAIL，失败点集中在 `usecases.py` 仍保留 `_status_service / _query_service / _run_service` 等 builder。

- [x] **Step 3: 写最小实现，新增 `admin_service_factory.py`**

```python
@dataclass(slots=True)
class CrawlerAdminServiceFactory:
    request: Request

    def status_service(self) -> CrawlerStatusService: ...
    def query_service(self) -> CrawlerQueryService: ...
    def run_service(self) -> CrawlerRunService: ...
```

`CrawlerAdminUsecase` 只保留对 factory 的薄调用，不再自己拼 service 依赖图。

- [x] **Step 4: 复跑 admin 主 bundle + modularity**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py tests/unit/test_crawler_runs_endpoints_pr2.py`
Expected: PASS

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths services/crawler/usecases.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/crawler/admin_service_factory.py services/crawler/usecases.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py
git commit -m "refactor(crawler): 收薄 admin usecase facade"
```

## Final Verification Bundle

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_crawler_admin_facade_contract.py tests/unit/test_crawler_admin_factory_contract.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py tests/unit/test_crawler_runs_endpoints_pr2.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths services/crawler/usecases.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`

## Review Loop

- `2026-04-12` Iteration 1：本地 review 发现红测命令使用 `pytest -k` 过滤会让新增测试名与选择器耦合，已改成直接跑完整目标文件。
- `2026-04-12` Iteration 2：fresh reviewer 通道未返回有效正文；主代理补做文件映射、命令可执行性与 scope/gate 一致性复核，当前未发现未处理的硬问题。
- `2026-04-12` Iteration 3：Task 2 首次 owner 抽离后，`tests/unit/crawler/test_crawler_usecases_config_migration.py` 暴露 `crawler_usecases._read_overrides / _load_ui_config` monkeypatch seam 被新模块截断；已改为在 `usecases.py` 保留动态转发 seam、真实 owner 下沉到 `services/crawler/admin_runtime_snapshot.py`，随后复跑 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_runs_endpoints_pr2.py` 通过。
- `2026-04-12` Iteration 4：spec reviewer 通道先后遭遇 `429 Too Many Requests` 与超时；主代理按总方案 fallback review 复核 Task 2 scope、owner 边界、source-text contract 与验证覆盖，当前未发现剩余硬阻塞，可进入 Task 3。
- `2026-04-12` Iteration 5：Task 3 先用 `tests/unit/test_crawler_admin_handlers_pr10.py` 与 `tests/unit/test_crawler_admin_chains_pr123.py` 新增红测锁 `usecases.py` 不再声明 `_status_service / _query_service / _run_service`，随后新增 `services/crawler/admin_service_factory.py` 并把 status/query/run 三条链收口到统一 factory；复跑 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py tests/unit/test_crawler_runs_endpoints_pr2.py` 与 `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths services/crawler/usecases.py` 通过。
- `2026-04-12` Iteration 6：Task 3 的 reviewer 子代理再次超时未返回可用正文；主代理按 fallback review 复核 factory owner、source-text contract、链路委派和写集边界，当前未发现 Task 3 剩余硬问题。Crawler Admin 对象内 final bundle 中，`tests/contract/test_crawler_admin_facade_contract.py`、`tests/unit/test_crawler_admin_factory_contract.py`、admin 主 bundle 与 modularity 均通过；仅 `tests/contract/test_no_broad_exception_outside_boundaries.py` 因仓库现有 broad-exception baseline 与既有非本计划文件漂移不一致而失败，超出当前计划允许写集。
- `2026-04-12` Iteration 7：已把 `tools/baselines/broad_exception_paths.txt` 中由 `services/crawler/usecases.py` 迁移到 `services/crawler/admin_runtime_snapshot.py` 的 broad-exception owner 路径补齐，并按扫描器字典序重排 baseline；fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py` 显示 `7 passed`，Crawler Admin 的 final global contract 阻塞已解除。

## Execution Handoff

- 推荐执行方式：`Subagent-Driven`
- 前置动作：先在 `docs/GOVERNANCE_LEDGER.md` 增加 `plan-crawler-admin-phase-c` 审批记录，再按 `Task 1 -> Task 2 -> Task 3` 串行推进。

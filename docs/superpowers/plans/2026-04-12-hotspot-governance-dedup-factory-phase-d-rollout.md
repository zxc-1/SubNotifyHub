# Hotspot Governance Dedup Factory Phase D Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在遵守 `2026-04-08` hotspot master spec 的前提下，把 `Dedup Factory` 从当前“仅有 prep 证据、正式治理尚未开闸”的状态，收口成一份独立、可执行、带明确 `Phase D` 解锁条件的专项 plan。

**Architecture:** 本计划只覆盖 `services/dedup/factory.py` 及其直接消费者的共享写集，不碰 parser、share entry、Cloud115 offline entry、logging 或其他横切热点。当前线程已显式完成 `Phase D` unlock，实际执行顺序为“先锁 boundary contract / lifecycle，再抽出 config provider / client registry / gateways / bootstrap，最后把消费者改成只走公开边界，并同步 broad-exception baseline 到新 owner”。

**Tech Stack:** Python 3.12、pytest、FastAPI admin APIs、repo-local governance docs/ledger、dedup service modules

---

## Scope

- 上位 spec：
  - `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
  - `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- 本计划只处理 dedup factory 侧共享写集：
  - `services/dedup/factory.py`
  - `services/dedup/api/config.py`
  - `services/dedup/api/scan.py`
  - `services/dedup/api/sources.py`
  - `services/dedup/services/file_ops.py`
  - `services/dedup/services/scanner_sources_cloud115.py`
  - `services/dedup/services/cleaner.py`
  - `docs/GOVERNANCE_LEDGER.md`
- 预计新增 owner 文件：
  - `services/dedup/config_provider.py`
  - `services/dedup/client_registry.py`
  - `services/dedup/cloud115_gateway.py`
  - `services/dedup/emby_gateway.py`
  - `services/dedup/bootstrap.py`
  - `tests/contract/test_dedup_factory_boundary_contract.py`
- 本计划明确不包含：
  - `services/dedup/stores/*`
  - `tg_bot/common/parser.py`
  - `tg_bot/features/share/*`
  - `tg_bot/app/handlers_cloud115.py`
  - `application/usecases/share_resolver/*`
  - `core/logging/logging_setup.py`

## Phase / Gate 前提

- 这是 `Phase D` 计划，不是 `Phase C` plan。
- 原始 rollout 设计里，`Dedup Factory` 曾被放在较晚 gate；但当前线程 owner 已显式批准提前 unlock，并已在 `docs/GOVERNANCE_LEDGER.md` 落下当前有效的 `phase-d-dedup-factory-unlock`。
- 真正启动 `Task 2 ~ Task 4` 前需要 `phase-d-dedup-factory-unlock`；该前提在当前线程已满足并已执行完毕。
- `phase-d-dedup-factory-unlock` 至少要满足以下前提：
  - parser 侧 `phase-b-parser-gate-unlock` 已存在
  - 当前线程已确认 `Phase C` 主共享写集不再存在未收口的并行热点施工
- `phase-d-dedup-factory-unlock` 的 `owner code write set` 只允许包含 dedup factory 与其直接消费者；`ancillary write set` 只允许测试文件、`docs/GOVERNANCE_LEDGER.md` 和当前 plan 文档。
- 旧的 `dedup-phase-d-blocked` 仅保留为历史 gate 记录，不再是当前态限制。

## 当前状态快照（2026-04-12 仓库静态核对）

| Task | 当前状态 | 当前结论 |
| --- | --- | --- |
| `Task 1` gate / prep 证据 | `已完成` | 旧 blocked gate 已完成历史锁定，当前 ledger 已补 `phase-d-dedup-factory-unlock`。 |
| `Task 2` `Phase D` unlock | `已完成` | 当前线程 owner 已显式批准提前 unlock，Phase D 正式治理已执行。 |
| `Task 3` owner 文件抽出 | `已完成` | `config_provider.py`、`client_registry.py`、`cloud115_gateway.py`、`emby_gateway.py`、`bootstrap.py` 均已落地。 |
| `Task 4` 消费者重布线 | `已完成` | `api/config.py`、`api/scan.py`、`api/sources.py` 与 direct consumers 已改走公开 bootstrap / gateway seam。 |

## File Map

### Governance / Gate

- Modify: `docs/GOVERNANCE_LEDGER.md`
- Test: `tests/unit/test_dedup_factory_lifecycle.py`
- Test: `tests/contract/test_governance_guardrails_contract.py`

### Dedup Factory Core

- Modify: `services/dedup/factory.py`
- Create: `services/dedup/config_provider.py`
- Create: `services/dedup/client_registry.py`
- Create: `services/dedup/cloud115_gateway.py`
- Create: `services/dedup/emby_gateway.py`
- Create: `services/dedup/bootstrap.py`
- Create: `tests/contract/test_dedup_factory_boundary_contract.py`
- Modify: `tests/unit/test_dedup_factory_lifecycle.py`
- Test: `tests/contract/test_dedup_factory_boundary_contract.py`
- Test: `tests/unit/test_dedup_factory_lifecycle.py`

### Dedup Consumers

- Modify: `services/dedup/api/config.py`
- Modify: `services/dedup/api/scan.py`
- Modify: `services/dedup/api/sources.py`
- Modify: `services/dedup/services/file_ops.py`
- Modify: `services/dedup/services/scanner_sources_cloud115.py`
- Modify: `services/dedup/services/cleaner.py`
- Test: `tests/unit/test_scanner_sources_refactor.py`
- Test: `tests/unit/test_dedup_scan_api_live_imports_pr72.py`
- Test: `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`

### Task 1: 先核 `Phase D` gate，没开就老老实实停下

**Files:**
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Test: `tests/unit/test_dedup_factory_lifecycle.py`
- Test: `tests/contract/test_governance_guardrails_contract.py`

- [x] **Step 1: 先核查 unlock 条件，不许脑补开闸**

Run: `rg -n "phase-d-dedup-factory-unlock|phase-b-parser-gate-unlock" docs/GOVERNANCE_LEDGER.md`
Expected: 必须先看到 `phase-b-parser-gate-unlock`；当前线程 owner 已显式批准提前 unlock，因此在 parser gate 已解锁后允许继续考虑 `phase-d-dedup-factory-unlock`。

- [x] **Step 2: 刷新 prep-only 证据包**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_scan_api_live_imports_pr72.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
Expected: PASS

- [x] **Step 3: 在 parser gate 已解锁且当前线程 owner 显式批准提前 unlock 后，补齐 `phase-d-dedup-factory-unlock`**

```markdown
### phase-d-dedup-factory-unlock

- approval type: `Phase D unlock`
- approved by:
- approval date:
- owner code write set:
- ancillary write set:
- stop condition / rollback trigger:
- evidence link:
```

- [x] **Step 4: 旧 blocked 记录转为历史过程，不再作为当前态 stop line**

```markdown
- evidence link: `2026-04-12 初次 gate 核查阶段曾以 blocked 口径锁住 prep-only 证据；随后同线程已获显式提前 unlock 并完成 Phase D 落地。`
```

- [x] **Step 5: gate 已开时才允许提交当前 task**

```bash
git add docs/GOVERNANCE_LEDGER.md
git commit -m "docs(governance): 刷新 dedup phase d gate 记录"
```

### Task 2: 先补 boundary contract / lifecycle 失败测试，再碰工厂本体

**Files:**
- Create: `tests/contract/test_dedup_factory_boundary_contract.py`
- Modify: `tests/unit/test_dedup_factory_lifecycle.py`
- Modify: `services/dedup/factory.py`
- Test: `tests/contract/test_dedup_factory_boundary_contract.py`
- Test: `tests/unit/test_dedup_factory_lifecycle.py`

**Start condition:** `Task 1` 已确认 `phase-d-dedup-factory-unlock` 生效；若未生效，禁止继续。

- [x] **Step 1: 先写 dedup boundary contract 的失败测试**

```python
def test_dedup_api_modules_do_not_import_private_factory_helpers() -> None:
    for path in (
        "services/dedup/api/config.py",
        "services/dedup/api/scan.py",
        "services/dedup/api/sources.py",
    ):
        source = Path(path).read_text(encoding="utf-8")
        assert "_get_cloud115_cookie" not in source
        assert "_get_emby_config" not in source


def test_force_new_lifecycle_rebuilds_public_registry_only(monkeypatch) -> None:
    registry = bootstrap.get_client_registry()
    assert registry is bootstrap.get_client_registry()
```

- [x] **Step 2: 跑 contract / lifecycle 测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_dedup_factory_boundary_contract.py tests/unit/test_dedup_factory_lifecycle.py`
Expected: FAIL，失败点集中在 API 仍直接依赖工厂私有 helper，或 dedup lifecycle 还没有公开 registry / bootstrap seam。

- [x] **Step 3: 用最小实现抽出 config provider / client registry / bootstrap**

```python
class DedupConfigProvider:
    def get_cloud115_cookie(self) -> str | None: ...
    def get_emby_config(self) -> tuple[str | None, str | None]: ...


class ClientRegistry:
    def reset(self) -> None: ...
    def cloud115_client(self, *, force_new: bool = False) -> Cloud115Client | None: ...
    def emby_ops(self, *, force_new: bool = False) -> EmbyGateway | None: ...
```

- [x] **Step 4: 复跑 boundary contract / lifecycle 测试**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_dedup_factory_boundary_contract.py tests/unit/test_dedup_factory_lifecycle.py`
Expected: PASS

- [x] **Step 5: 提交**

```bash
git add tests/contract/test_dedup_factory_boundary_contract.py tests/unit/test_dedup_factory_lifecycle.py services/dedup/factory.py services/dedup/config_provider.py services/dedup/client_registry.py services/dedup/bootstrap.py
git commit -m "refactor(dedup): 抽出工厂配置与注册表边界"
```

### Task 3: 把 Cloud115 / Emby gateway 抽出来，让 `factory.py` 只剩 bootstrap / compat

**Files:**
- Create: `services/dedup/cloud115_gateway.py`
- Create: `services/dedup/emby_gateway.py`
- Modify: `services/dedup/factory.py`
- Modify: `services/dedup/bootstrap.py`
- Modify: `tests/contract/test_dedup_factory_boundary_contract.py`
- Modify: `tests/unit/test_dedup_factory_lifecycle.py`
- Modify: `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
- Test: `tests/unit/test_dedup_factory_lifecycle.py`
- Test: `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`

- [x] **Step 1: 先写 gateway 边界失败测试**

```python
def test_factory_no_longer_keeps_gateway_like_owners() -> None:
    source = Path("services/dedup/factory.py").read_text(encoding="utf-8")
    assert "class Cloud115ClientAdapter" not in source
    assert "class EmbySpaceOps" not in source
    assert "def get_cloud115_file_ops" not in source
    assert "def create_cleaner_with_client" not in source
```

- [x] **Step 2: 跑 gateway 边界与邻接 dedup 回归，确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_dedup_factory_boundary_contract.py tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
Expected: FAIL，失败点集中在 `factory.py` 仍持有 `Cloud115ClientAdapter / EmbySpaceOps / get_cloud115_file_ops / create_cleaner_with_client` 这些 gateway-like owner，或消费者还绕回旧厚工厂入口。

- [x] **Step 3: 用最小实现把外部系统访问迁到独立 gateway**

```python
class Cloud115Gateway:
    async def list_files(self, cid: int = 0, offset: int = 0, limit: int = 1000) -> dict: ...
    async def move_files(self, file_ids: list[int], target_cid: int) -> bool: ...


class EmbyGateway:
    async def get_library_stats(self) -> dict[str, Any]: ...
```

- [x] **Step 4: 复跑 gateway 邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_dedup_factory_boundary_contract.py tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
Expected: PASS

- [x] **Step 5: 提交**

```bash
git add tests/contract/test_dedup_factory_boundary_contract.py tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py services/dedup/cloud115_gateway.py services/dedup/emby_gateway.py services/dedup/bootstrap.py services/dedup/factory.py
git commit -m "refactor(dedup): 抽出外部网关边界"
```

### Task 4: 重布线直接消费者，跑完整 dedup bundle 收口

**Files:**
- Modify: `tests/contract/test_dedup_factory_boundary_contract.py`
- Modify: `tests/unit/test_dedup_factory_lifecycle.py`
- Modify: `tests/unit/test_scanner_sources_refactor.py`
- Modify: `tests/unit/test_dedup_scan_api_live_imports_pr72.py`
- Modify: `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
- Modify: `services/dedup/bootstrap.py`
- Modify: `services/dedup/api/config.py`
- Modify: `services/dedup/api/scan.py`
- Modify: `services/dedup/api/sources.py`
- Modify: `services/dedup/services/file_ops.py`
- Modify: `services/dedup/services/scanner_sources_cloud115.py`
- Modify: `services/dedup/services/cleaner.py`
- Modify: `services/dedup/factory.py`
- Test: `tests/contract/test_dedup_factory_boundary_contract.py`
- Test: `tests/unit/test_dedup_factory_lifecycle.py`
- Test: `tests/unit/test_scanner_sources_refactor.py`
- Test: `tests/unit/test_dedup_scan_api_live_imports_pr72.py`
- Test: `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`

- [x] **Step 1: 先写消费者去私有 helper 的失败测试**

```python
def test_dedup_consumers_use_public_bootstrap_only() -> None:
    expected_banned_imports = {
        "services/dedup/api/config.py": ["from services.dedup.factory import"],
        "services/dedup/api/scan.py": ["from services.dedup.factory import"],
        "services/dedup/api/sources.py": ["from services.dedup.factory import"],
        "services/dedup/services/file_ops.py": ["from ..factory import get_cloud115_file_ops"],
        "services/dedup/services/scanner_sources_cloud115.py": ["from ..factory import get_cloud115_client"],
        "services/dedup/services/cleaner.py": ["from ..factory import create_cleaner_with_client"],
    }
    for path, banned_markers in expected_banned_imports.items():
        source = Path(path).read_text(encoding="utf-8")
        for marker in banned_markers:
            assert marker not in source
```

- [x] **Step 2: 跑完整 dedup bundle 确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_dedup_factory_boundary_contract.py tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_scan_api_live_imports_pr72.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
Expected: FAIL，失败点集中在消费者仍直接触碰 `factory.py` 的公开或私有 helper，尤其是 `file_ops.py`、`scanner_sources_cloud115.py`、`cleaner.py` 这些相对导入链还没完成重布线。

- [x] **Step 3: 用最小实现把消费者统一改走公开 bootstrap / registry**

```python
from services.dedup.bootstrap import (
    get_client_registry,
    get_cloud115_gateway,
    get_emby_gateway,
)
```

- [x] **Step 4: 复跑完整 dedup bundle**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_dedup_factory_boundary_contract.py tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_scan_api_live_imports_pr72.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
Expected: PASS

- [x] **Step 5: 跑热点边界与 broad-exception 校验**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths services/dedup/factory.py services/dedup/api/config.py services/dedup/api/scan.py services/dedup/api/sources.py services/dedup/services/file_ops.py services/dedup/services/scanner_sources_cloud115.py services/dedup/services/cleaner.py`
Expected: PASS

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: PASS

- [x] **Step 6: 提交**

```bash
git add tests/contract/test_dedup_factory_boundary_contract.py tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_scan_api_live_imports_pr72.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py services/dedup/bootstrap.py services/dedup/api/config.py services/dedup/api/scan.py services/dedup/api/sources.py services/dedup/services/file_ops.py services/dedup/services/scanner_sources_cloud115.py services/dedup/services/cleaner.py services/dedup/factory.py
git commit -m "refactor(dedup): 收口工厂消费者边界"
```

## Success Bar

- 当前仓库存在一条当前有效的 `phase-d-dedup-factory-unlock`
- `services/dedup/factory.py` 退化为 bootstrap / compat 层，不再同时承担 config / registry / gateway / lifecycle
- dedup 直接消费者不再引用工厂私有 helper
- `tests/contract/test_dedup_factory_boundary_contract.py`、`tests/unit/test_dedup_factory_lifecycle.py` 与现有 dedup 邻接 bundle 形成稳定回归面

## Review Loop

- `2026-04-12` Iteration 1：Phase D gate 复核确认 `phase-b-parser-gate-unlock` 已存在；原始 rollout 设计曾把 dedup 放在更晚 gate，但当前线程 owner 随后显式批准提前 unlock。
- `2026-04-12` Iteration 2：主代理 fresh 复跑 prep-only bundle `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_scan_api_live_imports_pr72.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`，先以 `dedup-phase-d-blocked` 锁住历史 gate。
- `2026-04-12` Iteration 3：当前线程 owner 显式批准提前 unlock 后，Task 2-4 已完成 config provider / client registry / gateway / bootstrap seam 抽离与直接消费者重布线；fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_dedup_factory_boundary_contract.py tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_scan_api_live_imports_pr72.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py` 通过。
- `2026-04-12` Iteration 4：已把 `tools/baselines/broad_exception_paths.txt` 中 dedup factory 旧 owner 迁移到 `cloud115_gateway.py / config_provider.py / emby_gateway.py`，并同步 `tests/contract/test_no_broad_exception_outside_boundaries.py` 的 reason coverage；fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py` 显示 `7 passed`，`PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths services/dedup/factory.py services/dedup/api/config.py services/dedup/api/scan.py services/dedup/api/sources.py services/dedup/services/file_ops.py services/dedup/services/scanner_sources_cloud115.py services/dedup/services/cleaner.py` exit 0。

## Execution Handoff

- 推荐执行方式：`Subagent-Driven`
- 当前状态：`phase-d-dedup-factory-unlock` 已落账，Task 1 -> Task 4 均已完成；剩余仅为 commit / PR 级交付动作。

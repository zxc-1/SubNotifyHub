# Dynamic Boundary and Exception Governance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不破坏现有外部兼容契约的前提下，补齐 `docs / CI / pre-commit / contract` 护栏闭环，拆掉 `services/dedup` 的主动态边界，并把 `emby_gateway / dashboard_service_loader / runtime.usecases` 三个 `P0` 异常 owner 热点收口到可追踪的显式语义上。

**Architecture:** 实施顺序严格按 spec 执行：先补 `Wave 0` 的 hotspot truth-source 与行为锁，再并行推进 `Wave 1` 的两条主轨道，最后做 `Wave 2` 的文档/基线回写和 `Wave 3` 的低风险兼容 facade 收尾。本计划明确把 `P1` 设为 piggyback-only：只有在某个 `P0` 任务已经显式触碰对应文件且不扩张写集时才允许顺手收口，否则一律延期到下一份 follow-up plan。

**Tech Stack:** Python 3.12、pytest、FastAPI、repo-local governance docs / guardrails、ruff、pre-commit

---

## 2026-04-26 核查状态

- 状态：`not started`
- 已落实：无可确认的计划级落地产物；主线仅有更早期或其他治理线的旁路变更，不能视为本计划实施。
- 未落实：计划专属 contract / thin compat / `tg_polling_runtime` 等产物缺失；`services/dedup` 根包与内层包仍保持动态 facade，API 内部消费者还在直接依赖包根导出。
- 关键证据：`services/dedup/__init__.py`、`services/dedup/services/__init__.py`、`services/dedup/core/__init__.py`、`services/dedup/api/files.py`、`services/dedup/api/clean.py`、`services/dedup/api/groups.py`
- 处理意见：维持未开始判定；若后续重启，应先补专属 spec/plan/contract 真相源。

**Parent Spec:** `docs/superpowers/specs/2026-04-23-dynamic-boundary-and-exception-governance-design.md`

**Execution Note:** 该计划必须在干净的 dedicated worktree 中执行。不要直接复用当前脏工作树；先在新 worktree 上签出实现分支，再按任务顺序推进。

**Machine Truth Sources:**
- `tools/guardrail_targets.py`
- `.pre-commit-config.yaml`
- `docs/CI_LAYERED_STRATEGY.md`
- `docs/GOVERNANCE_LEDGER.md`
- `tools/baselines/broad_exception_paths.txt`
- `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- `tests/contract/test_no_broad_exception_outside_boundaries.py`

## Scope

- 本计划把 `Wave 0 / Wave 1 / Wave 2` 作为当前主线根治范围；`Wave 3` 只保留为条件收尾，不计入本轮主 completion gate。
- 本轮主 implementation 只把 `P0` 作为必做对象。
- `P1`（`services/dedup/models/__init__.py`、`services/dedup/utils/__init__.py`、`domain/tmdb_match/__init__.py`、`services/settings/usecases.py`、`crawler/db/sqlite.py`）不作为本轮主 implementation plan 的必做范围。
- 只有在某个 `P0` 任务已经显式触碰某个 `P1` 文件、且改动保持在对象级最小写集内时，才允许 piggyback；否则必须延期到下一份 follow-up plan。
- `P2`（`integrations/emby/__init__.py`、`services/forward/__init__.py`、`services/admin_auth/__init__.py`）遵循 spec 的“暂不抢跑”口径：只有在 `Wave 1 / Wave 2` 全部完成且内部主干已不再依赖这些兼容路径时，才允许执行条件任务 `Task 8`；否则记录为 follow-up，不得为了做掉 `Wave 3` 逆向扩边。

## File Map

### Wave 0: Guardrail Truth Sources

- Create: `tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py`
- Modify: `tools/guardrail_targets.py`
- Modify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- Modify: `tests/unit/tools/test_guardrail_targets.py`
- Modify: `tests/unit/tools/test_run_guardrails_modes.py`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`

### Wave 1A: `services/dedup` 去代理化

- Create: `tests/unit/test_dedup_root_canonical_imports_rollout.py`
- Modify: `services/dedup/__init__.py`
- Modify: `services/dedup/services/__init__.py`
- Modify: `services/dedup/core/__init__.py`
- Modify: `services/dedup/api/clean.py`
- Modify: `services/dedup/api/config.py`
- Modify: `services/dedup/api/export.py`
- Modify: `services/dedup/api/files.py`
- Modify: `services/dedup/api/groups.py`
- Modify: `services/dedup/api/history.py`
- Modify: `services/dedup/api/monitor.py`
- Modify: `services/dedup/api/notify.py`
- Modify: `services/dedup/api/operations.py`
- Modify: `services/dedup/api/pending.py`
- Modify: `services/dedup/api/schedule.py`
- Modify: `services/dedup/api/templates.py`
- Modify: `services/dedup/api/whitelist.py`
- Modify: `tests/unit/test_dedup_export_api.py`
- Modify: `tests/unit/test_admin_dedup_legacy_alias_observability_prj.py`
- Modify: `tests/unit/test_dedup_package_live_exports_pr66.py`
- Modify: `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
- Modify: `tests/unit/test_dedup_scan_api_live_imports_pr72.py`

### Wave 1B: 异常 owner 收口

- Create: `tests/unit/test_emby_gateway_owner_boundary.py`
- Create: `tests/unit/test_dashboard_service_loader_degradation_contract.py`
- Create: `tests/unit/test_runtime_tg_polling_owner_boundary.py`
- Create: `services/runtime/tg_polling_runtime.py`
- Modify: `services/dedup/emby_gateway.py`
- Modify: `services/pages/dashboard_service_loader.py`
- Modify: `services/runtime/usecases.py`
- Modify: `tests/unit/test_dashboard_service_loader_refactor.py`
- Modify: `tests/unit/test_degraded_result_logging.py`
- Modify: `tests/unit/test_runtime_probe_contract.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`

### Wave 2: 文档回写与 baseline 闭环

- Modify: `docs/EXCEPTION_HANDLING.md`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`

### Wave 3（条件收尾）: 薄 facade 收尾
 
- Create: `tests/contract/test_thin_compat_facades_rollout_contract.py`
- Modify: `integrations/emby/__init__.py`
- Modify: `services/forward/__init__.py`
- Modify: `services/admin_auth/__init__.py`
- Modify: `tests/contract/test_import_path_equivalence.py`
- Modify: `tests/contract/test_forward_bridge_legacy_attr_boundary.py`
- Modify: `tests/contract/test_admin_legacy_alias_boundary.py`
- Modify: `tests/contract/test_submodule_api_properties.py`

## Parallel Execution Topology

- `Stage 0`：`Task 1` 必须串行先做，先补 `Wave 0` 裁判，任何生产实现改动前不允许跳过。
- `Stage 1`：`Task 2` 串行先做；因为 `Task 3` 要收紧 `services/dedup/__init__.py`，必须先把 API 内部消费者从包根 facade 挪走。
- `Stage 2`：`Task 3` 可以与 `Task 4` 并行推进，二者无共享写集。
- `Stage 2-B`：`Task 5`、`Task 6` 必须在 `Task 4` 之后串行执行；三者共享 `tools/baselines/broad_exception_paths.txt` 与 `tests/contract/test_no_broad_exception_outside_boundaries.py`，不得并行写。
- `Stage 3`：`Task 7` 串行收口文档、ledger、baseline 与 repo-local guardrail。
- `Stage 4`：只有 `Task 8` 的 gate 通过时才执行；否则跳过并把未满足条件记入 follow-up。

### Task 1: 先把 `P0` 热点锁进 shared guardrail truth sources

**Files:**
- Create: `tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py`
- Modify: `tools/guardrail_targets.py`
- Modify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- Modify: `tests/unit/tools/test_guardrail_targets.py`
- Modify: `tests/unit/tools/test_run_guardrails_modes.py`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Test: `tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py`
- Test: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- Test: `tests/unit/tools/test_guardrail_targets.py`
- Test: `tests/unit/tools/test_run_guardrails_modes.py`

- [ ] **Step 1: 写失败 contract，锁本轮 `P0` 热点必须同步进 registry / docs / pre-commit 口径**

```python
P0_DYNAMIC_EXCEPTION_HOTSPOTS = [
    "services/dedup/__init__.py",
    "services/dedup/services/__init__.py",
    "services/dedup/core/__init__.py",
    "services/dedup/emby_gateway.py",
    "services/pages/dashboard_service_loader.py",
    "services/runtime/usecases.py",
]


def test_wave0_p0_hotspots_are_locked_across_registry_docs_and_precommit() -> None:
    registry = Path("tools/guardrail_targets.py").read_text(encoding="utf-8")
    precommit = Path(".pre-commit-config.yaml").read_text(encoding="utf-8")
    ci_docs = Path("docs/CI_LAYERED_STRATEGY.md").read_text(encoding="utf-8")
    ledger = Path("docs/GOVERNANCE_LEDGER.md").read_text(encoding="utf-8")

    assert "tools.guardrail_targets pre-commit-check-modularity" in precommit
    for path in P0_DYNAMIC_EXCEPTION_HOTSPOTS:
        assert path in registry
        assert path in ci_docs
        assert path in ledger
```

- [ ] **Step 2: 跑 contract / tool 测试，确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/unit/tools/test_guardrail_targets.py \
  tests/unit/tools/test_run_guardrails_modes.py
```

Expected:
- FAIL，失败点集中在 `STRICT_HOTSPOT_PATHS`、`docs/CI_LAYERED_STRATEGY.md`、`docs/GOVERNANCE_LEDGER.md` 尚未纳入这 6 个 `P0` 路径，或 phase2 contract 尚未校验 `pre-commit`。

- [ ] **Step 3: 写最小实现，补齐 shared registry / docs / contract**

```python
for path in (
    "services/dedup/__init__.py",
    "services/dedup/services/__init__.py",
    "services/dedup/core/__init__.py",
    "services/dedup/emby_gateway.py",
    "services/pages/dashboard_service_loader.py",
    "services/runtime/usecases.py",
):
    assert path in STRICT_HOTSPOT_PATHS
```

要求：
- `tests/contract/test_hotspot_guardrails_phase2_contract.py` 必须显式校验 `.pre-commit-config.yaml` 中仍通过 `tools.guardrail_targets pre-commit-check-modularity` 复用共享 registry。
- `docs/CI_LAYERED_STRATEGY.md` 与 `docs/GOVERNANCE_LEDGER.md` 要补本轮 `P0` 热点与 `Wave 0` 验证口径。
- `Task 1` 只负责补 `Wave 0` 的 hotspot registry / pre-commit / docs 联动，不要提前回写 `emby_gateway / dashboard / tg_polling` 的实现后 owner 语义；这些收口统一留到 `Task 7`。
- 不要在这一步修改任何 `P0` 生产实现文件。

- [ ] **Step 4: 复跑 contract / tool 测试，并对 changed files 跑定向 `ruff`**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/unit/tools/test_guardrail_targets.py \
  tests/unit/tools/test_run_guardrails_modes.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  tools/guardrail_targets.py \
  tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/unit/tools/test_guardrail_targets.py \
  tests/unit/tools/test_run_guardrails_modes.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  tools/guardrail_targets.py \
  tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/unit/tools/test_guardrail_targets.py \
  tests/unit/tools/test_run_guardrails_modes.py \
  docs/CI_LAYERED_STRATEGY.md \
  docs/GOVERNANCE_LEDGER.md
git commit -m "test(governance): 锁定动态边界热点真相源"
```

### Task 2: 先把 `services/dedup/api/*` 内部消费方从包根 facade 上拽下来

**Files:**
- Create: `tests/unit/test_dedup_root_canonical_imports_rollout.py`
- Modify: `services/dedup/api/clean.py`
- Modify: `services/dedup/api/config.py`
- Modify: `services/dedup/api/export.py`
- Modify: `services/dedup/api/files.py`
- Modify: `services/dedup/api/groups.py`
- Modify: `services/dedup/api/history.py`
- Modify: `services/dedup/api/monitor.py`
- Modify: `services/dedup/api/notify.py`
- Modify: `services/dedup/api/operations.py`
- Modify: `services/dedup/api/pending.py`
- Modify: `services/dedup/api/schedule.py`
- Modify: `services/dedup/api/templates.py`
- Modify: `services/dedup/api/whitelist.py`
- Modify: `tests/unit/test_dedup_export_api.py`
- Modify: `tests/unit/test_admin_dedup_legacy_alias_observability_prj.py`
- Modify: `tests/unit/test_dedup_scan_api_live_imports_pr72.py`
- Test: `tests/unit/test_dedup_root_canonical_imports_rollout.py`
- Test: `tests/unit/test_dedup_export_api.py`
- Test: `tests/unit/test_admin_dedup_legacy_alias_observability_prj.py`
- Test: `tests/unit/test_dedup_scan_api_live_imports_pr72.py`

- [ ] **Step 1: 写失败测试，锁 `dedup` API 模块不能再直接 import 包根 facade**

```python
API_MODULES = [
    "services/dedup/api/clean.py",
    "services/dedup/api/config.py",
    "services/dedup/api/export.py",
    "services/dedup/api/files.py",
    "services/dedup/api/groups.py",
    "services/dedup/api/history.py",
    "services/dedup/api/monitor.py",
    "services/dedup/api/notify.py",
    "services/dedup/api/operations.py",
    "services/dedup/api/pending.py",
    "services/dedup/api/schedule.py",
    "services/dedup/api/templates.py",
    "services/dedup/api/whitelist.py",
]


@pytest.mark.parametrize("path", API_MODULES)
def test_dedup_api_modules_do_not_import_root_facade(path: str) -> None:
    source = Path(path).read_text(encoding="utf-8")
    assert "from services.dedup import" not in source
```

- [ ] **Step 2: 跑定向测试，确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_dedup_root_canonical_imports_rollout.py \
  tests/unit/test_dedup_export_api.py \
  tests/unit/test_admin_dedup_legacy_alias_observability_prj.py \
  tests/unit/test_dedup_scan_api_live_imports_pr72.py
```

Expected:
- FAIL，失败点集中在 `services/dedup/api/*` 仍直接 `from services.dedup import ...`。

- [ ] **Step 3: 写最小实现，把 API 层改走 canonical submodules / bootstrap**

```python
from services.dedup.models.clean import CleanRequest
from services.dedup.models.schedule import ScheduleConfig
from services.dedup.models.monitor import MonitorConfig
from services.dedup.services.cleaner import get_cleaner
from services.dedup.services.ingest_monitor import get_ingest_monitor
from services.dedup.services.scheduler import get_scheduler
from services.dedup.services.scanner import get_media_scanner
from services.dedup.stores.config_store import get_config_store
from services.dedup.stores.scan_store import get_scan_store
from services.dedup.stores.operation_log import get_operation_log_store
from services.dedup.stores.template_store import RuleTemplate, get_template_store
from services.dedup.stores.pending_queue import get_pending_queue
from services.dedup.services.notifier import NotifyConfig, get_dedup_notifier
from services.dedup.services.file_ops import get_file_ops_service
from services.dedup.utils.export import export_to_csv
```

要求：
- 内部消费者只改到具体 canonical owner，不再经 `services.dedup` 包根转发。
- 路由 / alias 层现有 HTTP surface 不改。
- 测试里原先通过 monkeypatch `services.dedup` 包根导出的 stub，需要同步改成 monkeypatch canonical module。

- [ ] **Step 4: 复跑定向测试并对 API 文件跑 `ruff`**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_dedup_root_canonical_imports_rollout.py \
  tests/unit/test_dedup_export_api.py \
  tests/unit/test_admin_dedup_legacy_alias_observability_prj.py \
  tests/unit/test_dedup_scan_api_live_imports_pr72.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  services/dedup/api/clean.py \
  services/dedup/api/config.py \
  services/dedup/api/export.py \
  services/dedup/api/files.py \
  services/dedup/api/groups.py \
  services/dedup/api/history.py \
  services/dedup/api/monitor.py \
  services/dedup/api/notify.py \
  services/dedup/api/operations.py \
  services/dedup/api/pending.py \
  services/dedup/api/schedule.py \
  services/dedup/api/templates.py \
  services/dedup/api/whitelist.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  tests/unit/test_dedup_root_canonical_imports_rollout.py \
  services/dedup/api/clean.py \
  services/dedup/api/config.py \
  services/dedup/api/export.py \
  services/dedup/api/files.py \
  services/dedup/api/groups.py \
  services/dedup/api/history.py \
  services/dedup/api/monitor.py \
  services/dedup/api/notify.py \
  services/dedup/api/operations.py \
  services/dedup/api/pending.py \
  services/dedup/api/schedule.py \
  services/dedup/api/templates.py \
  services/dedup/api/whitelist.py \
  tests/unit/test_dedup_export_api.py \
  tests/unit/test_admin_dedup_legacy_alias_observability_prj.py \
  tests/unit/test_dedup_scan_api_live_imports_pr72.py
git commit -m "refactor(dedup): 移除 api 层对包根代理依赖"
```

### Task 3: 把 `dedup` root / services / core lazy barrel 收成显式薄 public seam

**Files:**
- Modify: `services/dedup/__init__.py`
- Modify: `services/dedup/services/__init__.py`
- Modify: `services/dedup/core/__init__.py`
- Modify: `tests/unit/test_dedup_package_live_exports_pr66.py`
- Modify: `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
- Modify: `tests/contract/test_dedup_factory_boundary_contract.py`
- Test: `tests/unit/test_dedup_package_live_exports_pr66.py`
- Test: `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
- Test: `tests/contract/test_dedup_factory_boundary_contract.py`

- [ ] **Step 1: 写失败测试，锁根包与子包不能继续用 `import_module + __getattr__` 承载真实 owner**

```python
def test_dedup_root_package_no_longer_uses_dynamic_barrel() -> None:
    source = Path("services/dedup/__init__.py").read_text(encoding="utf-8")
    assert "from importlib import import_module" not in source
    assert "def __getattr__" not in source


def test_dedup_core_public_api_does_not_export_private_detect_helpers() -> None:
    source = Path("services/dedup/core/__init__.py").read_text(encoding="utf-8")
    assert "_detect_resolution_from_path" not in source
    assert "_detect_codec_from_path" not in source
```

- [ ] **Step 2: 跑导出面测试，确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_dedup_package_live_exports_pr66.py \
  tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py \
  tests/contract/test_dedup_factory_boundary_contract.py
```

Expected:
- FAIL，失败点集中在三个 `__init__.py` 仍保留 lazy barrel，或 `core` 还在公共导出里泄漏私有 helper。

- [ ] **Step 3: 写最小实现，用显式 import 收口 public seam**

```python
from .models.media import MediaFile, DuplicateGroup, DetectorConfig
from .models.scan import ScanOptions, ScanTaskStatus
from .services.cleaner import Cleaner, get_cleaner, reset_cleaner
from .services.scanner import MediaScanner, get_media_scanner
from .stores.task_store import TaskStore, get_task_store

__all__ = [
    "MediaFile",
    "DuplicateGroup",
    "ScanOptions",
    "ScanTaskStatus",
    "Cleaner",
    "get_cleaner",
    "MediaScanner",
    "get_media_scanner",
    "TaskStore",
    "get_task_store",
]
```

要求：
- `services/dedup/__init__.py` 只保留稳定公共 API；内部 factory/gateway helper 不再从包根外露。
- `services/dedup/services/__init__.py` 与 `services/dedup/core/__init__.py` 改成显式 import；不再用 `_EXPORT_MAP + __getattr__`。
- `core` 子包不再导出 `_detect_*` 私有 helper；如仍需使用，直接从具体模块 import。

- [ ] **Step 4: 复跑导出面测试并对三个 `__init__.py` 跑 `ruff`**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_dedup_package_live_exports_pr66.py \
  tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py \
  tests/contract/test_dedup_factory_boundary_contract.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  services/dedup/__init__.py \
  services/dedup/services/__init__.py \
  services/dedup/core/__init__.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  services/dedup/__init__.py \
  services/dedup/services/__init__.py \
  services/dedup/core/__init__.py \
  tests/unit/test_dedup_package_live_exports_pr66.py \
  tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py \
  tests/contract/test_dedup_factory_boundary_contract.py
git commit -m "refactor(dedup): 收紧根包与核心服务导出边界"
```

### Task 4: 先给 `emby_gateway` 补行为锁，再修 `warn_once` owner 归因

**Files:**
- Create: `tests/unit/test_emby_gateway_owner_boundary.py`
- Modify: `services/dedup/emby_gateway.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Test: `tests/unit/test_emby_gateway_owner_boundary.py`
- Test: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Test: `tests/unit/test_dedup_factory_lifecycle.py`

- [ ] **Step 1: 写失败测试，锁运行期异常不允许继续伪装成 `__init__`**

```python
@pytest.mark.asyncio
def test_emby_gateway_runtime_warns_do_not_reuse_init_site(monkeypatch: pytest.MonkeyPatch) -> None:
    module = importlib.import_module("services.dedup.emby_gateway")
    warn_calls: list[dict[str, object]] = []
    monkeypatch.setattr(module.logger, "warn_once", lambda message, **kwargs: warn_calls.append(kwargs))

    gateway = module.EmbyGateway("http://emby.local", "token")
    
    async def _fake_http_client() -> object:
        return object()

    async def _fake_item_counts(_http: object) -> dict[str, int]:
        return {"MovieCount": 1, "SeriesCount": 2}

    async def _boom_libraries(_http: object) -> list[dict[str, object]]:
        raise RuntimeError("libraries exploded")

    async def _fake_total_size(_http: object) -> tuple[int, str | None]:
        return 0, None

    monkeypatch.setattr(gateway, "_get_http_client", _fake_http_client)
    monkeypatch.setattr(gateway, "_get_item_counts", _fake_item_counts)
    monkeypatch.setattr(gateway, "_get_libraries", _boom_libraries)
    monkeypatch.setattr(gateway, "_get_total_size_fast", _fake_total_size)

    result = await gateway.get_library_stats()

    assert warn_calls
    assert result["movie_count"] == 1
    assert all(call.get("site") != "__init__" for call in warn_calls)
    assert all(call.get("key") != "ignored:__init__" for call in warn_calls)
```

- [ ] **Step 2: 跑行为锁和 broad-exception contract，确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_emby_gateway_owner_boundary.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py \
  tests/unit/test_dedup_factory_lifecycle.py
```

Expected:
- FAIL，失败点集中在 `site="__init__"` / `key="ignored:__init__"` 仍存在，或 broad-exception baseline 与新的 owner 语义不一致。

- [ ] **Step 3: 写最小实现，按运行期 owner 拆归因并收窄异常**

```python
def _warn_best_effort(self, *, site: str, reason: str, exc: Exception) -> None:
    logger.warn_once(
        "Emby 网关已降级继续：请结合 site / reason / traceback 排查。",
        key=f"emby_gateway|{site}|{reason}|{type(exc).__name__}",
        site=site,
        exc=exc,
    )


except (TypeError, ValueError) as exc:
    self._warn_best_effort(site="_get_total_size_fast.size_parse", reason="invalid_size", exc=exc)
```

要求：
- 不允许再把运行期 warn 统一打成 `__init__`。
- 能收窄类型的地方优先收窄，不要继续保留无意义 `except Exception`。
- 同步更新 `tools/baselines/broad_exception_paths.txt` 与理由映射，保持 machine truth source 一致。

- [ ] **Step 4: 复跑行为锁 / contract / lifecycle，并对网关文件跑 `ruff`**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_emby_gateway_owner_boundary.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py \
  tests/unit/test_dedup_factory_lifecycle.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check services/dedup/emby_gateway.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  tests/unit/test_emby_gateway_owner_boundary.py \
  services/dedup/emby_gateway.py \
  tools/baselines/broad_exception_paths.txt \
  tests/contract/test_no_broad_exception_outside_boundaries.py
git commit -m "fix(dedup): 修正 emby 网关异常归因"
```

### Task 5: 收紧 `dashboard_service_loader` 的降级语义，不再一锅炖成“未配置”

**Files:**
- Create: `tests/unit/test_dashboard_service_loader_degradation_contract.py`
- Modify: `services/pages/dashboard_service_loader.py`
- Modify: `tests/unit/test_dashboard_service_loader_refactor.py`
- Modify: `tests/unit/test_degraded_result_logging.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Test: `tests/unit/test_dashboard_service_loader_degradation_contract.py`
- Test: `tests/unit/test_dashboard_service_loader_refactor.py`
- Test: `tests/unit/test_degraded_result_logging.py`
- Test: `tests/contract/test_no_broad_exception_outside_boundaries.py`

- [ ] **Step 1: 写失败测试，锁 settings/provider 失败必须保留真实 owner 语义**

```python
@pytest.mark.asyncio
async def test_dashboard_loader_marks_config_error_instead_of_plain_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    loader = importlib.import_module("services.pages.dashboard_service_loader")

    class _BrokenSettings:
        @property
        def EMBY_BASE_URL(self) -> str:
            raise RuntimeError("broken env access")

        EMBY_API_KEY = "token"
        TG_BOT_TOKEN = "tg-token"
        CLOUD115_COOKIE = "cookie"
        MEDIAHELP_BASE = "http://mediahelp.local"
        MEDIAHELP_BASE_URL = ""
        TG_BOT_MODE = "polling"

    fake_store = types.ModuleType("douban_hotlist.store")
    fake_store.list_subscriptions = lambda: []
    monkeypatch.setitem(sys.modules, "douban_hotlist.store", fake_store)

    async def _fake_recent_added(**_: object) -> list[dict[str, object]]:
        return []

    monkeypatch.setattr(loader, "load_emby_recent_added", _fake_recent_added)

    result = await loader.load_dashboard_service_context(
        app=SimpleNamespace(state=SimpleNamespace()),
        cur_settings=_BrokenSettings(),
        runtime_mediahelp={"have_token": True},
        health={"services": {"emby": {}, "telegram": {}, "cloud115": {}, "mediahelp": {}}},
        recent_context_task=asyncio.sleep(0, result={"recent_items": []}),
        recent_total=0,
    )

    assert result["services"]["emby_label"] == "配置异常"
```

- [ ] **Step 2: 跑 loader 降级测试，确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_dashboard_service_loader_degradation_contract.py \
  tests/unit/test_dashboard_service_loader_refactor.py \
  tests/unit/test_degraded_result_logging.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py
```

Expected:
- FAIL，失败点集中在 loader 仍把配置读取错误压成默认值 / “未配置”，且 broad-exception baseline 仍保留旧 owner 语义。

- [ ] **Step 3: 写最小实现，把配置读取 / provider 降级拆成显式 helper**

```python
def _safe_setting_str(settings: Any, *names: str, source: str) -> tuple[str, bool]:
    for name in names:
        try:
            value = str(getattr(settings, name, "") or "").strip()
        except Exception as exc:
            best_effort_log(
                logger,
                "读取 dashboard 配置失败（已降级）",
                throttle_key=f"dashboard_config:{source}",
                degraded=build_degraded_context(
                    source=source,
                    reason=type(exc).__name__,
                    recovered_by="load_dashboard_service_context",
                    impact_scope="dashboard",
                ),
                site=source,
            )
            return "", True
        if value:
            return value, False
    return "", False


def _resolve_emby_config(settings: Any) -> tuple[bool, str | None]:
    base_url, base_error = _safe_setting_str(settings, "EMBY_BASE_URL", source="dashboard.emby.base_url")
    api_key, key_error = _safe_setting_str(settings, "EMBY_API_KEY", source="dashboard.emby.api_key")
    if base_error or key_error:
        return False, "配置异常"
    if not base_url or not api_key:
        return False, "未配置"
    return True, None


def _load_hotlist_stats() -> dict[str, int]:
    from douban_hotlist.store import list_subscriptions

    subscriptions = list_subscriptions() or []
    return {
        "hotlist_count": len(subscriptions),
        "active_lists": len({sub.get("list_key") for sub in subscriptions if isinstance(sub, dict) and sub.get("list_key")}),
    }
```

要求：
- `douban_hotlist` 失败、配置读取失败、health/provider 失败分别保留各自 owner。
- 配置读取失败时，页面状态应区分“未配置”和“配置异常”。
- 使用现有 `best_effort_log / build_degraded_context` 体系，不要再造第二套降级字段格式。

- [ ] **Step 4: 复跑 loader / degraded logging / contract，并对 loader 文件跑 `ruff`**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_dashboard_service_loader_degradation_contract.py \
  tests/unit/test_dashboard_service_loader_refactor.py \
  tests/unit/test_degraded_result_logging.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check services/pages/dashboard_service_loader.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  tests/unit/test_dashboard_service_loader_degradation_contract.py \
  services/pages/dashboard_service_loader.py \
  tests/unit/test_dashboard_service_loader_refactor.py \
  tests/unit/test_degraded_result_logging.py \
  tools/baselines/broad_exception_paths.txt \
  tests/contract/test_no_broad_exception_outside_boundaries.py
git commit -m "fix(dashboard): 收紧服务聚合降级语义"
```

### Task 6: 拆开 TG polling 的 owner，别再让 `runtime.usecases` 把锅全背成一坨

**Files:**
- Create: `services/runtime/tg_polling_runtime.py`
- Create: `tests/unit/test_runtime_tg_polling_owner_boundary.py`
- Modify: `services/runtime/usecases.py`
- Modify: `tests/unit/test_runtime_probe_contract.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Test: `tests/unit/test_runtime_tg_polling_owner_boundary.py`
- Test: `tests/unit/test_runtime_probe_contract.py`
- Test: `tests/contract/test_no_broad_exception_outside_boundaries.py`

- [ ] **Step 1: 写失败测试，锁 `apply_tg_polling` 不再独占 service lookup / legacy stop / legacy start 逻辑**

```python
def test_runtime_usecases_moves_tg_polling_owner_helpers_out_of_main_file() -> None:
    source = Path("services/runtime/usecases.py").read_text(encoding="utf-8")
    assert "async def _resolve_tg_polling_service(" not in source
    assert "async def _stop_legacy_tg_polling(" not in source
    assert "async def _start_legacy_tg_polling(" not in source


@pytest.mark.asyncio
async def test_apply_tg_polling_logs_owner_specific_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = importlib.import_module("services.runtime.usecases")
    polling_runtime = importlib.import_module("services.runtime.tg_polling_runtime")
    warn_calls: list[dict[str, object]] = []

    log = SimpleNamespace(
        warn=lambda message, **kwargs: warn_calls.append(kwargs),
        warn_once=lambda message, **kwargs: warn_calls.append(kwargs),
        run=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
        detail=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
    )
    app = SimpleNamespace(state=SimpleNamespace(service_manager=object()))
    settings = SimpleNamespace(TG_BOT_INBOUND_ENABLED=True, TG_BOT_MODE="polling", TG_BOT_TOKEN="token")

    monkeypatch.setattr(runtime, "get_settings", lambda: settings)

    async def _boom_lookup(_app: object) -> object:
        raise RuntimeError("lookup failed")

    monkeypatch.setattr(polling_runtime, "resolve_tg_polling_service", _boom_lookup)

    await runtime.apply_tg_polling(app, [], log=log)

    assert warn_calls[-1]["site"] == "tg_polling.lookup_service"
```

- [ ] **Step 2: 跑 owner-boundary / probe / contract，确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_runtime_tg_polling_owner_boundary.py \
  tests/unit/test_runtime_probe_contract.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py
```

Expected:
- FAIL，失败点集中在 `usecases.py` 仍保留 TG polling 细分 owner 逻辑，或 broad catch / warn 语义仍是总 catch。

- [ ] **Step 3: 写最小实现，把 TG polling 细分 owner 拆到独立模块**

```python
async def resolve_tg_polling_service(app: Any) -> Any | None:
    svc_mgr = getattr(app.state, "service_manager", None)
    if svc_mgr is None:
        return None
    for svc in getattr(svc_mgr, "services", []) or []:
        if getattr(svc, "name", "") == "tg_polling":
            return svc
    return None


async def stop_legacy_tg_polling(app: Any, *, log: Any) -> None:
    legacy_task = getattr(app.state, "tg_poll_task", None)
    legacy_evt = getattr(app.state, "tg_poll_stop", None)
    if legacy_evt is not None:
        legacy_evt.set()
    if legacy_task is not None:
        await stop_task(legacy_task, log=log)
    app.state.tg_poll_task = None
    app.state.tg_poll_stop = None


async def start_legacy_tg_polling(app: Any, *, log: Any) -> None:
    from tg_bot.infra.polling import run_polling

    stop_evt = asyncio.Event()
    app.state.tg_poll_stop = stop_evt
    app.state.tg_poll_task = create_task_logged(run_polling(stop_evt), name="tg_polling", log=log)
```

要求：
- `services/runtime/usecases.py` 只保留 orchestration；具体 owner helper 落到 `services/runtime/tg_polling_runtime.py`。
- `service_manager`、legacy task、stop event 的失败语义分开记录，site 必须能直接定位 owner。
- broad-exception baseline 与理由映射同步更新。

- [ ] **Step 4: 复跑 owner-boundary / probe / contract，并对 runtime 文件跑 `ruff`**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_runtime_tg_polling_owner_boundary.py \
  tests/unit/test_runtime_probe_contract.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  services/runtime/usecases.py \
  services/runtime/tg_polling_runtime.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  services/runtime/tg_polling_runtime.py \
  tests/unit/test_runtime_tg_polling_owner_boundary.py \
  services/runtime/usecases.py \
  tests/unit/test_runtime_probe_contract.py \
  tools/baselines/broad_exception_paths.txt \
  tests/contract/test_no_broad_exception_outside_boundaries.py
git commit -m "refactor(runtime): 拆分 tg 轮询 owner 边界"
```

### Task 7: 回写异常治理文档和 baseline，跑 `Wave 2` 闭环验证

**Files:**
- Modify: `docs/EXCEPTION_HANDLING.md`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py`
- Modify: `tools/baselines/broad_exception_paths.txt`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Test: `tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py`
- Test: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Test: `tests/unit/tools/test_run_guardrails_modes.py`

- [ ] **Step 1: 写失败 contract，锁 `Wave 2` 文档与 baseline 必须反映本轮新口径**

```python
def test_exception_docs_and_ledger_record_dynamic_boundary_wave() -> None:
    text = Path("docs/EXCEPTION_HANDLING.md").read_text(encoding="utf-8")
    assert "dedup Emby 网关恢复边界" in text
    assert "dashboard service 聚合降级边界" in text
    assert "tg_polling.lookup_service" in text
```

- [ ] **Step 2: 跑 contract / tool 测试，确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py \
  tests/unit/tools/test_run_guardrails_modes.py
```

Expected:
- FAIL，失败点集中在 `docs/EXCEPTION_HANDLING.md`、ledger 或 baseline 仍未对齐新的 owner 语义。

- [ ] **Step 3: 写最小实现，回写文档与 baseline 真相源**

```markdown
### Dynamic boundary / exception governance wave

- `dedup` root facade 只保留稳定公共 seam
- `emby_gateway` 的 runtime warn 必须带真实 owner site
- `dashboard_service_loader` 的配置异常必须区别于未配置
- `runtime` TG polling 失败按 owner 分段记录
```

要求：
- `docs/EXCEPTION_HANDLING.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/GOVERNANCE_LEDGER.md` 三处口径一致。
- `tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py` 不要只锁字面文本，要同时锁 machine truth source。
- broad-exception baseline 只能做“收窄 / 换 owner / 更新理由”方向的同步，不允许给新增宽 catch 洗白。
- `Task 7` 只回写实现后 owner 语义、baseline 理由与 `Wave 2` 验证口径；不要重新改写 `Task 1` 已锁定的 `P0` hotspot 名单，除非 spec 本身发生变更。

- [ ] **Step 4: 复跑 contract，并执行 repo-local guardrail 命令**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py \
  tests/unit/tools/test_run_guardrails_modes.py && \
PYTHONPATH=. .venv/bin/python3.12 -m tools.run_guardrails --mode local
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add \
  docs/EXCEPTION_HANDLING.md \
  docs/CI_LAYERED_STRATEGY.md \
  docs/GOVERNANCE_LEDGER.md \
  tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py \
  tools/baselines/broad_exception_paths.txt \
  tests/contract/test_no_broad_exception_outside_boundaries.py
git commit -m "docs(governance): 回写动态边界治理闭环"
```

### Task 8（条件收尾）: 仅在内部主干已不再依赖兼容路径时，再把低风险 facade 收成显式薄 re-export

**Files:**
- Create: `tests/contract/test_thin_compat_facades_rollout_contract.py`
- Modify: `integrations/emby/__init__.py`
- Modify: `services/forward/__init__.py`
- Modify: `services/admin_auth/__init__.py`
- Modify: `tests/contract/test_import_path_equivalence.py`
- Modify: `tests/contract/test_forward_bridge_legacy_attr_boundary.py`
- Modify: `tests/contract/test_admin_legacy_alias_boundary.py`
- Modify: `tests/contract/test_submodule_api_properties.py`
- Test: `tests/contract/test_thin_compat_facades_rollout_contract.py`
- Test: `tests/contract/test_import_path_equivalence.py`
- Test: `tests/contract/test_forward_bridge_legacy_attr_boundary.py`
- Test: `tests/contract/test_admin_legacy_alias_boundary.py`
- Test: `tests/contract/test_submodule_api_properties.py`

- [ ] **Step 1: 先跑 gate，确认内部主干已经不再依赖这三条兼容路径**

Run:

```bash
rg -n "from (integrations\\.emby|services\\.forward|services\\.admin_auth) import|import (integrations\\.emby|services\\.forward|services\\.admin_auth)" \
  services tests
```

Expected:
- 若命中仍包括主干实现文件或新的运行期依赖，停止 `Task 8`，把原因记录到 follow-up；不要为了完成本任务去逆向扩边。
- 只有当命中结果只剩 legacy alias / compat contract / 明确保留的过渡测试时，才继续后续步骤。

- [ ] **Step 2: 写失败 contract，锁这些 facade 只能是显式薄导出**

```python
@pytest.mark.parametrize(
    "path",
    [
        "integrations/emby/__init__.py",
        "services/forward/__init__.py",
        "services/admin_auth/__init__.py",
    ],
)
def test_thin_facades_no_longer_use_dynamic_import_proxy(path: str) -> None:
    source = Path(path).read_text(encoding="utf-8")
    assert "from importlib import import_module" not in source
    assert "def __getattr__" not in source
```

- [ ] **Step 3: 跑兼容 facade contract，确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_thin_compat_facades_rollout_contract.py \
  tests/contract/test_import_path_equivalence.py \
  tests/contract/test_forward_bridge_legacy_attr_boundary.py \
  tests/contract/test_admin_legacy_alias_boundary.py \
  tests/contract/test_submodule_api_properties.py
```

Expected:
- FAIL，失败点集中在三个 facade 仍依赖 `import_module + __getattr__`。

- [ ] **Step 4: 写最小实现，保留兼容导入路径但改成显式薄 re-export**

```python
from .client import EmbyApiError, EmbyClient

__all__ = [
    "EmbyApiError",
    "EmbyClient",
]
```

要求：
- 对外兼容导入路径继续可用。
- facade 不能承载任何额外逻辑、日志或动态决策。
- 若需要 typing 兼容，可补 `.pyi` 或显式 `__all__`，但不要再回到动态代理。

- [ ] **Step 5: 复跑 facade contract，并对三个 facade 跑 `ruff`**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_thin_compat_facades_rollout_contract.py \
  tests/contract/test_import_path_equivalence.py \
  tests/contract/test_forward_bridge_legacy_attr_boundary.py \
  tests/contract/test_admin_legacy_alias_boundary.py \
  tests/contract/test_submodule_api_properties.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  integrations/emby/__init__.py \
  services/forward/__init__.py \
  services/admin_auth/__init__.py
```

Expected:
- PASS

- [ ] **Step 6: 提交**

```bash
git add \
  tests/contract/test_thin_compat_facades_rollout_contract.py \
  integrations/emby/__init__.py \
  services/forward/__init__.py \
  services/admin_auth/__init__.py \
  tests/contract/test_import_path_equivalence.py \
  tests/contract/test_forward_bridge_legacy_attr_boundary.py \
  tests/contract/test_admin_legacy_alias_boundary.py \
  tests/contract/test_submodule_api_properties.py
git commit -m "refactor(compat): 收紧薄兼容导出门面"
```

## Final Verification Bundle

在 `Task 1` 到 `Task 7` 完成后，必须先显式执行以下主线整体验证，再允许宣称“已根治主线 P0 热点”：

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_dynamic_boundary_exception_governance_rollout_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py \
  tests/contract/test_dedup_factory_boundary_contract.py \
  tests/unit/tools/test_guardrail_targets.py \
  tests/unit/tools/test_run_guardrails_modes.py \
  tests/unit/test_dedup_root_canonical_imports_rollout.py \
  tests/unit/test_dedup_package_live_exports_pr66.py \
  tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py \
  tests/unit/test_dedup_export_api.py \
  tests/unit/test_dedup_scan_api_live_imports_pr72.py \
  tests/unit/test_emby_gateway_owner_boundary.py \
  tests/unit/test_dashboard_service_loader_degradation_contract.py \
  tests/unit/test_runtime_tg_polling_owner_boundary.py \
  tests/unit/test_runtime_probe_contract.py && \
PYTHONPATH=. .venv/bin/python3.12 -m tools.run_guardrails --mode local
```

Expected:
- 全部 PASS；若任一 contract / guardrail 失败，不得宣称“已根治”。

如果 `Task 8` gate 通过并已实际执行，再额外运行以下 `Wave 3` 条件验证：

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_thin_compat_facades_rollout_contract.py \
  tests/contract/test_import_path_equivalence.py \
  tests/contract/test_forward_bridge_legacy_attr_boundary.py \
  tests/contract/test_admin_legacy_alias_boundary.py \
  tests/contract/test_submodule_api_properties.py && \
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  integrations/emby/__init__.py \
  services/forward/__init__.py \
  services/admin_auth/__init__.py
```

Expected:
- PASS；若 `Task 8` 未执行，则不把 `Wave 3` 验证计入本轮主线 completion gate。

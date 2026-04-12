# Hotspot Governance Logging Fail-Open Runtime Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在遵守 `2026-04-08` hotspot master spec 的前提下，把 `Logging` 这条 `Phase D` 横切热点收口成“显式 fallback contract + formatter/filter/bootstrap owner 模块”，不再让 `core/logging/logging_setup.py` 同时承载 formatter、filter、init 和 diagnostics policy。

**Architecture:** 本计划只覆盖 `core/logging/logging_setup.py` 及其直接横切写集，不碰 TG、crawler、share resolver、dedup 或 parser 主体。当前线程已显式完成 `Phase D` unlock，实际执行顺序为“先锁 fallback contract，再拆 formatter owner，最后拆 filter/bootstrap owner，并清理 `logging_setup.py` 中未再被引用的 legacy dead code”。

**Tech Stack:** Python 3.12、pytest、Python logging、repo-local governance docs/ledger

---

## Scope

- 上位 spec：
  - `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- 本计划只处理 `Logging` 共享写集：
  - `core/logging/logging_setup.py`
  - `docs/GOVERNANCE_LEDGER.md`
- 预计新增 owner 文件：
  - `core/logging/formatter_builders.py`
  - `core/logging/context_filters.py`
  - `core/logging/logging_bootstrap.py`
  - `tests/contract/test_logging_phase_d_contract.py`
- 本计划明确不包含：
  - `core/logging/best_effort.py`
  - `services/crawler/*`
  - `tg_bot/*`
  - `application/usecases/share_resolver/*`
  - `services/dedup/*`

## Phase / Gate 前提

- 这是 `Phase D` 计划。
- 当前线程已在 `docs/GOVERNANCE_LEDGER.md` 落下当前有效的 `phase-d-logging-fail-open-unlock`，因此 Task 2 ~ Task 3 的结构治理已获准执行并已完成。
- `phase-d-logging-fail-open-unlock` 的 `owner code write set` 维持在 `core/logging/*` 主体；`ancillary write set` 只包含测试文件、`docs/GOVERNANCE_LEDGER.md` 和当前 plan 文档。
- 旧的 `logging-phase-d-blocked` 仅保留为历史 gate 记录，不再是当前态限制。

## 当前状态快照（2026-04-12 仓库静态核对）

| 面向 | 当前状态 | 当前结论 |
| --- | --- | --- |
| fallback 行为锁 | `存在` | `tests/unit/test_logging_setup_fallbacks.py` 当前可通过，已有 fail-open/fallback 回归。 |
| 结构收口 | `已完成` | `formatter_builders.py`、`context_filters.py`、`logging_bootstrap.py` 已成为当前 owner；`logging_setup.py` 收口为 compat facade，并补清 `_legacy_*` dead code。 |
| Task 1 gate / blocked contract | `已完成` | `tests/contract/test_logging_phase_d_contract.py` 已锁住“ledger 必须存在 unlock 或 blocked 记录”，并与 fallback bundle 一起 fresh 通过。 |
| Phase D 审批 | `已完成` | 当前 ledger 已落 `phase-d-logging-fail-open-unlock`；`logging-phase-d-blocked` 仅保留为历史记录。 |

## File Map

### Gate / Contract

- Modify: `docs/GOVERNANCE_LEDGER.md`
- Create: `tests/contract/test_logging_phase_d_contract.py`
- Modify: `tests/unit/test_logging_setup_fallbacks.py`

### Formatter Owner

- Create: `core/logging/formatter_builders.py`
- Modify: `core/logging/logging_setup.py`
- Modify: `tests/unit/test_logging_setup_fallbacks.py`

### Filter / Bootstrap Owner

- Create: `core/logging/context_filters.py`
- Create: `core/logging/logging_bootstrap.py`
- Modify: `core/logging/logging_setup.py`
- Modify: `tests/unit/test_logging_setup_fallbacks.py`

### Task 1: 先核 `Phase D` unlock，没审批就老老实实停下

**Files:**
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Create: `tests/contract/test_logging_phase_d_contract.py`
- Modify: `tests/unit/test_logging_setup_fallbacks.py`

- [x] **Step 1: 先写红测，锁 ledger 必须有 `phase-d-logging-fail-open-unlock` 或显式 blocked 记录**

```python
def test_logging_phase_d_contract_requires_unlock_or_blocked_record() -> None:
    text = Path("docs/GOVERNANCE_LEDGER.md").read_text(encoding="utf-8")
    assert "phase-d-logging-fail-open-unlock" in text or "logging-phase-d-blocked" in text
```

- [x] **Step 2: 跑红测确认当前 ledger 还没 dedicated record**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_logging_phase_d_contract.py tests/unit/test_logging_setup_fallbacks.py`
Expected: FAIL

- [x] **Step 3: 先以 blocked 记录锁住 gate，再在显式 unlock 后进入结构拆分**

```markdown
### logging-phase-d-blocked

- evidence link: `2026-04-12 fallback tests PASS；未见 phase-d-logging-fail-open-unlock，结构拆分仍 blocked。`
```

- [x] **Step 4: 复跑 gate / fallback contract**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_logging_phase_d_contract.py tests/unit/test_logging_setup_fallbacks.py`
Expected: PASS

- [x] **Step 5: 提交**

```bash
git add docs/GOVERNANCE_LEDGER.md tests/contract/test_logging_phase_d_contract.py tests/unit/test_logging_setup_fallbacks.py
git commit -m "docs(logging): 标记 phase d gate 状态"
```

### Task 2: 只有在 unlock 后，才把 formatter builder 抽出去

**Files:**
- Create: `core/logging/formatter_builders.py`
- Modify: `core/logging/logging_setup.py`
- Modify: `tests/unit/test_logging_setup_fallbacks.py`

- [x] **Step 1: 先写红测，锁 `logging_setup.py` 不再自持 formatter builder**

```python
from pathlib import Path


def test_logging_setup_source_no_longer_keeps_formatter_builders() -> None:
    source = Path("core/logging/logging_setup.py").read_text(encoding="utf-8")
    assert "def _build_console_formatter" not in source
    assert "def _build_file_formatter" not in source
```

- [x] **Step 2: 跑红测确认 builder 仍在旧文件**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py`
Expected: FAIL

- [x] **Step 3: 写最小实现，新增 `formatter_builders.py`**

```python
def build_console_formatter(*, style: str, use_color: bool) -> logging.Formatter: ...

def build_file_formatter(*, style: str) -> logging.Formatter: ...
```

`logging_setup.py` 改为只 import 这些 builder。

- [x] **Step 4: 复跑 fallback bundle**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py tests/contract/test_logging_phase_d_contract.py`
Expected: PASS

- [x] **Step 5: 提交**

```bash
git add core/logging/formatter_builders.py core/logging/logging_setup.py tests/unit/test_logging_setup_fallbacks.py
git commit -m "refactor(logging): 抽离 formatter builder owner"
```

### Task 3: 继续把 filter / bootstrap owner 抽出去，让 `logging_setup.py` 只剩 compat facade

**Files:**
- Create: `core/logging/context_filters.py`
- Create: `core/logging/logging_bootstrap.py`
- Modify: `core/logging/logging_setup.py`
- Modify: `tests/unit/test_logging_setup_fallbacks.py`

- [x] **Step 1: 先写红测，锁 `logging_setup.py` 不再自持 filter / init pipeline**

```python
from pathlib import Path


def test_logging_setup_source_no_longer_keeps_filters_or_init_logging() -> None:
    source = Path("core/logging/logging_setup.py").read_text(encoding="utf-8")
    assert "class ContextKindFilter" not in source
    assert "def init_logging(" not in source
```

- [x] **Step 2: 跑红测确认 filter / init 还在旧文件**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py tests/contract/test_logging_phase_d_contract.py`
Expected: FAIL

- [x] **Step 3: 写最小实现，新增 `context_filters.py` / `logging_bootstrap.py`**

```python
class ContextKindFilter(logging.Filter): ...

def init_logging(level_name: str) -> None: ...
```

`logging_setup.py` 只保留兼容导出与 thin wrapper。

- [x] **Step 4: 复跑最终 logging bundle**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py tests/contract/test_logging_phase_d_contract.py`
Expected: PASS

- [x] **Step 5: 提交**

```bash
git add core/logging/context_filters.py core/logging/logging_bootstrap.py core/logging/logging_setup.py tests/unit/test_logging_setup_fallbacks.py
git commit -m "refactor(logging): 收口 filter 与 bootstrap owner"
```

## Final Verification Bundle

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py tests/contract/test_logging_phase_d_contract.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_core_logging_package_live_exports_pr76.py tests/contract/test_structured_log_properties.py tests/contract/test_logging_color_properties.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths core/logging/logging_setup.py`

## Review Loop

- `2026-04-12` Iteration 1：本地 review 发现红测命令使用 `pytest -k` 过滤会让新增测试名与选择器耦合，已改成直接跑完整目标文件。
- `2026-04-12` Iteration 2：reviewer 通道出现 `429 / shutdown`，未返回可操作 finding；主代理补做 gate、scope、文件映射与命令一致性复核，当前未发现未处理的硬问题。
- `2026-04-12` Iteration 3：主代理按 Task 1 落地 `tests/contract/test_logging_phase_d_contract.py` 与 `logging-phase-d-blocked` 台账；fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_logging_phase_d_contract.py tests/unit/test_logging_setup_fallbacks.py` 通过，确认在没有 `phase-d-logging-fail-open-unlock` 前仍只允许停在 blocked 状态。
- `2026-04-12` Iteration 4：当前线程 owner 显式批准提前 unlock 后，Task 2-3 已完成 formatter owner、filter/bootstrap owner 拆分；fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py tests/contract/test_logging_phase_d_contract.py` 通过。
- `2026-04-12` Iteration 5：主代理补加 `tests/unit/test_logging_setup_fallbacks.py::test_logging_setup_source_no_longer_keeps_legacy_runtime_owners` 红测，清理 `core/logging/logging_setup.py` 中 `_legacy_*` dead code；fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_logging_setup_fallbacks.py tests/contract/test_logging_phase_d_contract.py tests/unit/test_core_logging_package_live_exports_pr76.py tests/contract/test_structured_log_properties.py tests/contract/test_logging_color_properties.py` 通过，`PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths core/logging/logging_setup.py` exit 0。

## Execution Handoff

- 推荐执行方式：`Subagent-Driven`
- 当前状态：`phase-d-logging-fail-open-unlock` 已落账，Task 1 -> Task 3 均已完成；剩余仅为 commit / PR 级交付动作。

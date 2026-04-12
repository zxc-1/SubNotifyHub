# Hotspot Governance Share Resolver Decision Owner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在遵守 `2026-04-08` hotspot master spec 的前提下，把 `Share Resolver` 这条 `Phase C` decision-owner 共享写集收口成“稳定 payload contract + 分阶段 owner 模块”，不再让 `tmdb_lookup_parts.py / flow_candidate_helpers.py / decision_rules.py` 三个胖文件继续同时承载 hint、lock、scoring、auto-pick 和输出组装。

**Architecture:** 本计划只覆盖 `Share Resolver` 主共享写集，不碰 parser 主治理、TG 入口链、Cloud115 offline entry、dedup 或 logging。执行顺序固定为“先锁 payload / decision contract，再拆 TMDB stage owner，最后拆 decision / result owner”，并且必须晚于 `phase-b-parser-gate-unlock` 生效后才能启动。

**Tech Stack:** Python 3.12、pytest、share resolver usecases、repo-local governance docs/ledger

---

## Scope

- 上位 spec：
  - `docs/superpowers/specs/2026-04-06-hotspot-governance-next-wave-design.md`
  - `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- 本计划只处理 `Share Resolver` 共享写集：
  - `application/usecases/share_resolver/tmdb_lookup_parts.py`
  - `application/usecases/share_resolver/flow_candidate_helpers.py`
  - `application/usecases/share_resolver/decision_rules.py`
  - `application/usecases/share_resolver/flow_types.py`
  - `docs/GOVERNANCE_LEDGER.md`
- 预计新增 owner 文件：
  - `application/usecases/share_resolver/tmdb_stage_a.py`
  - `application/usecases/share_resolver/tmdb_stage_b.py`
  - `application/usecases/share_resolver/candidate_locking.py`
  - `application/usecases/share_resolver/decision_result_builder.py`
  - `tests/contract/test_share_resolver_phase_c_payload_contract.py`
- 本计划明确不包含：
  - `tg_bot/common/parser.py`
  - `tg_bot/features/share/*`
  - `tg_bot/app/handlers_cloud115.py`
  - `tg_bot/features/type_hub/type_hub_usecase.py`
  - `services/dedup/*`
  - `core/logging/*`

## Phase / Gate 前提

- 这是 `Phase C` 计划，必须晚于 `phase-b-parser-gate-unlock`。
- 开始执行前，`docs/GOVERNANCE_LEDGER.md` 中必须已存在当前有效的 `phase-b-parser-gate-unlock` 记录；没有这条记录时，执行者必须先停回 parser 侧 plan。
- 真正开工前，再在 `docs/GOVERNANCE_LEDGER.md` 追加一条新的计划级审批记录，建议标题为 `plan-share-resolver-phase-c`。
- `plan-share-resolver-phase-c` 的 `owner code write set` 只允许包含本计划共享写集代码文件；`ancillary write set` 只允许测试文件、`docs/GOVERNANCE_LEDGER.md` 和当前 plan 文档。

## 当前状态快照（2026-04-12 仓库静态核对）

| 面向 | 当前状态 | 当前结论 |
| --- | --- | --- |
| 行为锁 | `存在` | `tests/unit/test_tmdb_lookup_detail_budget.py`、`tests/contract/test_tmdb_lookup_short_circuit_contract.py`、`tests/unit/test_share_resolver_tmdb_payload_contract.py` 当前可通过，已有预算与 payload 行为锁。 |
| 结构收口 | `缺失` | `tmdb_lookup_parts.py`、`flow_candidate_helpers.py`、`decision_rules.py` 仍分别有 `953 / 898 / 910` 行，hint、candidate、decision 真实 owner 仍分散。 |
| decision contract | `部分存在` | 目前缺 dedicated Phase C contract 去锁 `decision_name / auto_pick / used_match_context / payload fields` 这类决策中心输出。 |

## File Map

### Payload / Decision Contract

- Create: `tests/contract/test_share_resolver_phase_c_payload_contract.py`
- Modify: `tests/unit/test_tmdb_lookup_detail_budget.py`
- Modify: `tests/unit/test_share_resolver_tmdb_payload_contract.py`
- Modify: `application/usecases/share_resolver/flow_types.py`

### TMDB Stage Owner

- Create: `application/usecases/share_resolver/tmdb_stage_a.py`
- Create: `application/usecases/share_resolver/tmdb_stage_b.py`
- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- Modify: `tests/contract/test_tmdb_lookup_short_circuit_contract.py`

### Candidate Lock / Decision Result

- Create: `application/usecases/share_resolver/candidate_locking.py`
- Create: `application/usecases/share_resolver/decision_result_builder.py`
- Modify: `application/usecases/share_resolver/flow_candidate_helpers.py`
- Modify: `application/usecases/share_resolver/decision_rules.py`
- Modify: `tests/unit/test_share_resolver_tmdb_payload_contract.py`

### Task 1: 先补 Phase C payload / decision contract

**Files:**
- Create: `tests/contract/test_share_resolver_phase_c_payload_contract.py`
- Modify: `tests/unit/test_tmdb_lookup_detail_budget.py`
- Modify: `tests/unit/test_share_resolver_tmdb_payload_contract.py`
- Modify: `application/usecases/share_resolver/flow_types.py`

- [x] **Step 1: 先写红测，锁 decision output 关键字段**

```python
async def test_share_resolver_phase_c_contract_keeps_decision_name_auto_pick_and_used_match_context() -> None:
    payload = await build_candidate_sets_flow(...)
    assert {"decision_name", "auto_pick", "used_match_context"} <= set(payload)
```

- [x] **Step 2: 跑 bundle 核对当前 payload / decision contract 状态**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_share_resolver_phase_c_payload_contract.py tests/unit/test_tmdb_lookup_detail_budget.py tests/unit/test_share_resolver_tmdb_payload_contract.py`
Observed: PASS（说明 dedicated Phase C contract 与 `flow_types.py` payload 字段已先于本计划入仓；本轮按 plan 回填证据并继续进入 Task 2）

- [x] **Step 3: 写最小实现，把 Phase C payload 字段显式升格到 `flow_types.py`**

```python
class ShareResolverDecisionPayload(TypedDict):
    decision_name: str
    auto_pick: bool
    used_match_context: dict[str, Any]
```

- [x] **Step 4: 复跑 payload / contract bundle**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_share_resolver_phase_c_payload_contract.py tests/unit/test_tmdb_lookup_detail_budget.py tests/unit/test_share_resolver_tmdb_payload_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add application/usecases/share_resolver/flow_types.py tests/contract/test_share_resolver_phase_c_payload_contract.py tests/unit/test_tmdb_lookup_detail_budget.py tests/unit/test_share_resolver_tmdb_payload_contract.py
git commit -m "test(share-resolver): 锁定 phase c payload 合约"
```

### Task 2: 把 TMDB stage A / B 从 `tmdb_lookup_parts.py` 拆出来

**Files:**
- Create: `application/usecases/share_resolver/tmdb_stage_a.py`
- Create: `application/usecases/share_resolver/tmdb_stage_b.py`
- Modify: `application/usecases/share_resolver/tmdb_lookup_parts.py`
- Modify: `tests/contract/test_tmdb_lookup_short_circuit_contract.py`

- [x] **Step 1: 先写红测，锁 `tmdb_lookup_parts.py` 不再自持 `_run_stage_a / _run_stage_b`**

```python
from pathlib import Path


def test_tmdb_lookup_parts_no_longer_keeps_stage_a_and_stage_b_owner() -> None:
    source = Path("application/usecases/share_resolver/tmdb_lookup_parts.py").read_text(encoding="utf-8")
    assert "async def _run_stage_a" not in source
    assert "async def _run_stage_b" not in source
```

- [x] **Step 2: 跑红测确认当前 stage owner 还在老文件**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_tmdb_lookup_short_circuit_contract.py tests/contract/test_share_resolver_phase_c_payload_contract.py`
Expected: FAIL

- [x] **Step 3: 写最小实现，新增 `tmdb_stage_a.py` / `tmdb_stage_b.py`**

```python
async def run_stage_a(...): ...
async def run_stage_b(...): ...
```

`tmdb_lookup_parts.py` 只保留编排、budget 和最终 merge 顺序。

- [x] **Step 4: 复跑 TMDB bundle**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_lookup_detail_budget.py tests/contract/test_tmdb_lookup_short_circuit_contract.py tests/unit/test_share_resolver_tmdb_payload_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add application/usecases/share_resolver/tmdb_stage_a.py application/usecases/share_resolver/tmdb_stage_b.py application/usecases/share_resolver/tmdb_lookup_parts.py tests/contract/test_tmdb_lookup_short_circuit_contract.py
git commit -m "refactor(share-resolver): 抽离 tmdb stage owner"
```

### Task 3: 把 candidate lock / decision result 抽出来，让胖 owner 真正分层

**Files:**
- Create: `application/usecases/share_resolver/candidate_locking.py`
- Create: `application/usecases/share_resolver/decision_result_builder.py`
- Modify: `application/usecases/share_resolver/flow_candidate_helpers.py`
- Modify: `application/usecases/share_resolver/decision_rules.py`
- Modify: `tests/unit/test_share_resolver_tmdb_payload_contract.py`

- [x] **Step 1: 先写红测，锁 `flow_candidate_helpers.py` / `decision_rules.py` 不再自持结果组装 helper**

```python
from pathlib import Path


def test_share_resolver_sources_no_longer_keep_lock_and_result_builders() -> None:
    flow_source = Path("application/usecases/share_resolver/flow_candidate_helpers.py").read_text(encoding="utf-8")
    decision_source = Path("application/usecases/share_resolver/decision_rules.py").read_text(encoding="utf-8")
    assert "def _extract_locked_candidate" not in flow_source
    assert "def _external_lock_branch" not in flow_source
    assert "def _locked_branch_payload" not in flow_source
    assert "def _build_decision_result" not in decision_source
    assert "def _empty_decision_result" not in decision_source
```

- [x] **Step 2: 跑红测确认 helper 仍在胖文件里**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_resolver_tmdb_payload_contract.py tests/contract/test_share_resolver_phase_c_payload_contract.py`
Expected: FAIL

- [x] **Step 3: 写最小实现，新增 `candidate_locking.py` / `decision_result_builder.py`**

```python
def extract_locked_candidate(...): ...

def build_decision_result(...): ...
```

胖文件只保留 orchestration，不再继续组装锁定候选与 decision payload。为避免假绿，本轮实际把 `candidate_locking.py` 扩到承接 `extract_locked_tid / extract_locked_candidate / lock_rejected_by_type / locked_branch_payload / external_lock_branch`，并把 `decision_result_builder.py` 扩到承接 `empty_decision_result / build_decision_result`。

- [x] **Step 4: 复跑最终 share resolver bundle**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_lookup_detail_budget.py tests/contract/test_tmdb_lookup_short_circuit_contract.py tests/unit/test_share_resolver_tmdb_payload_contract.py tests/contract/test_share_resolver_phase_c_payload_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add application/usecases/share_resolver/candidate_locking.py application/usecases/share_resolver/decision_result_builder.py application/usecases/share_resolver/flow_candidate_helpers.py application/usecases/share_resolver/decision_rules.py tests/unit/test_share_resolver_tmdb_payload_contract.py
git commit -m "refactor(share-resolver): 收口 decision owner"
```

## Final Verification Bundle

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_lookup_detail_budget.py tests/contract/test_tmdb_lookup_short_circuit_contract.py tests/unit/test_share_resolver_tmdb_payload_contract.py tests/contract/test_share_resolver_phase_c_payload_contract.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths application/usecases/share_resolver/tmdb_lookup_parts.py application/usecases/share_resolver/flow_candidate_helpers.py application/usecases/share_resolver/decision_rules.py`

## Review Loop

- `2026-04-12` Iteration 1：本地 review 发现红测命令使用 `pytest -k` 过滤会让新增测试名与选择器耦合，已改成直接跑完整目标文件。
- `2026-04-12` Iteration 2：reviewer 通道出现 `429 / shutdown`，未返回可操作 finding；主代理补做 gate、scope、文件映射与命令一致性复核，当前未发现未处理的硬问题。
- `2026-04-12` Iteration 3：只读 reviewer 指出 Task 3 的真实 owner 边界比原计划更宽，若只搬 `_extract_locked_candidate` / `_build_decision_result` 会形成假绿；本轮已按 reviewer 反馈把 external lock cluster 与 empty-result builder 一并下沉，并补齐兼容测试写集。

## Execution Handoff

- 推荐执行方式：`Subagent-Driven`
- 前置动作：必须先确认 `docs/GOVERNANCE_LEDGER.md` 已存在当前有效的 `phase-b-parser-gate-unlock`，再补 `plan-share-resolver-phase-c` 审批记录并串行执行 `Task 1 -> Task 2 -> Task 3`。

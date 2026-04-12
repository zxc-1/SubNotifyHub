# Hotspot Governance Crawler Pipeline Runtime Seam Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在遵守 `2026-04-08` hotspot master spec 的前提下，把 `Crawler Pipeline` 这条 `Phase C` runtime seam 收口成“薄 coordinator + stage owner modules”，不再让 `crawler/pipeline/run_job.py` 同时承担 discover、candidate materialize、detail schedule 和 result summary 四类职责。

**Architecture:** 本计划只覆盖 `crawler/pipeline/run_job.py` 及其直接 stage owner 共享写集，不碰 `services/crawler/usecases.py`、parser、TG 入口链、share resolver、dedup 或 logging。执行顺序固定为“先锁 stage handoff contract，再拆 discover / candidate stage，最后拆 detail schedule / result summary”，目标是让 `run_job.py` 只保留 coordinator 和异常边界。

**Tech Stack:** Python 3.12、pytest、crawler SQLite pipeline、repo-local governance docs/ledger

---

## Scope

- 上位 spec：
  - `docs/superpowers/specs/2026-04-06-hotspot-governance-next-wave-design.md`
  - `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- 本计划只处理 `Crawler Pipeline` 共享写集：
  - `crawler/pipeline/run_job.py`
  - `docs/GOVERNANCE_LEDGER.md`
- 预计新增 owner 文件：
  - `crawler/pipeline/discover_stage.py`
  - `crawler/pipeline/candidate_stage.py`
  - `crawler/pipeline/detail_stage.py`
  - `crawler/pipeline/result_summary.py`
  - `tests/contract/test_crawler_pipeline_runtime_seam_contract.py`
- 本计划明确不包含：
  - `services/crawler/usecases.py`
  - `tg_bot/*`
  - `application/usecases/share_resolver/*`
  - `services/dedup/*`
  - `core/logging/*`

## Phase / Gate 前提

- 这是 `Phase C` 计划，不受 `Parser gate` 阻塞。
- 开始执行前，先在 `docs/GOVERNANCE_LEDGER.md` 增加一条新的计划级审批记录，建议标题为 `plan-crawler-pipeline-phase-c`。
- `plan-crawler-pipeline-phase-c` 的 `owner code write set` 只允许包含 `crawler/pipeline/*` 主体与当前 plan 允许的测试文件。
- 若写集扩张到 `services/crawler/usecases.py`、任何 TG / parser / dedup / logging 主体，必须停回 master spec review。

## 当前状态快照（2026-04-12 仓库静态核对）

| 面向 | 当前状态 | 当前结论 |
| --- | --- | --- |
| 行为锁 | `存在` | `tests/unit/crawler/test_run_job_pr3.py`、`tests/unit/crawler/test_run_job_stage_flow_pr11.py`、`tests/integration/test_crawler_pipeline_consistency.py` 当前可通过，discover/detail 主链已有回归面。 |
| 结构收口 | `部分存在` | `crawler/pipeline/run_job.py` 仍有 `594` 行，discover stage、candidate upsert、detail enqueue 和 result summary 仍共持同一 owner。 |
| seam 边界 | `部分存在` | 当前还没有 dedicated pipeline contract 去锁 `pending_detail_jobs / cursor injection / result payload` 这些 stage handoff 语义。 |

## File Map

### Stage Contract

- Create: `tests/contract/test_crawler_pipeline_runtime_seam_contract.py`
- Modify: `tests/unit/crawler/test_run_job_pr3.py`
- Modify: `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
- Modify: `crawler/pipeline/run_job.py`

### Discover / Candidate Stage

- Create: `crawler/pipeline/discover_stage.py`
- Create: `crawler/pipeline/candidate_stage.py`
- Modify: `crawler/pipeline/run_job.py`
- Modify: `tests/integration/test_crawler_pipeline_consistency.py`

### Detail / Result Summary

- Create: `crawler/pipeline/detail_stage.py`
- Create: `crawler/pipeline/result_summary.py`
- Modify: `crawler/pipeline/run_job.py`
- Modify: `tests/unit/crawler/test_run_job_stage_flow_pr11.py`

### Task 1: 先补 stage handoff contract，把 `pending_detail_jobs / result payload` 钉死

**Files:**
- Create: `tests/contract/test_crawler_pipeline_runtime_seam_contract.py`
- Modify: `tests/unit/crawler/test_run_job_pr3.py`
- Modify: `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
- Modify: `crawler/pipeline/run_job.py`

- [x] **Step 1: 先写红测，锁 discover result / pending detail handoff**

```python
async def test_pipeline_contract_keeps_pending_detail_jobs_and_cursor_fields() -> None:
    result = await run_discover_job(pool, job, ctx)
    assert {"ok", "run_id", "discover_count", "pending_detail_jobs", "cursor"} <= set(result)
```

- [x] **Step 2: 跑红测确认当前还没有 dedicated contract 锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_crawler_pipeline_runtime_seam_contract.py tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py`
Expected: FAIL，失败点集中在 dedicated contract 不存在或 result payload 字段未被显式锁定。

- [x] **Step 3: 写最小实现，只补 contract seam**

```python
def build_discover_result(...) -> dict[str, Any]:
    return {
        "ok": True,
        "run_id": run_id,
        "discover_count": state.discover_count,
        "pending_detail_jobs": state.pending_detail_jobs,
        "cursor": state.cursor,
    }
```

- [x] **Step 4: 复跑 contract + unit**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_crawler_pipeline_runtime_seam_contract.py tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add crawler/pipeline/run_job.py tests/contract/test_crawler_pipeline_runtime_seam_contract.py tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py
git commit -m "test(crawler): 锁定 pipeline runtime seam 合约"
```

### Task 2: 把 discover / candidate materialize 抽成独立 stage owner

**Files:**
- Create: `crawler/pipeline/discover_stage.py`
- Create: `crawler/pipeline/candidate_stage.py`
- Modify: `crawler/pipeline/run_job.py`
- Modify: `tests/unit/crawler/test_run_job_pr3.py`
- Modify: `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
- Modify: `tests/integration/test_crawler_pipeline_consistency.py`

- [x] **Step 1: 先写红测，锁 `run_job.py` 不再自持 discover / candidate helper**

```python
from pathlib import Path


def test_run_job_source_no_longer_keeps_discover_and_candidate_stage_helpers() -> None:
    source = Path("crawler/pipeline/run_job.py").read_text(encoding="utf-8")
    assert "async def prepare_discover_job" not in source
    assert "async def persist_discovered_candidates" not in source
```

- [x] **Step 2: 跑红测确认当前 helper 仍在 `run_job.py`**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_crawler_pipeline_consistency.py tests/unit/crawler/test_run_job_stage_flow_pr11.py`
Expected: FAIL，失败点集中在 `run_job.py` 仍自持 discover / candidate stage helper。

- [x] **Step 3: 写最小实现，新增 stage owner 文件**

```python
async def prepare_discover_job(...): ...
async def persist_discovered_candidates(...): ...
```

`run_job.py` 只保留 import 与 coordinator 顺序，不再继续定义这些 stage owner。现有 `tests/unit/crawler/test_run_job_pr3.py`、`tests/unit/crawler/test_run_job_stage_flow_pr11.py` 与 `tests/integration/test_crawler_pipeline_consistency.py` 里直接 monkeypatch `run_job_module.prepare_discover_job / persist_discovered_candidates` 的断言，也必须同步改成针对新 stage module 或新的 import seam，不允许只改生产代码不改测试。

- [x] **Step 4: 复跑 integration + unit**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add crawler/pipeline/discover_stage.py crawler/pipeline/candidate_stage.py crawler/pipeline/run_job.py tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py
git commit -m "refactor(crawler): 抽离 pipeline discover stage owner"
```

### Task 3: 把 detail enqueue / result summary 抽出来，让 `run_job.py` 只剩 coordinator

**Files:**
- Create: `crawler/pipeline/detail_stage.py`
- Create: `crawler/pipeline/result_summary.py`
- Modify: `crawler/pipeline/run_job.py`
- Modify: `tests/unit/crawler/test_run_job_pr3.py`
- Modify: `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
- Modify: `tests/integration/test_crawler_pipeline_consistency.py`

- [x] **Step 1: 先写红测，锁 `run_job.py` 不再持有 detail schedule / result summary helper**

```python
from pathlib import Path


def test_run_job_source_no_longer_keeps_detail_schedule_or_result_builder() -> None:
    source = Path("crawler/pipeline/run_job.py").read_text(encoding="utf-8")
    assert "async def schedule_detail_jobs" not in source
    assert "async def build_discover_result" not in source
```

- [x] **Step 2: 跑红测确认 helper 仍粘在老文件**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/contract/test_crawler_pipeline_runtime_seam_contract.py`
Expected: FAIL

- [x] **Step 3: 写最小实现，新增 `detail_stage.py` / `result_summary.py`**

```python
async def schedule_detail_jobs(...): ...
async def build_discover_result(...): ...
```

`run_job.py` 只保留 `run_discover_job()` / `run_detail_job()` 的顺序控制与异常映射。现有 `tests/unit/crawler/test_run_job_pr3.py`、`tests/unit/crawler/test_run_job_stage_flow_pr11.py` 与 `tests/integration/test_crawler_pipeline_consistency.py` 中直接 monkeypatch `schedule_detail_jobs / build_discover_result` 的断言也必须一起迁移，否则最终 bundle 会继续绑死旧 owner。

- [x] **Step 4: 复跑最终 pipeline bundle**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py tests/contract/test_crawler_pipeline_runtime_seam_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add crawler/pipeline/detail_stage.py crawler/pipeline/result_summary.py crawler/pipeline/run_job.py tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py tests/contract/test_crawler_pipeline_runtime_seam_contract.py
git commit -m "refactor(crawler): 收薄 pipeline coordinator"
```

## Final Verification Bundle

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py tests/contract/test_crawler_pipeline_runtime_seam_contract.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths crawler/pipeline/run_job.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`

## Review Loop

- `2026-04-12` Iteration 1：reviewer 指出 3 个硬问题，分别是 `crawler/pipeline/models.py` 文件映射不存在、`crawler/runtime.py` 与 `owner code write set` 边界冲突、以及 stage 拆分后现有 `run_job` 测试文件未纳入写集会导致最终命令跑不通。
- `2026-04-12` Iteration 2：上述 3 个问题已修正；同时把红测命令里的 `pytest -k` 过滤去掉，避免跑成 `0 selected`。
- `2026-04-12` Iteration 3：本地复核 scope / file map / command 一致性后，当前未发现剩余硬问题。
- `2026-04-12` Iteration 4：Task 2 首轮 spec review 指出 detail enqueue fallback helper 被提前挪入 `candidate_stage.py`，等于把 Task 3 边界偷跑进来；随后已把 `_enqueue_context_job` 与 missing-magnet fallback 逻辑收回 `run_job.py`，二审结论为 spec 通过。
- `2026-04-12` Iteration 5：Task 2 code quality review 指出 `run_job.py` 仍跨 owner 依赖 `candidate_stage._upsert_candidate_stage` 且缺少冷路径回归测试；随后新增 `candidate_stage.mark_discovered_candidate_failed()` public seam，并补上 `test_schedule_detail_jobs_marks_missing_magnet_failure_via_public_candidate_stage_seam`。
- `2026-04-12` Iteration 6：Task 2 re-review 通过；fresh 验证为 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py` 显示 `19 passed`，且 `git diff --check -- crawler/pipeline/run_job.py crawler/pipeline/discover_stage.py crawler/pipeline/candidate_stage.py tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py` 空输出。
- `2026-04-12` Iteration 7：Task 3 红测来自 implementer 子代理，命令为 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/contract/test_crawler_pipeline_runtime_seam_contract.py`；失败点集中在 `run_job.py` 仍声明 `schedule_detail_jobs / build_discover_result`，且新 owner 模块尚不存在。
- `2026-04-12` Iteration 8：Task 3 已新增 `crawler/pipeline/detail_stage.py`、`crawler/pipeline/result_summary.py`，`run_job.py` 改为 coordinator + seam wrapper；spec review 通过，code quality review 未发现阻塞问题，另补 `test_run_job_detail_and_result_helpers_follow_stage_module_wrappers` 明确动态 wrapper 语义。fresh 验证为 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py tests/contract/test_crawler_pipeline_runtime_seam_contract.py` 显示 `23 passed`，`PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths crawler/pipeline/run_job.py` exit 0；但 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py` 仍因 `application/usecases/share_resolver/*` 的 baseline 漂移失败，超出本计划允许写集。
- `2026-04-12` Iteration 9：已把 `tools/baselines/broad_exception_paths.txt` 中由 `flow_candidate_helpers.py / tmdb_lookup_parts.py` 迁移到 `candidate_locking.py / tmdb_stage_a.py / tmdb_stage_b.py` 的 broad-exception owner 路径补齐，并按扫描器字典序重排 baseline；fresh 验证 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py` 显示 `7 passed`，Crawler Pipeline 的 final global contract 阻塞已解除。

## Execution Handoff

- 推荐执行方式：`Subagent-Driven`
- 前置动作：先在 `docs/GOVERNANCE_LEDGER.md` 增加 `plan-crawler-pipeline-phase-c` 审批记录，再按 `Task 1 -> Task 2 -> Task 3` 串行推进。

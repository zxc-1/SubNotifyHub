# Wave 2 Governance Hardening Finish Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 Wave 2 已经落地但仍处于“半收口”状态的 5 条治理项彻底拧死，完成最终 consumer cutover、门禁前移和交付收口。

**Architecture:** 这份计划只处理 Wave 2 的残余缺口，不重复已经完成的 manifest、integration、新 registry 与规则矩阵主体实现。执行顺序固定为“guardrail cutover -> integration lane consumer -> exception/hotspot/type gate 收尾 -> 全量验证与提交流程”，避免多个 workflow 与 contract 文件同时漂移。

**Tech Stack:** Python 3.12, pytest, ruff, GitHub Actions YAML, pre-commit, Markdown docs

---

**Parent Specs:**
- `docs/superpowers/specs/2026-04-23-wave2-guardrail-truth-source-design.md`
- `docs/superpowers/specs/2026-04-23-wave2-runtime-reliability-design.md`
- `docs/superpowers/specs/2026-04-23-wave2-autopick-typecheck-design.md`

**Depends On Existing Rollout Plans:**
- `docs/superpowers/plans/2026-04-23-wave2-guardrail-truth-source-rollout.md`
- `docs/superpowers/plans/2026-04-23-wave2-runtime-reliability-rollout.md`
- `docs/superpowers/plans/2026-04-23-wave2-autopick-typecheck-rollout.md`

**Environment Note:** 默认在 worktree 根目录执行；若当前 worktree 没有独立虚拟环境，统一使用仓库根的 `../../.venv/bin/python`。

## Scope Check

- 本计划只覆盖：
  - `guardrail` 单真相源最终 cutover
  - integration lane registry 的 workflow 真消费
  - exception policy registry 向关键 consumer 的继续扩展
  - `hotspot_scorecard` 门禁化
  - `phase2` type gate 前移到 PR gate
  - 提交前验证与交付收口
- 本计划明确不包含：
  - 另一个 AI 正在做的 `import_module(` / `__getattr__` / 动态边界专项
  - 全仓 `except Exception` / `warn_once(` 清零
  - 新一轮大范围架构重构
  - 合并到主分支之外的发布流程

## File Map

- Modify: `.github/workflows/ci.yml`
  - 删除 guardrail changed-file detect 的 legacy shadow compare 双轨，前移 `phase2` type gate，并把 PR gate integration 改为消费 lane registry。
- Modify: `.github/workflows/ci-full.yml`
  - 改为通过 integration lane registry 消费 `main_full` integration 目标。
- Modify: `.github/workflows/ci-nightly.yml`
  - 改为通过 integration lane registry 消费 `nightly_full` integration 目标，并保留 phase2/phase3 type gate。
- Modify: `tools/guardrail_targets.py`
  - 删除只为 shadow compare 存在的兼容逻辑时需要同步的 CLI / reasons 契约。
- Modify: `tests/contract/test_governance_guardrails_contract.py`
  - 改为锁“已完成单真相源 cutover”，不再允许 `ci.yml` 保留 legacy detect 分支。
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
  - 同步 guardrail cutover 后的 workflow / docs / output contract。
- Modify: `tests/contract/test_runtime_reliability_rollout_contract.py`
  - 锁 workflow 已通过 `tools.runtime_policy_targets` lane registry 选择 integration 目标。
- Modify: `tests/contract/test_typecheck_rollout_contract.py`
  - 锁 `ci.yml` 已提升 `phase2` type gate。
- Modify: `tests/contract/test_exception_runtime_policy_contract.py`
  - 为关键 consumer 的统一 runtime policy 字段补 contract。
- Modify: `tests/unit/test_exception_policy_registry.py`
  - 锁 registry 对关键 consumer 的映射与 payload builder 一致性。
- Modify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
  - 锁 hotspot scorecard 进入门禁。
- Modify: `tools/runtime_policy_targets.py`
  - 暴露更稳定的 lane CLI 消费面，供 workflow 真消费。
- Modify: `tools/typecheck_targets.py`
  - 如需补更稳定的 phase registry / CLI 输出，在此收口。
- Modify: `tools/hotspot_scorecard.py`
  - 如需为 CI / contract 暴露 machine-friendly 输出，在此收口。
- Modify: `docs/CI_LAYERED_STRATEGY.md`
  - 删除 shadow compare 过渡态描述，改成 cutover 后现状。
- Modify: `docs/GOVERNANCE_LEDGER.md`
  - 删除双轨/过渡态文字，记录最终 ownership 和 active gate。
- Modify: `docs/EXCEPTION_HANDLING.md`
  - 增补关键 consumer 已接入 runtime policy 的最终口径。
- Verify only: `core/exceptions/policy.py`
- Verify only: `domain/tmdb_match/autopick_rules.py`
- Verify only: `tests/integration/test_plugin_bootstrap_flow.py`
- Verify only: `tests/integration/test_forward_bridge_subscription_flow.py`
- Verify only: `tests/integration/test_notifier_worker_runtime_flow.py`

### Task 1: 完成 guardrail 单真相源最终 cutover

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Test: `tests/contract/test_guardrail_manifest_contract.py`
- Test: `tests/contract/test_governance_guardrails_contract.py`
- Test: `tests/contract/test_guardrail_truth_source_rollout_contract.py`
- Test: `tests/contract/test_engineering_guardrails_rollout_contract.py`

- [ ] **Step 1: 先写失败 contract，禁止 `ci.yml` 保留 legacy detect / shadow compare**

在 `tests/contract/test_governance_guardrails_contract.py` 或 `tests/contract/test_engineering_guardrails_rollout_contract.py` 追加最小失败断言：

```python
def test_ci_detect_step_no_longer_keeps_legacy_shadow_compare_cutover_scaffold() -> None:
    workflow_text = CI_WORKFLOW.read_text(encoding="utf-8")
    assert "_legacy_detect_changes_for_shadow_compare" not in workflow_text
    assert "guardrail-classify-shadow=" not in workflow_text
    assert "shadow_match" not in workflow_text
```

- [ ] **Step 2: 跑 guardrail contract，确认当前先红**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_guardrail_manifest_contract.py \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_guardrail_truth_source_rollout_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py
```

Expected:
- FAIL
- 失败点明确指向 legacy shadow compare 仍存在

- [ ] **Step 3: 做最小实现，删除 `ci.yml` 的 shadow compare 双轨并同步文档**

要求：

- `changes` job 只保留：
  - diff 范围计算
  - `python -m tools.guardrail_targets classify-changes`
  - `--write-github-output "$GITHUB_OUTPUT"`
- 删除 `_legacy_detect_changes_for_shadow_compare` 及其比较逻辑
- docs 改成“已完成 cutover”，不再描述双轨过渡态

- [ ] **Step 4: 复跑 guardrail contract**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_guardrail_manifest_contract.py \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_guardrail_truth_source_rollout_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py
```

Expected:
- PASS

### Task 2: 让 integration lane registry 真正驱动 workflow

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `.github/workflows/ci-nightly.yml`
- Modify: `tests/contract/test_runtime_reliability_rollout_contract.py`
- Modify: `tools/runtime_policy_targets.py`
- Test: `tests/contract/test_runtime_reliability_rollout_contract.py`
- Test: `tests/integration/test_plugin_bootstrap_flow.py`
- Test: `tests/integration/test_forward_bridge_subscription_flow.py`
- Test: `tests/integration/test_notifier_worker_runtime_flow.py`
- Test: `tests/integration/test_tg_share_entry_flow.py`
- Test: `tests/integration/test_crawler_main_loop_flow.py`

- [ ] **Step 1: 先写失败 contract，要求 workflow 通过 lane registry 消费 integration 目标**

在 `tests/contract/test_runtime_reliability_rollout_contract.py` 追加最小失败断言：

```python
def test_ci_workflows_consume_runtime_policy_lane_registry_for_integration_targets() -> None:
    ci_rendered = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    full_rendered = Path(".github/workflows/ci-full.yml").read_text(encoding="utf-8")
    nightly_rendered = Path(".github/workflows/ci-nightly.yml").read_text(encoding="utf-8")

    assert "python -m tools.runtime_policy_targets emit-integration-targets pr_gate_smoke" in ci_rendered
    assert "python -m tools.runtime_policy_targets emit-integration-targets main_full" in full_rendered
    assert "python -m tools.runtime_policy_targets emit-integration-targets nightly_full" in nightly_rendered
```

- [ ] **Step 2: 跑 runtime reliability contract，确认当前先红**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_runtime_reliability_rollout_contract.py
```

Expected:
- FAIL

- [ ] **Step 3: 做最小实现，把 3 套 workflow 的 integration 入口切到 registry lane**

要求：

- `ci.yml` 的 PR gate integration 只跑 `pr_gate_smoke`
- `ci-full.yml` 跑 `main_full`
- `ci-nightly.yml` 跑 `nightly_full`
- 不要在 workflow 里手抄 5 个 integration 文件名

- [ ] **Step 4: 复跑 runtime contract 与 lane 对应 integration**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_runtime_reliability_rollout_contract.py \
  tests/integration/test_tg_share_entry_flow.py \
  tests/integration/test_crawler_main_loop_flow.py \
  tests/integration/test_plugin_bootstrap_flow.py \
  tests/integration/test_forward_bridge_subscription_flow.py \
  tests/integration/test_notifier_worker_runtime_flow.py
```

Expected:
- PASS

### Task 3: 异常语义 consumer 收尾与 hotspot scorecard 门禁化

**Files:**
- Modify: `tests/contract/test_exception_runtime_policy_contract.py`
- Modify: `tests/unit/test_exception_policy_registry.py`
- Modify: `core/exceptions/policy.py`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Modify: `.github/workflows/ci.yml`
- Modify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- Modify: `tools/hotspot_scorecard.py`
- Test: `tests/unit/test_exception_policy_registry.py`
- Test: `tests/contract/test_exception_runtime_policy_contract.py`
- Test: `tests/unit/test_tmdb_autopick_rule_matrix.py`
- Test: `tests/unit/test_tmdb_autopick_named_gates.py`
- Test: `tests/contract/test_hotspot_guardrails_phase2_contract.py`

- [ ] **Step 1: 先写失败测试，锁关键 consumer 已有统一 runtime policy 字段与 hotspot scorecard 门禁**

新增或调整断言，至少覆盖：

```python
def test_runtime_policy_contract_covers_plugin_bootstrap_and_worker_runtime_boundaries() -> None:
    rows = {row.error_code: row for row in iter_runtime_policy_registry_rows()}
    assert "cfg.plugin.required_failed" in rows
    assert "worker.notify.delivery_failed" in rows


def test_ci_guardrail_contract_requires_hotspot_scorecard_cli() -> None:
    workflow_text = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "python -m tools.hotspot_scorecard emit" in workflow_text
```

- [ ] **Step 2: 跑异常 / hotspot 测试，确认当前先红**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/test_exception_policy_registry.py \
  tests/contract/test_exception_runtime_policy_contract.py \
  tests/unit/test_tmdb_autopick_rule_matrix.py \
  tests/unit/test_tmdb_autopick_named_gates.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py
```

Expected:
- FAIL

- [ ] **Step 3: 做最小实现，扩展 exception registry 并把 hotspot scorecard 接进门禁**

要求：

- exception registry 至少显式覆盖 plugin bootstrap / worker runtime 这类已进入关键链路的 runtime policy 代码
- docs 记录新增 consumer，不吹全仓完成
- `ci.yml` 至少新增一条 lightweight hotspot scorecard contract / smoke

- [ ] **Step 4: 复跑异常 / hotspot 测试**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/test_exception_policy_registry.py \
  tests/contract/test_exception_runtime_policy_contract.py \
  tests/unit/test_tmdb_autopick_rule_matrix.py \
  tests/unit/test_tmdb_autopick_named_gates.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py
```

Expected:
- PASS

### Task 4: 把 `phase2` type gate 提到 PR gate，并保持 shared registry 一致

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `tests/contract/test_typecheck_rollout_contract.py`
- Modify: `tests/unit/tools/test_typecheck_targets.py`
- Verify only: `tools/typecheck_targets.py`
- Test: `tests/unit/tools/test_typecheck_targets.py`
- Test: `tests/contract/test_typecheck_rollout_contract.py`

- [ ] **Step 1: 写失败 contract，要求 `ci.yml` 已跑 `phase2`**

在 `tests/contract/test_typecheck_rollout_contract.py` 增加：

```python
def test_pr_gate_promotes_phase2_typecheck() -> None:
    rendered = json.dumps(_load_yaml(Path(".github/workflows/ci.yml")))
    assert "python -m tools.typecheck_targets run-pyright phase2" in rendered
```

- [ ] **Step 2: 跑 typecheck contract，确认当前先红**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/tools/test_typecheck_targets.py \
  tests/contract/test_typecheck_rollout_contract.py
```

Expected:
- FAIL

- [ ] **Step 3: 做最小实现，把 `phase2` 前移到 `ci.yml`**

要求：

- 仍通过 `tools.typecheck_targets run-pyright phase2`
- 不手抄目录清单
- 不提前把 phase3 也一股脑塞进 PR gate

- [ ] **Step 4: 复跑 typecheck contract**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/unit/tools/test_typecheck_targets.py \
  tests/contract/test_typecheck_rollout_contract.py
```

Expected:
- PASS

### Task 5: 综合验证、提交与分支收口

**Files:**
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Verify all changed files

- [ ] **Step 1: 跑定向 pytest 总验收**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m pytest -q \
  tests/contract/test_guardrail_manifest_contract.py \
  tests/unit/tools/test_guardrail_targets.py \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_guardrail_truth_source_rollout_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  tests/contract/test_runtime_reliability_rollout_contract.py \
  tests/integration/test_tg_share_entry_flow.py \
  tests/integration/test_crawler_main_loop_flow.py \
  tests/integration/test_plugin_bootstrap_flow.py \
  tests/integration/test_forward_bridge_subscription_flow.py \
  tests/integration/test_notifier_worker_runtime_flow.py \
  tests/unit/test_exception_policy_registry.py \
  tests/contract/test_exception_runtime_policy_contract.py \
  tests/unit/test_tmdb_autopick_rule_matrix.py \
  tests/unit/test_tmdb_autopick_named_gates.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/unit/tools/test_typecheck_targets.py \
  tests/contract/test_typecheck_rollout_contract.py
```

Expected:
- PASS

- [ ] **Step 2: 跑改动文件的 ruff check**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m ruff check \
  .github/workflows \
  tools/guardrail_manifest.py \
  tools/guardrail_targets.py \
  tools/runtime_policy_targets.py \
  tools/typecheck_targets.py \
  tools/hotspot_scorecard.py \
  core/exceptions/policy.py \
  domain/tmdb_match/autopick_rules.py \
  tests/contract/test_guardrail_manifest_contract.py \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_guardrail_truth_source_rollout_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  tests/contract/test_runtime_reliability_rollout_contract.py \
  tests/contract/test_exception_runtime_policy_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/contract/test_typecheck_rollout_contract.py \
  tests/unit/tools/test_guardrail_targets.py \
  tests/unit/tools/test_typecheck_targets.py \
  tests/unit/test_exception_policy_registry.py \
  tests/unit/test_tmdb_autopick_rule_matrix.py \
  tests/unit/test_tmdb_autopick_named_gates.py \
  tests/integration/test_plugin_bootstrap_flow.py \
  tests/integration/test_forward_bridge_subscription_flow.py \
  tests/integration/test_notifier_worker_runtime_flow.py
```

Expected:
- PASS

- [ ] **Step 3: 跑 CLI smoke**

Run:

```bash
PYTHONPATH=. ../../.venv/bin/python -m tools.hotspot_scorecard emit
PYTHONPATH=. ../../.venv/bin/python -m tools.runtime_policy_targets emit-integration-targets pr_gate_smoke
PYTHONPATH=. ../../.venv/bin/python -m tools.runtime_policy_targets emit-integration-targets main_full
PYTHONPATH=. ../../.venv/bin/python -m tools.typecheck_targets emit-targets phase2
```

Expected:
- PASS

- [ ] **Step 4: 提交当前收尾改动**

```bash
git add \
  .github/workflows/ci.yml \
  .github/workflows/ci-full.yml \
  .github/workflows/ci-nightly.yml \
  docs/CI_LAYERED_STRATEGY.md \
  docs/GOVERNANCE_LEDGER.md \
  docs/EXCEPTION_HANDLING.md \
  tools/guardrail_manifest.py \
  tools/guardrail_targets.py \
  tools/runtime_policy_targets.py \
  tools/typecheck_targets.py \
  tools/hotspot_scorecard.py \
  core/exceptions/policy.py \
  domain/tmdb_match/autopick_rules.py \
  tests/contract/test_guardrail_manifest_contract.py \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_guardrail_truth_source_rollout_contract.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  tests/contract/test_runtime_reliability_rollout_contract.py \
  tests/contract/test_exception_runtime_policy_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/contract/test_typecheck_rollout_contract.py \
  tests/unit/tools/test_guardrail_targets.py \
  tests/unit/tools/test_typecheck_targets.py \
  tests/unit/test_exception_policy_registry.py \
  tests/unit/test_tmdb_autopick_rule_matrix.py \
  tests/unit/test_tmdb_autopick_named_gates.py \
  tests/integration/test_plugin_bootstrap_flow.py \
  tests/integration/test_forward_bridge_subscription_flow.py \
  tests/integration/test_notifier_worker_runtime_flow.py \
  docs/superpowers/plans/2026-04-25-wave2-governance-hardening-finish.md
git commit -m "feat(governance): 收口 wave2 治理尾项"
```

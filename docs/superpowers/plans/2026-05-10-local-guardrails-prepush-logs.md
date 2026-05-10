# Local Guardrails Pre-push and Logs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move recurring low-level CI failures for formatting and log-display policy earlier into local commit/push gates without restructuring `.github/workflows/ci.yml`.

**Architecture:** Keep `ci.yml` as the stable GitHub Actions shell. Add local pre-commit/pre-push hooks and route log-display checks through existing scripts/runners so CI and local commands consume the same guardrail behavior.

**Tech Stack:** Python 3.12, pytest, pre-commit, bash guardrail scripts, existing `tools.guardrail_targets` and `tools.run_guardrails` runners.

---

## File Structure

- Modify `.pre-commit-config.yaml`: add a commit-time log policy hook and a push-time PR lint gate hook.
- Modify `scripts/ci_ban_patterns.sh`: run `tools.check_human_readable_logs` from the existing static gate script, avoiding CI workflow restructuring.
- Modify `tools/run_guardrails.py`: include the human-readable log checker in local guardrail execution.
- Modify `tools/guardrail_manifest.py`: classify `scripts/ci_ban_patterns.sh` and `tools/check_human_readable_logs.py` as guardrail truth sources.
- Modify `tools/typecheck_targets.py`: make pyright baseline comparison insensitive to localized diagnostic message text so full `npm run pr:gate:lint` can be used as a pre-push hook across local and CI environments.
- Modify `tests/contract/test_engineering_guardrails_rollout_contract.py`: lock the new hook/script/manifest contracts.
- Modify `tests/unit/tools/test_run_guardrails_modes.py`: lock local runner coverage.
- Modify workflow contract tests under `tests/contract/`: assert PR gate behavior through `tools.guardrail_targets` instead of exact YAML shell bodies.
- Modify `.github/workflows/ci.yml`: keep job/step names stable while delegating lint, unit, contract, and integration execution to runner stages.
- Modify `docs/CI_LAYERED_STRATEGY.md`: document the new local pre-push and log-policy gate.

---

### Task 1: Contract the new local guardrails

**Files:**
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `tests/unit/tools/test_run_guardrails_modes.py`

- [ ] **Step 1: Add failing contract tests**

Add tests that assert:

```python
hooks = _local_repo_hooks()
assert hooks["check-human-readable-logs"]["entry"] == "env PYTHONPATH=. .venv/bin/python -m tools.check_human_readable_logs"
assert hooks["check-human-readable-logs"]["pass_filenames"] is False
assert hooks["pr-gate-lint-before-push"]["entry"] == "npm run pr:gate:lint"
assert hooks["pr-gate-lint-before-push"]["pass_filenames"] is False
assert hooks["pr-gate-lint-before-push"]["stages"] == ["pre-push"]
```

Also assert `scripts/ci_ban_patterns.sh` contains `python -m tools.check_human_readable_logs`, and `tools.guardrail_manifest.GUARDRAIL_TRUTH_SOURCE_SURFACES["guardrail_script_surface"]` contains both `scripts/ci_ban_patterns.sh` and `tools/check_human_readable_logs.py`.

Add a unit assertion that `tools.run_guardrails.resolve_checks(mode="local")` contains `tools.check_human_readable_logs`.

- [ ] **Step 2: Run tests to verify RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. ../../.venv/bin/python3.12 -m pytest -q tests/contract/test_engineering_guardrails_rollout_contract.py tests/unit/tools/test_run_guardrails_modes.py
```

Expected: FAIL because the new hook IDs, script invocation, manifest entry, and local runner check are not wired yet.

---

### Task 2: Wire log policy and push-time lint gates

**Files:**
- Modify: `.pre-commit-config.yaml`
- Modify: `scripts/ci_ban_patterns.sh`
- Modify: `tools/run_guardrails.py`
- Modify: `tools/guardrail_manifest.py`

- [ ] **Step 1: Add minimal implementation**

Add local hooks:

```yaml
      - id: check-human-readable-logs
        name: check-human-readable-logs
        entry: env PYTHONPATH=. .venv/bin/python -m tools.check_human_readable_logs
        language: system
        pass_filenames: false
      - id: pr-gate-lint-before-push
        name: pr gate lint before push
        entry: npm run pr:gate:lint
        language: system
        pass_filenames: false
        stages: [pre-push]
```

In `scripts/ci_ban_patterns.sh`, after existing pattern checks and before the final success echo, add:

```bash
PYTHONPATH=. python -m tools.check_human_readable_logs
```

In `tools/run_guardrails.py`, add `tools.check_human_readable_logs` to `COMMON_CHECKS`.

In `tools/guardrail_manifest.py`, add `scripts/ci_ban_patterns.sh` and `tools/check_human_readable_logs.py` to `guardrail_script_surface`.

- [ ] **Step 2: Run targeted tests to verify GREEN**

Run the same command from Task 1 Step 2.

Expected: PASS.

- [ ] **Step 3: Make phase2 pyright baseline comparison locale-stable**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m tools.typecheck_targets check-pyright-baseline phase2
```

Expected: the command reports `"added": []` and `"removed": []` even when local pyright diagnostic messages are localized, allowing `npm run pr:gate:lint` to be used directly by the pre-push hook without rewriting the baseline for each locale.

---

### Task 3: Document the local workflow

**Files:**
- Modify: `docs/CI_LAYERED_STRATEGY.md`

- [ ] **Step 1: Update docs**

Under 本地提交护栏 / 当前本地 hook, document:

```markdown
- `PYTHONPATH=. .venv/bin/python -m tools.check_human_readable_logs`
- `npm run pr:gate:lint` as a `pre-push` hook after `.venv/bin/pre-commit install --hook-type pre-push`
```

State that log-display policy is enforced through `scripts/ci_ban_patterns.sh`, `pre-commit`, and `scripts/dev_verify.sh`/`tools.run_guardrails` rather than by restructuring `.github/workflows/ci.yml`.

- [ ] **Step 2: Run docs/contract verification**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. ../../.venv/bin/python3.12 -m pytest -q tests/contract/test_engineering_guardrails_rollout_contract.py
```

Expected: PASS.

---

### Task 4: Final verification and cleanup

**Files:**
- Verify changed files only.

- [ ] **Step 1: Run local static guardrails**

```bash
bash scripts/dev_verify.sh
```

Expected: exit 0 with `[OK] tools.check_human_readable_logs` included.

- [ ] **Step 2: Run pre-commit targeted hooks**

```bash
. ../../.venv/bin/activate >/dev/null 2>&1 || true; ../../.venv/bin/pre-commit run check-human-readable-logs --all-files && ../../.venv/bin/pre-commit run pr-gate-lint-before-push --hook-stage pre-push --all-files
```

Expected: both hooks pass; `pr-gate-lint-before-push` runs the full `npm run pr:gate:lint` path.

- [ ] **Step 3: Clean transient files**

```bash
npm run clean
```

Expected: transient cache cleanup succeeds.

---

### Task 5: Migrate PR gate workflow contracts to runner behavior

**Files:**
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Modify: `tests/contract/test_backend_hardening_guardrails.py`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Modify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- Modify: `tests/contract/test_typecheck_rollout_contract.py`
- Modify: `tests/contract/test_runtime_reliability_rollout_contract.py`
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract_surface_outputs.py`

- [ ] **Step 1: Replace YAML-shell assertions with runner assertions**

Assert that `.github/workflows/ci.yml` invokes:

```text
python -m tools.guardrail_targets pr-gate-lint --stage <stage>
python -m tools.guardrail_targets pr-gate-unit-fast --stage <stage>
python -m tools.guardrail_targets pr-gate-contract
python -m tools.guardrail_targets pr-gate-targeted-integration --stage <stage>
```

Assert manifest ownership through `tools.guardrail_manifest` / `tools.guardrail_targets`, not by checking copied test lists or inline shell loops in the workflow.

- [ ] **Step 2: Run contract tests to verify RED**

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_engineering_guardrails_rollout_contract.py tests/contract/test_governance_guardrails_contract.py tests/contract/test_backend_hardening_guardrails.py tests/contract/test_no_broad_exception_outside_boundaries.py tests/contract/test_hotspot_guardrails_phase2_contract.py tests/contract/test_typecheck_rollout_contract.py tests/contract/test_runtime_reliability_rollout_contract.py tests/contract/test_engineering_guardrails_rollout_contract_surface_outputs.py
```

Expected: FAIL while `ci.yml` still contains inline shell bodies.

---

### Task 6: Thin `.github/workflows/ci.yml`

**Files:**
- Modify: `.github/workflows/ci.yml`

- [ ] **Step 1: Delegate each PR gate step to the runner**

Keep job names and step names stable, but replace inline shell details with the matching `tools.guardrail_targets` command for each stage.

- [ ] **Step 2: Run the contract suite to verify GREEN**

Run the same command from Task 5 Step 2.

Expected: PASS.

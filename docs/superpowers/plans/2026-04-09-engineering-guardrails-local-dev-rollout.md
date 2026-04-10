# Engineering Guardrails And Local Developer Experience Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把工程门禁 spec 落成可执行的 `CI / pre-commit / contract / docs` 一致口径，修掉 PR Gate 对 active docs surface 的漏触发、Main Full 的 tests-only 误分类，以及本地异常回退说明缺口。

**Architecture:** 这份计划只处理“工程门禁与本地开发体验”这一条治理线，不碰运行交付、热点 owner 收口或业务实现。做法是先用 contract 锁住分类词表、active docs surface 与职责边界，再分别对齐 `ci.yml`、`ci-full.yml` 和治理文档，最后用 repo-local guardrail 命令与 contract 测试验证没有引入第二套机器真相源。

**Tech Stack:** GitHub Actions YAML, pre-commit, Python 3.12, pytest, repo-local guardrail scripts, Markdown docs

---

## Scope Check

这份 plan 只覆盖以下工程门禁实现面：

- `PR Gate / Main Full / Nightly / pre-commit` 的职责边界
- `docs-only / tests-only / baseline-only / guardrail-truth-source-only / workflow-only / pre-commit-only` 的分类语义
- active gate docs sync surface 的触发与同步
- Git 基线异常、本地环境异常时的显式回退说明

明确不包含：

- strict hotspot bundle 的业务路径增删
- broad-exception allowlist 条目治理
- 新的统一本地入口（`Makefile` / `scripts/dev-check` / `justfile` 等）
- probes、单容器 runtime baseline、split / 镜像角色
- 任何业务 owner、parser、crawler、share resolver 的实现改造

## File Map

- Create: `tests/contract/test_engineering_guardrails_rollout_contract.py`
  - 新的工程门禁 rollout contract；锁定 active docs surface、分类词表、职责边界与异常回退规则。
- Modify: `.github/workflows/ci.yml`
  - PR Gate 的触发条件、分类输出、guardrail truth source 检测和 contract step 列表。
- Modify: `.github/workflows/ci-full.yml`
  - Main Full 的 tests-only 分类与 suite 路由，避免测试改动被误路由。
- Modify: `docs/CI_LAYERED_STRATEGY.md`
  - 面向人的 CI 分层说明、active docs surface、workflow-only / pre-commit-only 语义与本地回退规则。
- Modify: `docs/GOVERNANCE_LEDGER.md`
  - 当前 active gate、分类词表、受控同步面与例外台账说明。
- Modify: `docs/EXCEPTION_HANDLING.md`
  - Git 基线异常 / 本地环境异常时的显式 fallback 指引。
- Verify only: `.pre-commit-config.yaml`
  - 这轮不新造本地入口，只验证当前 hook 仍与 spec 一致。
- Verify only: `tools/check_layering.py`
- Verify only: `tools/check_modularity.py`
- Verify only: `tools/scan_swallowed_exceptions.py`
  - 作为 repo-local guardrail 真相源，最终要用显式命令证明可达。

## Task 1: 锁定 active docs surface 与工程门禁分类合同

**Files:**
- Create: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `.github/workflows/ci.yml`

- [ ] **Step 1: 写失败 contract，锁定 PR Gate 不能在 trigger 层跳过 active docs surface**

在 `tests/contract/test_engineering_guardrails_rollout_contract.py` 新建最小 contract，至少覆盖下面三条：

```python
ACTIVE_DOC_SECTION_MATRIX = {
    "docs/CI_LAYERED_STRATEGY.md": [
        "### 1) PR Gate：`.github/workflows/ci.yml`",
        "## 本地提交护栏",
        "## 本地热点治理",
        "### 2) Main Full：`.github/workflows/ci-full.yml`",
        "### 3) Nightly Regression：`.github/workflows/ci-nightly.yml`",
    ],
    "docs/GOVERNANCE_LEDGER.md": [
        "## strict hotspot bundle",
    ],
}

CONTROLLED_DOC_FALLBACK_MARKERS = {
    "docs/CI_LAYERED_STRATEGY.md": [
        "当前 active",
        "现行",
        "truth source",
    ],
    "docs/GOVERNANCE_LEDGER.md": [
        "当前已生效门禁",
        "现行 PR gate",
        "guardrail truth source",
        "broad-exception baseline",
        "现行例外审批事实",
    ],
}

def _workflow_on(workflow: dict[str, Any]) -> dict[str, Any]:
    return workflow.get("on") or workflow.get(True) or {}

def test_pr_gate_does_not_skip_active_guardrail_docs_at_trigger_level() -> None:
    workflow = _load_yaml(CI_WORKFLOW)
    pull_request = _workflow_on(workflow)["pull_request"]
    assert "paths-ignore" not in pull_request

def test_pr_gate_detect_step_marks_active_docs_as_guardrail_truth_sources() -> None:
    run_script = _detect_step(_load_yaml(CI_WORKFLOW))["run"]
    assert "git diff --unified=0" in run_script or "git diff -U0" in run_script
    for path, sections in ACTIVE_DOC_SECTION_MATRIX.items():
        assert path in run_script
        missing_sections = [section for section in sections if section not in run_script]
        assert not missing_sections, (path, missing_sections)
    for path, markers in CONTROLLED_DOC_FALLBACK_MARKERS.items():
        assert any(marker in run_script for marker in markers), path
    assert "guardrail_truth_sources=true" in run_script

def test_pr_gate_contract_step_includes_engineering_rollout_contract() -> None:
    run_script = _named_step(_job(_load_yaml(CI_WORKFLOW), "tests_fast"), "Run contract guardrail tests (PR gate)")["run"]
    assert "tests/contract/test_engineering_guardrails_rollout_contract.py" in run_script
```

不要在这一步顺手改 workflow；先把红灯造出来。

- [ ] **Step 2: 运行 contract，确认当前确实失败**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_engineering_guardrails_rollout_contract.py
```

Expected:
- FAIL
- 至少有一条错误明确指出 `ci.yml` 仍在 trigger 层忽略 docs，或者 contract step 还没收这份新测试

- [ ] **Step 3: 修改 `ci.yml` 触发与 contract step，让 active docs surface 真正进入 PR Gate**

实现要点：

- 删除 `pull_request.paths-ignore`
- 在 `Detect changed files` 里改成“章节级 / 标记级命中”：
  - 只在 `git diff --unified=0` 的 hunk 命中受控 heading 或 `当前 active / 现行 / truth source` 标记时，才把 `docs/CI_LAYERED_STRATEGY.md`、`docs/GOVERNANCE_LEDGER.md` 升级成 `guardrail_truth_sources=true`
  - 不要把这两份文档的普通说明、历史台账或无关段落整文件升级成 truth-source 变更
- 在 `Run contract guardrail tests (PR gate)` 里追加新 contract 文件

目标形态示例：

```yaml
on:
  pull_request:
  merge_group:
```

```bash
doc_patch="$(git diff --unified=0 "$base_sha" "$head_sha" -- "$f")"
if printf '%s\n' "$doc_patch" | grep -Eq '^[+-].*(### 1\) PR Gate|## 本地提交护栏|## 本地热点治理|### 2\) Main Full|### 3\) Nightly Regression|## strict hotspot bundle|当前 active|当前已生效门禁|现行|truth source|guardrail truth source|broad-exception baseline|现行例外审批事实)'; then
    docs_only=false
    guardrail_truth_sources=true
fi
```

- [ ] **Step 4: 重跑 contract，确认 PR Gate 不再漏掉 active docs surface**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_engineering_guardrails_rollout_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交 active docs surface 修复**

```bash
git add \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  .github/workflows/ci.yml
git commit -m "test(governance): 锁定工程门禁 active docs 合同"
```

## Task 2: 对齐 PR Gate 分类词表与累积验证语义

**Files:**
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `.github/workflows/ci.yml`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`

- [ ] **Step 1: 写失败 contract，锁定分类词表和“触碰什么就验证什么”的累积语义**

在 `tests/contract/test_engineering_guardrails_rollout_contract.py` 追加断言，至少覆盖：

- 文档里必须出现这些术语：`guardrail-truth-source-only`、`baseline-only`、`workflow-only`、`pre-commit-only`
- `ci.yml` 的 detect step 必须同时识别 workflow / pre-commit / guardrail scripts / baseline / contract / 受控 active docs surface
- 文档明确写出“触碰到的 truth-source surface 累积最低必跑验证”，而不是主标签裁决

示例骨架：

```python
REQUIRED_TERMS = [
    "guardrail-truth-source-only",
    "baseline-only",
    "workflow-only",
    "pre-commit-only",
    "触碰到的 truth-source surface 累积最低必跑验证",
]

def test_engineering_docs_publish_the_current_guardrail_vocabulary() -> None:
    docs = _read(CI_DOC) + "\n" + _read(GOVERNANCE_LEDGER)
    missing = [term for term in REQUIRED_TERMS if term not in docs]
    assert not missing, missing
```

- [ ] **Step 2: 运行新 contract，确认现状仍然缺词或缺分类**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_engineering_guardrails_rollout_contract.py::test_engineering_docs_publish_the_current_guardrail_vocabulary
```

Expected:
- FAIL
- 报错能指出缺少的术语或文档标记

- [ ] **Step 3: 同步 `ci.yml`、`CI_LAYERED_STRATEGY`、`GOVERNANCE_LEDGER` 的现行词表**

最小实现要求：

- `ci.yml` detect step 至少对以下 surface 有显式判断：
  - `.github/workflows/*`
  - `.pre-commit-config.yaml`
  - `tools/check_layering.py`
  - `tools/check_modularity.py`
  - `tools/scan_swallowed_exceptions.py`
  - `tools/baselines/*`
  - `tests/contract/*`
  - `docs/CI_LAYERED_STRATEGY.md` 的受控 heading / `当前 active / 现行 / truth source` 标记
  - `docs/GOVERNANCE_LEDGER.md` 的受控 heading / `当前已生效门禁 / 现行 PR gate / guardrail truth source` 标记
- `docs/CI_LAYERED_STRATEGY.md` 与 `docs/GOVERNANCE_LEDGER.md` 明确写出当前分类词表和“累积最低必跑验证”的规则
- 不新建第二套 classifier 脚本；继续以 `ci.yml` 为 live merge truth source

- [ ] **Step 4: 重跑 contract，确认词表和累积验证语义已经对齐**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_engineering_guardrails_rollout_contract.py
```

Expected:
- PASS
- 不再报缺词、缺判断分支或主标签误导

- [ ] **Step 5: 提交分类词表与 docs sync**

```bash
git add \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  .github/workflows/ci.yml \
  docs/CI_LAYERED_STRATEGY.md \
  docs/GOVERNANCE_LEDGER.md
git commit -m "ci(governance): 对齐工程门禁分类词表"
```

## Task 3: 修复 Main Full 的 tests-only 路由

**Files:**
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `docs/CI_LAYERED_STRATEGY.md`

- [ ] **Step 1: 写失败 contract，锁定 tests-only 改动必须跑对 suite**

在 contract 文件里增加一个轻量 evaluator，断言下面场景：

- 只改 `tests/unit/*` 时：`run_unit=true`
- 只改 `tests/integration/*` 时：`run_integration=true`
- 只改 `tests/contract/*` 时：`run_contract=true`
- 只改 `tests/property/*` 时：`run_property=true`

示例：

```python
def test_ci_full_routes_tests_only_changes_to_the_correct_suite() -> None:
    workflow = _load_yaml(CI_FULL_WORKFLOW)
    detect = _detect_step(workflow)["run"]
    for marker in [
        "tests/integration/",
        "tests/contract/",
        "tests/property/",
    ]:
        assert marker in detect
```

- [ ] **Step 2: 运行 contract，确认当前 `ci-full.yml` 仍有 tests-only 漏路由**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_engineering_guardrails_rollout_contract.py::test_ci_full_routes_tests_only_changes_to_the_correct_suite
```

Expected:
- FAIL
- 失败原因能指向 `ci-full.yml` 还没有显式区分 `tests/integration` / `tests/contract` / `tests/property`

- [ ] **Step 3: 修改 `ci-full.yml`，把 tests-only 路由拆成真实 suite 粒度**

实现要点：

- 在 detect step 里显式跟踪：
  - `touched_unit_tests`
  - `touched_integration_tests`
  - `touched_contract_tests`
  - `touched_property_tests`
- 当 `tests_only=true` 时，按测试目录决定 `run_unit` / `run_integration` / `run_contract` / `run_property`
- 同步更新 `docs/CI_LAYERED_STRATEGY.md`，写清楚 Main Full 只做 merge 后广覆盖回归，不是第二套 merge gate

- [ ] **Step 4: 重跑 contract，确认 tests-only 不再漏跑**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_engineering_guardrails_rollout_contract.py::test_ci_full_routes_tests_only_changes_to_the_correct_suite
```

Expected:
- PASS

- [ ] **Step 5: 提交 Main Full 分类修复**

```bash
git add \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  .github/workflows/ci-full.yml \
  docs/CI_LAYERED_STRATEGY.md
git commit -m "ci(governance): 修复 main full 的 tests-only 路由"
```

## Task 4: 同步本地异常回退与 repo-local 护栏可达性

**Files:**
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Verify only: `.pre-commit-config.yaml`

- [ ] **Step 1: 写失败 contract，锁定 Git 基线异常 / 本地环境异常的文档口径**

在 contract 文件中加入断言，要求三份文档至少共同覆盖这些标记：

```python
REQUIRED_FALLBACK_MARKERS = [
    "Git 基线异常",
    "本地环境异常",
    ".venv/bin",
    "python -m",
    "不允许临时降级到任意系统 Python",
]
```

- [ ] **Step 2: 运行 contract，确认当前 fallback 说明仍不完整**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_engineering_guardrails_rollout_contract.py::test_docs_publish_git_and_local_env_fallback_rules
```

Expected:
- FAIL
- 缺失项指向 `EXCEPTION_HANDLING.md`、`CI_LAYERED_STRATEGY.md` 或 `GOVERNANCE_LEDGER.md`

- [ ] **Step 3: 同步三份文档，但不要引入第二套本地入口**

实现要求：

- `docs/CI_LAYERED_STRATEGY.md` 写明：
  - `.venv/bin/...` 目前只是过渡实现细节
  - Git 基线异常时优先用显式 `--paths`
  - 本地 pre-commit 示例统一改成 repo-local 可执行口径（例如 `.venv/bin/pre-commit ...`），不要再保留裸 `pre-commit ...`
- `docs/GOVERNANCE_LEDGER.md` 记录：
  - 当前 active gate 的异常回退边界
  - `workflow-only / pre-commit-only` 的最低 smoke 要求
- `docs/EXCEPTION_HANDLING.md` 写明：
  - `.venv` 缺失时只能显式失败并提示 bootstrap
  - hook 二进制不可用时可以 `python -m ...` 临时直调
  - 不允许把这种直调扩散成新的长期入口

- [ ] **Step 4: 跑 contract + repo-local 护栏命令，证明文档和真实命令没打架**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_engineering_guardrails_rollout_contract.py
```

Expected:
- PASS

Run:

```bash
PYTHONPATH=. .venv/bin/python -m tools.check_layering --baseline tools/baselines/check_layering.txt
PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths services/tgbot/usecases.py
PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions --brief --paths services/crawler/usecases.py
.venv/bin/pre-commit run check-layering-baseline --all-files
```

Expected:
- 四条命令都能执行完成
- 不出现“入口不存在”或语法级错误

- [ ] **Step 5: 提交 fallback 文档与最终验证结果**

```bash
git add \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  docs/CI_LAYERED_STRATEGY.md \
  docs/GOVERNANCE_LEDGER.md \
  docs/EXCEPTION_HANDLING.md
git commit -m "docs(governance): 同步工程门禁异常回退口径"
```

## Final Verification

- [ ] **Step 1: 运行本计划新增 contract**

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_engineering_guardrails_rollout_contract.py
```

Expected:
- PASS

- [ ] **Step 2: 回归现有治理合同**

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_plan3_alignment_contract.py \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_governance_phase_d_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py
```

Expected:
- PASS

- [ ] **Step 3: 做一次最小 workflow / docs 真相源烟测**

Run:

```bash
.venv/bin/python - <<'PY'
from pathlib import Path

import yaml

for workflow_path in [
    ".github/workflows/ci.yml",
    ".github/workflows/ci-full.yml",
]:
    assert Path(workflow_path).exists(), workflow_path
    yaml.safe_load(Path(workflow_path).read_text(encoding="utf-8"))

docs_expectations = {
    "docs/CI_LAYERED_STRATEGY.md": ["PR Gate", "Main Full", "Nightly"],
    "docs/GOVERNANCE_LEDGER.md": ["guardrail truth source", "strict hotspot bundle"],
    "docs/EXCEPTION_HANDLING.md": ["Git 基线异常", "本地环境异常"],
}

for path, markers in docs_expectations.items():
    text = Path(path).read_text(encoding="utf-8")
    for marker in markers:
        assert marker in text, (path, marker)

print("engineering_guardrails_rollout_smoke_ok")
PY
```

Expected:
- 输出 `engineering_guardrails_rollout_smoke_ok`

- [ ] **Step 4: 汇总提交**

```bash
git log --oneline -n 4
```

Expected:
- 能看到本计划对应的 3-4 个 Conventional Commit

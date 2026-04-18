# Engineering Guardrails And Local Entry Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 恢复本地工程门禁的可信度，让 `tree_clean / run_guardrails / CI / pre-commit / docs` 回到同一套真相源，并为开发者提供单一的 Python 3.12 本地验证入口。

**Architecture:** 这份计划只处理工具链和门禁口径，不碰业务逻辑。做法是先用 contract 和 unit test 锁住 `release-surface` 与 `worktree-hygiene` 的差异，再把 strict hotspot 清单抽成单一真相源，最后引入统一的本地验证入口脚本与文档。

**Tech Stack:** Python 3.12、pytest、repo-local tools、GitHub Actions YAML、pre-commit、shell script

---

**Parent Spec:** `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`

## File Map

- Create: `tools/guardrail_targets.py`
- Create: `tests/unit/tools/test_check_tree_clean_modes.py`
- Create: `tests/unit/tools/test_run_guardrails_modes.py`
- Create: `scripts/dev_verify.sh`
- Modify: `tools/check_tree_clean.py`
- Modify: `tools/run_guardrails.py`
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `.github/workflows/ci.yml`
- Modify: `.pre-commit-config.yaml`
- Modify: `docs/CI_LAYERED_STRATEGY.md`

### Task 1: 先锁 tree clean 模式，别让本地缓存把发布面门禁冲成摆设

**Files:**
- Create: `tests/unit/tools/test_check_tree_clean_modes.py`
- Modify: `tools/check_tree_clean.py`
- Test: `tests/unit/tools/test_check_tree_clean_modes.py`

- [ ] **Step 1: 写失败测试，锁定 `release-surface` 与 `worktree-hygiene` 两种模式**

```python
def test_release_surface_ignores_untracked_virtualenv(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, tracked_files={"app.py": "print('ok')\n"}, extra_dirs=[".venv/lib"])
    result = check_tree_clean.scan(repo, mode="release-surface")
    assert ".venv/" not in result.bad


def test_worktree_hygiene_flags_virtualenv_and_caches(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, tracked_files={"app.py": "print('ok')\n"}, extra_dirs=[".venv/lib", "__pycache__"])
    result = check_tree_clean.scan(repo, mode="worktree-hygiene")
    assert ".venv/" in result.bad
    assert "__pycache__/" in result.bad
```

- [ ] **Step 2: 运行测试，确认现状先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/tools/test_check_tree_clean_modes.py
```

Expected:
- FAIL
- 报错集中在当前 `check_tree_clean.py` 没有 mode 概念

- [ ] **Step 3: 写最小实现，为 `check_tree_clean.py` 增加 mode 和扫描结果对象**

```python
@dataclass(slots=True)
class TreeCleanResult:
    bad: list[str]


def scan(repo_root: Path, *, mode: str) -> TreeCleanResult:
    ...
```

要求：
- `release-surface` 只检查 tracked / packaging surface
- `worktree-hygiene` 才检查 `.venv`、`__pycache__`、`.pytest_cache` 等本地脏目录

- [ ] **Step 4: 复跑测试确认转绿**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/tools/test_check_tree_clean_modes.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add tools/check_tree_clean.py tests/unit/tools/test_check_tree_clean_modes.py
git commit -m "test(guardrails): 锁定 tree clean 双模式"
```

### Task 2: 抽 strict hotspot 真相源，并让 run_guardrails / CI / pre-commit 共用它

**Files:**
- Create: `tools/guardrail_targets.py`
- Create: `tests/unit/tools/test_run_guardrails_modes.py`
- Modify: `tools/run_guardrails.py`
- Modify: `.github/workflows/ci.yml`
- Modify: `.pre-commit-config.yaml`
- Modify: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Modify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- Test: `tests/unit/tools/test_run_guardrails_modes.py`
- Create/Test: `tests/unit/tools/test_guardrail_targets.py`
- Test: `tests/contract/test_engineering_guardrails_rollout_contract.py`
- Test: `tests/contract/test_governance_guardrails_contract.py`
- Test: `tests/contract/test_hotspot_guardrails_phase2_contract.py`

- [ ] **Step 1: 写失败测试，锁 `run_guardrails` 支持 `local / ci / full` 三种模式**

```python
def test_run_guardrails_local_mode_excludes_tree_hygiene_by_default() -> None:
    result = run_guardrails.resolve_checks(mode="local")
    assert "tools.check_tree_clean:worktree-hygiene" not in result
    assert "tools.check_tree_clean:release-surface" in result


def test_run_guardrails_uses_shared_hotspot_registry() -> None:
    from tools.guardrail_targets import STRICT_HOTSPOT_PATHS
    assert "services/crawler/usecases.py" in STRICT_HOTSPOT_PATHS
```

- [ ] **Step 2: 运行测试，确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/tools/test_run_guardrails_modes.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py
```

Expected:
- FAIL
- 失败点集中在 `run_guardrails.py` 没有 mode，CI / pre-commit 仍各自内联 hotspot 清单

- [ ] **Step 3: 写最小实现，新增 `guardrail_targets.py` 并收口调用方**

```python
STRICT_HOTSPOT_PATHS = (
    "tg_bot/features/share/callbacks.py",
    "services/crawler/usecases.py",
    "notifier/worker.py",
    ...
)
```

要求：
- `run_guardrails.py` 通过共享 registry 决定 strict hotspot
- CI 和 pre-commit 不再各自复制一份路径清单
- CI / pre-commit 改为调用 `tools.guardrail_targets` 作为 strict hotspot 的机器真相源
- 旧 contract 同步切到“CI / pre-commit 调共享入口，docs / ledger 保留人类可读路径面”的口径

- [ ] **Step 4: 复跑测试与 contract**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/tools/test_run_guardrails_modes.py \
  tests/unit/tools/test_guardrail_targets.py \
  tests/contract/test_engineering_guardrails_rollout_contract.py \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py
```

Expected:
- PASS

- [ ] **Step 5: 提交**

```bash
git add tools/guardrail_targets.py tools/run_guardrails.py .github/workflows/ci.yml .pre-commit-config.yaml tests/unit/tools/test_run_guardrails_modes.py tests/unit/tools/test_guardrail_targets.py tests/contract/test_engineering_guardrails_rollout_contract.py tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py
git commit -m "refactor(guardrails): 收口本地与CI热点真相源"
```

### Task 3: 引入统一本地入口，锁死 Python 3.12 与 guardrail 默认姿势

**Files:**
- Create: `scripts/dev_verify.sh`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `tools/run_guardrails.py`
- Test: `tests/contract/test_engineering_guardrails_rollout_contract.py`

- [ ] **Step 1: 写失败 contract，锁文档和脚本都必须明确使用 `.venv/bin/python3.12`**

```python
def test_local_verify_entry_uses_repo_python_312() -> None:
    script = Path("scripts/dev_verify.sh").read_text(encoding="utf-8")
    assert "./.venv/bin/python3.12" in script


def test_ci_strategy_doc_mentions_single_local_entry() -> None:
    text = Path("docs/CI_LAYERED_STRATEGY.md").read_text(encoding="utf-8")
    assert "scripts/dev_verify.sh" in text
```

- [ ] **Step 2: 跑 contract，确认当前先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/contract/test_engineering_guardrails_rollout_contract.py
```

Expected:
- FAIL

- [ ] **Step 3: 写最小实现，新增统一入口脚本**

```bash
#!/usr/bin/env bash
set -euo pipefail

PY="./.venv/bin/python3.12"
test -x "$PY"
PYTHONPATH=. "$PY" -m tools.run_guardrails --mode local
```

- [ ] **Step 4: 运行脚本确认可用**

Run:

```bash
bash scripts/dev_verify.sh
```

Expected:
- 命令本身可运行
- 失败时给出真实代码/测试问题，而不是解释器漂移

- [ ] **Step 5: 提交**

```bash
git add scripts/dev_verify.sh docs/CI_LAYERED_STRATEGY.md tools/run_guardrails.py
git commit -m "chore(guardrails): 增加统一本地验证入口"
```

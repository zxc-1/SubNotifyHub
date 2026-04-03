# Solution A Docs Governance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 先把方案 A 的文档真相源校准好，让 active compatibility ledger、`findings.md`、`progress.md` 和 docs contract 说的是同一件事。

**Architecture:** 本计划只处理文档治理，不碰业务代码。`PR-A0` 先修 active ledger 与已退场 shim 事实不一致的问题，`PR-A1` 再补 docs consistency contract，把 active / archive / removed 三种状态边界锁死。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Markdown, Python 3.12, pytest contract tests
**Execution Environment:** 先在仓库根目录执行 `python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文所有 `python3 -m pytest -q ...` 与 `python3 - <<'PY'` 命令都默认在这个已激活的 Python 3.12 dev 环境里运行，不要直接用系统默认 `python3`。

---

## File Map

- Modify: `docs/compatibility-debt-ledger.md`
- Modify: `findings.md`
- Modify: `progress.md`
- Modify: `tests/contract/test_removed_deprecated_shims.py`
- Create: `tests/contract/test_docs_compat_ledger_consistency.py`

### Task 1: PR-A0 Active Ledger 真相校准

**Files:**
- Modify: `tests/contract/test_removed_deprecated_shims.py`
- Modify: `docs/compatibility-debt-ledger.md`
- Modify: `findings.md`
- Modify: `progress.md`

- [ ] **Step 1: 写失败测试，锁定 active ledger 不得继续列出已退场 shim**

```python
from pathlib import Path


def test_active_ledger_does_not_list_removed_shims_as_active() -> None:
    active = Path("docs/compatibility-debt-ledger.md").read_text(encoding="utf-8")
    assert "settings/_legacy_all.py" not in active
    assert "core/logging_setup.py" not in active
    assert "notifier/config.py" not in active
```

- [ ] **Step 2: 跑定向测试确认现在会红**

Run: `python3 -m pytest -q tests/contract/test_removed_deprecated_shims.py`
Expected: FAIL，active ledger 仍把 `CD-004 / CD-005 / CD-006` 记在 active 区

- [ ] **Step 3: 写最小实现**

```markdown
## docs/compatibility-debt-ledger.md
- 从 active / keep 区移除 `CD-004 settings/_legacy_all.py`
- 从 active / keep 区移除 `CD-005 core/logging_setup.py`、`core/bizlogger_adapter.py`、`core/env_store.py`
- 从 active / keep 区移除 `CD-006 notifier/config.py`、`notifier/models.py`、`notifier/services.py`、`notifier/security.py`
- 不要在 active ledger 主表里保留这些已退场对象；退场说明只写入 `findings.md` / `progress.md`，后续 archive / observability 证据单独沉淀

## findings.md
- 追加一条 `PR-A0` 记录，说明 active ledger 与 removed-shim reality 已对齐

## progress.md
- 追加一条 `PR-A0` 记录，说明这次只修文档真相源，不触碰 shim 运行时边界
```

- [ ] **Step 4: 复跑定向测试**

Run: `python3 -m pytest -q tests/contract/test_removed_deprecated_shims.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/contract/test_removed_deprecated_shims.py docs/compatibility-debt-ledger.md findings.md progress.md
git commit -m "docs: align active compatibility ledger with removed shims"
```

### Task 2: PR-A1 Docs Consistency Contract

**Files:**
- Create: `tests/contract/test_docs_compat_ledger_consistency.py`
- Modify: `docs/compatibility-debt-ledger.md`
- Modify: `findings.md`
- Modify: `progress.md`

- [ ] **Step 1: 写失败测试，锁定 active ledger 主表只保留 active 语义**

```python
from pathlib import Path

REMOVED_MARKERS = (
    "settings/_legacy_all.py",
    "core/logging_setup.py",
    "notifier/config.py",
)


def test_active_ledger_does_not_re_describe_removed_entries_as_active() -> None:
    active = Path("docs/compatibility-debt-ledger.md").read_text(encoding="utf-8")
    assert "已删除" not in active
    assert "已退场" not in active
    for marker in REMOVED_MARKERS:
        assert marker not in active
```

- [ ] **Step 2: 跑定向测试确认边界尚未锁死**

Run: `python3 -m pytest -q tests/contract/test_docs_compat_ledger_consistency.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
from pathlib import Path


def _load_active_ledger() -> str:
    return Path("docs/compatibility-debt-ledger.md").read_text(encoding="utf-8")


def test_active_ledger_does_not_re_describe_removed_entries_as_active() -> None:
    active = _load_active_ledger()
    assert "已删除" not in active
    assert "已退场" not in active
```

同时把 `docs/compatibility-debt-ledger.md` 维持为“当前仍保留的 compat / fallback / alias 风险”主表，不要把 removed / retired 说明重新写回这个文件；退场证据后续沉淀到 archive / evidence 文档。

- [ ] **Step 4: 复跑 docs contract**

Run: `python3 -m pytest -q tests/contract/test_docs_compat_ledger_consistency.py tests/contract/test_removed_deprecated_shims.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/contract/test_docs_compat_ledger_consistency.py docs/compatibility-debt-ledger.md findings.md progress.md
git commit -m "test: lock compatibility docs consistency boundaries"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，原因是旧版把 docs、degraded、guardrail 混在一份 foundation 计划里。
- Iteration 2 (`2026-04-03`): Approved，active plan set reviewer 已确认无阻塞性问题。
- Iteration 3 (`2026-04-03`): Approved，统一补齐 Python 3.12 dev 环境前置与 buildability 约束后，active plan set reviewer 已确认无新的阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-docs-governance.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development，按 task 派 fresh worker，task 间复审。
2. Inline Execution - Use @superpowers:executing-plans，在当前会话按 task 批量执行并做 checkpoint。

Current status: reviewer approved；可以直接向人类提供两种执行选项。

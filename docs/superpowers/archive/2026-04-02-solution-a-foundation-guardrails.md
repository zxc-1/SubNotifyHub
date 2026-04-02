# Solution A Foundation And Guardrails Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 先把方案 A 的基础地基打平：active 文档真相、docs consistency contract、shared degraded 语义和 broad-exception 护栏一次性立起来，给后续所有域拆分提供统一边界。

**Architecture:** 本计划只处理 shared foundation，不碰业务功能。先把 active ledger 与 removed shim reality 对齐，再补文档一致性 contract，随后在现有异常与日志基础设施上扩 shared degraded 语义，最后用 AST/文本护栏阻止 service/usecase 层继续长出新的裸 `except Exception`。执行时配合 @superpowers:verification-before-completion 和 @superpowers:requesting-code-review。

**Tech Stack:** Python 3.12, pytest, Ruff, existing contract tests, structured bizlog

---

## File Map

- Modify: `docs/compatibility-debt-ledger.md`
- Modify: `findings.md`
- Modify: `progress.md`
- Modify: `core/exceptions/base.py`
- Modify: `core/exceptions/recovery.py`
- Modify: `core/logging/best_effort.py`
- Create: `tests/contract/test_docs_compat_ledger_consistency.py`
- Create: `tests/unit/test_degraded_result_logging.py`
- Create: `tests/contract/test_no_broad_exception_outside_boundaries.py`

### Task 1: PR-A0 Active Ledger 真相校准

**Files:**
- Modify: `docs/compatibility-debt-ledger.md`
- Modify: `findings.md`
- Modify: `progress.md`
- Test: `tests/contract/test_removed_deprecated_shims.py`

- [ ] **Step 1: 写失败测试，证明 active ledger 还在引用已删除 shim**

```python
def test_active_ledger_does_not_keep_removed_shims() -> None:
    text = Path("docs/compatibility-debt-ledger.md").read_text(encoding="utf-8")
    assert "settings/_legacy_all.py" not in text
```

- [ ] **Step 2: 跑测试确认现在会红**

Run: `pytest -q tests/contract/test_removed_deprecated_shims.py tests/contract/test_docs_compat_ledger_consistency.py`
Expected: FAIL，active ledger 仍保留 removed shim 叙述

- [ ] **Step 3: 写最小修正**

```markdown
将 `CD-004 / CD-005 / CD-006` 从 active keep/remove-later 区移出，改为“已退场，详见 archive/外部 tracker”。
```

- [ ] **Step 4: 复跑定向测试**

Run: `pytest -q tests/contract/test_removed_deprecated_shims.py tests/contract/test_docs_compat_ledger_consistency.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add docs/compatibility-debt-ledger.md findings.md progress.md tests/contract/test_docs_compat_ledger_consistency.py
git commit -m "docs: align active ledger with removed shim reality"
```

### Task 2: PR-A1 Docs Consistency Contract

**Files:**
- Create: `tests/contract/test_docs_compat_ledger_consistency.py`
- Modify: `findings.md`
- Modify: `progress.md`

- [ ] **Step 1: 写失败测试，锁定 active docs 与 archive docs 边界**

```python
def test_archive_tracker_entries_are_not_described_as_active_work() -> None:
    active = Path("docs/compatibility-debt-ledger.md").read_text(encoding="utf-8")
    assert "已删除" not in active
```

- [ ] **Step 2: 运行测试确认边界没锁死前会红**

Run: `pytest -q tests/contract/test_docs_compat_ledger_consistency.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
def load_active_ledger_text() -> str:
    return Path("docs/compatibility-debt-ledger.md").read_text(encoding="utf-8")
```

把 consistency contract 写完整：active ledger 不允许引用已删除文件，不允许把 archive tracker 里的“已关闭”对象再次记成 active keep。

- [ ] **Step 4: 复跑 docs consistency contract**

Run: `pytest -q tests/contract/test_docs_compat_ledger_consistency.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/contract/test_docs_compat_ledger_consistency.py findings.md progress.md
git commit -m "test: lock active compatibility docs consistency"
```

### Task 3: PR-A2 Shared Degraded 语义

**Files:**
- Modify: `core/exceptions/base.py`
- Modify: `core/exceptions/recovery.py`
- Modify: `core/logging/best_effort.py`
- Create: `tests/unit/test_degraded_result_logging.py`

- [ ] **Step 1: 写失败测试，锁定 degraded 字段**

```python
def test_best_effort_log_emits_degraded_fields(caplog) -> None:
    emit_degraded_event("dashboard_emby_recent", reason="http_timeout")
    assert any("degraded" in record.message for record in caplog.records)
```

- [ ] **Step 2: 跑测试确认会红**

Run: `pytest -q tests/unit/test_degraded_result_logging.py tests/contract/test_structured_log_properties.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
@dataclass(frozen=True)
class DegradedContext:
    source: str
    reason: str
    recovered_by: str
    impact_scope: str
```

在共享异常/恢复/日志模块里补齐 degraded 结构和统一日志字段，避免各模块继续手搓“已忽略异常并继续执行”。

- [ ] **Step 4: 复跑共享基础设施测试**

Run: `pytest -q tests/unit/test_degraded_result_logging.py tests/contract/test_structured_log_properties.py tests/contract/test_warn_fail_has_next_steps.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add core/exceptions/base.py core/exceptions/recovery.py core/logging/best_effort.py tests/unit/test_degraded_result_logging.py
git commit -m "refactor: add shared degraded semantics"
```

### Task 4: PR-A3 Broad Exception Guardrail

**Files:**
- Create: `tests/contract/test_no_broad_exception_outside_boundaries.py`
- Modify: `findings.md`
- Modify: `progress.md`

- [ ] **Step 1: 写失败测试，锁定 service/usecase 层不能继续长裸 broad catch**

```python
def test_service_and_usecase_layers_have_no_new_broad_except() -> None:
    offenders = scan_python_files(("services", "application/usecases"))
    assert offenders == []
```

- [ ] **Step 2: 跑测试确认 guardrail 先红**

Run: `pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
ALLOWED_BOUNDARY_PATHS = {
    "core/logging/best_effort.py",
    "core/exceptions/recovery.py",
}
```

实现基于 AST/路径白名单的 contract，只拦“新增的非 boundary broad catch”，不去误伤历史 boundary 模块。

- [ ] **Step 4: 复跑 contract**

Run: `pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/contract/test_no_broad_exception_outside_boundaries.py findings.md progress.md
git commit -m "test: add broad exception guardrail outside boundaries"
```

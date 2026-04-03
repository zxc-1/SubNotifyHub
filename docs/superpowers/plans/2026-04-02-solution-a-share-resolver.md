# Solution A Share Resolver Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 继续把 share resolver 的 compat facade owner 从 `decide.py` 收回 `decision_rules.py` / `flow_types.py`，让 facade 只做 thin delegate。

**Architecture:** 本计划只处理 share resolver 的 `decide.py`、`decision_rules.py`、`flow_types.py`。先锁定 delegation contract，再清 payload/state builder owner，最后把 facade 暴露面收薄。执行时配合 @superpowers:test-driven-development 和 @superpowers:verification-before-completion。

**Tech Stack:** Python 3.12, pytest, property tests, share-resolver contracts
**Execution Environment:** 先在仓库根目录执行 `python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文所有 `python3 -m pytest -q ...` 与 `python3 - <<'PY'` 命令都默认在这个已激活的 Python 3.12 dev 环境里运行，不要直接用系统默认 `python3`。

---

## File Map

- Modify: `application/usecases/share_resolver/decide.py`
- Modify: `application/usecases/share_resolver/decision_rules.py`
- Modify: `application/usecases/share_resolver/flow_types.py`
- Modify: `findings.md`
- Modify: `progress.md`
- Modify: `tests/unit/test_share_resolver_hotspots_pr16.py`
- Modify: `tests/unit/test_decide_decision_rules_direct_submodules_pr178.py`
- Modify: `tests/property/test_pre_resolve_properties.py`

### Task 1: PR-A14 锁定 `decide.py` 的 delegation contract

**Files:**
- Modify: `tests/unit/test_decide_decision_rules_direct_submodules_pr178.py`
- Modify: `application/usecases/share_resolver/decide.py`

- [ ] **Step 1: 写失败测试，锁定 `_single_candidate_auto_upgrade(...)`、`_maybe_fill_top_year_and_repick(...)`、`_maybe_rescore_top_candidates(...)` 都委托给 `decision_rules`**

```python
from pathlib import Path


def test_decide_module_keeps_private_helpers_as_thin_delegates() -> None:
    text = Path("application/usecases/share_resolver/decide.py").read_text(encoding="utf-8")
    assert "return await _decision_rules_module()._single_candidate_auto_upgrade(" in text
    assert "return await _decision_rules_module()._maybe_fill_top_year_and_repick(" in text
    assert "return await _decision_rules_module()._maybe_rescore_top_candidates(" in text
```

- [ ] **Step 2: 跑定向测试确认当前 contract 不完整**

Run: `python3 -m pytest -q tests/unit/test_decide_decision_rules_direct_submodules_pr178.py tests/unit/test_share_resolver_hotspots_pr16.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
async def _single_candidate_auto_upgrade(
    picked: Dict[str, Any],
    cands_all: List[Dict[str, Any]],
    q_title: str,
    used_title: str,
    q_year: Optional[int],
    force_mt: Optional[str],
    has_main_hint: bool,
    current_score: float,
    current_cov: float,
    current_gap: float,
) -> SingleCandidateUpgradeResult:
    return await _decision_rules_module()._single_candidate_auto_upgrade(
        picked=picked,
        cands_all=cands_all,
        q_title=q_title,
        used_title=used_title,
        q_year=q_year,
        force_mt=force_mt,
        has_main_hint=has_main_hint,
        current_score=current_score,
        current_cov=current_cov,
        current_gap=current_gap,
    )


async def _maybe_fill_top_year_and_repick(
    *,
    ok_pick: bool,
    q_year: Optional[int],
    cands_all: List[Dict[str, Any]],
    ctx: Dict[str, Any],
) -> bool:
    return await _decision_rules_module()._maybe_fill_top_year_and_repick(
        ok_pick=ok_pick,
        q_year=q_year,
        cands_all=cands_all,
        ctx=ctx,
    )


async def _maybe_rescore_top_candidates(
    *,
    cands_all: List[Dict[str, Any]],
    q_title: str,
    q_year: Optional[int],
    ctx: Dict[str, Any],
    ok_pick: bool,
) -> Tuple[List[Dict[str, Any]], bool]:
    return await _decision_rules_module()._maybe_rescore_top_candidates(
        cands_all=cands_all,
        q_title=q_title,
        q_year=q_year,
        ctx=ctx,
        ok_pick=ok_pick,
    )
```

不要新增本地 shadow 逻辑；如果 `decide.py` 里还残留规则分支，直接下沉到 `decision_rules.py`。

- [ ] **Step 4: 复跑 share resolver 定向回归**

Run: `python3 -m pytest -q tests/unit/test_decide_decision_rules_direct_submodules_pr178.py tests/unit/test_share_resolver_hotspots_pr16.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add application/usecases/share_resolver/decide.py tests/unit/test_decide_decision_rules_direct_submodules_pr178.py tests/unit/test_share_resolver_hotspots_pr16.py
git commit -m "refactor: keep share resolver decide helpers as thin delegates"
```

### Task 2: PR-A14 把 payload/state builder owner 固定到 `flow_types.py`

**Files:**
- Modify: `application/usecases/share_resolver/flow_types.py`
- Modify: `application/usecases/share_resolver/decide.py`
- Modify: `tests/unit/test_share_resolver_hotspots_pr16.py`

- [ ] **Step 1: 写失败测试，锁定 `CandidateBuildContext` / `CandidateDecisionState` 只能从 `flow_types.py` 取**

```python
from pathlib import Path


def test_flow_types_remains_payload_state_owner() -> None:
    decide_text = Path("application/usecases/share_resolver/decide.py").read_text(encoding="utf-8")
    flow_text = Path("application/usecases/share_resolver/flow_types.py").read_text(encoding="utf-8")
    assert "class CandidateBuildContext" not in decide_text
    assert "class CandidateDecisionState" not in decide_text
    assert "class CandidateBuildContext" in flow_text
    assert "class CandidateDecisionState" in flow_text
```

- [ ] **Step 2: 跑定向测试确认当前 owner 边界没锁死**

Run: `python3 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
# application/usecases/share_resolver/flow_types.py
def candidate_build_context_from_payload(payload: dict[str, Any]) -> CandidateBuildContext:
    data = payload if isinstance(payload, dict) else {}
    return CandidateBuildContext(
        q_title=str(data.get("q_title") or ""),
        q_year=data.get("q_year"),
        used_title=str(data.get("used_title") or ""),
        used_year=data.get("used_year"),
    )


def candidate_decision_state_from_payload(payload: dict[str, Any]) -> CandidateDecisionState:
    data = payload if isinstance(payload, dict) else {}
    return CandidateDecisionState(
        ok_pick=bool(data.get("ok_pick")),
        picked=data.get("picked") if isinstance(data.get("picked"), dict) else None,
        decision=str(data.get("decision") or ""),
        decision_code=str(data.get("decision_code") or ""),
    )


# application/usecases/share_resolver/decide.py
from application.usecases.share_resolver.flow_types import (
    CandidateBuildContext,
    CandidateDecisionState,
    candidate_build_context_from_payload,
    candidate_decision_state_from_payload,
)
```

如果 `decide.py` 里还有重复的 payload 正规化逻辑，删除本地副本，只保留 import 使用。

- [ ] **Step 4: 复跑 payload/state owner 回归**

Run: `python3 -m pytest -q tests/unit/test_share_resolver_hotspots_pr16.py tests/unit/test_decide_decision_rules_direct_submodules_pr178.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add application/usecases/share_resolver/decide.py application/usecases/share_resolver/flow_types.py tests/unit/test_share_resolver_hotspots_pr16.py
git commit -m "refactor: keep share resolver payload state in flow types"
```

### Task 3: PR-A14 收薄 facade 暴露面并跑 property 回归

**Files:**
- Modify: `application/usecases/share_resolver/decide.py`
- Modify: `application/usecases/share_resolver/decision_rules.py`
- Modify: `tests/property/test_pre_resolve_properties.py`

- [ ] **Step 1: 写失败测试，锁定 `decide_best_candidate(...)` 仍然只是 thin facade**

```python
from pathlib import Path


def test_decide_best_candidate_impl_is_only_delegate() -> None:
    text = Path("application/usecases/share_resolver/decide.py").read_text(encoding="utf-8")
    assert "return await _decision_rules_module().decide_best_candidate(" in text
```

- [ ] **Step 2: 跑定向测试确认现有 facade 仍可能夹带本地逻辑**

Run: `python3 -m pytest -q tests/unit/test_decide_decision_rules_direct_submodules_pr178.py tests/property/test_pre_resolve_properties.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```python
async def _decide_best_candidate_impl(
    *,
    cands_all: List[Dict[str, Any]],
    q_title: str,
    q_year: Optional[int],
    used_title: str,
    used_year: Optional[int],
    used_mt: str,
    used_season: Optional[int],
    force_mt: Optional[str],
    has_main_hint: bool,
    selected_hints_count: int,
    cands_show_count: Optional[int] = None,
    evidence_level: int = 2,
    evidence_level_desc: Optional[str] = None,
    standard_rate: float = 0.0,
    episode_set: Optional[List[int]] = None,
    episode_best_files: Optional[List[Dict[str, Any]]] = None,
    episode_dup_count: int = 0,
    count_mismatch: bool = False,
) -> Dict[str, Any]:
    return await _decision_rules_module().decide_best_candidate(
        cands_all=cands_all,
        q_title=q_title,
        q_year=q_year,
        used_title=used_title,
        used_year=used_year,
        used_mt=used_mt,
        used_season=used_season,
        force_mt=force_mt,
        has_main_hint=has_main_hint,
        selected_hints_count=selected_hints_count,
        cands_show_count=cands_show_count,
        evidence_level=evidence_level,
        evidence_level_desc=evidence_level_desc,
        standard_rate=standard_rate,
        episode_set=episode_set,
        episode_best_files=episode_best_files,
        episode_dup_count=episode_dup_count,
        count_mismatch=count_mismatch,
    )


async def decide_best_candidate(
    *,
    cands_all: List[Dict[str, Any]],
    q_title: str,
    q_year: Optional[int],
    used_title: str,
    used_year: Optional[int],
    used_mt: str,
    used_season: Optional[int],
    force_mt: Optional[str],
    has_main_hint: bool,
    selected_hints_count: int,
    cands_show_count: Optional[int] = None,
    evidence_level: int = 2,
    evidence_level_desc: Optional[str] = None,
    standard_rate: float = 0.0,
    episode_set: Optional[List[int]] = None,
    episode_best_files: Optional[List[Dict[str, Any]]] = None,
    episode_dup_count: int = 0,
    count_mismatch: bool = False,
) -> Dict[str, Any]:
    return await _decide_best_candidate_impl(
        cands_all=cands_all,
        q_title=q_title,
        q_year=q_year,
        used_title=used_title,
        used_year=used_year,
        used_mt=used_mt,
        used_season=used_season,
        force_mt=force_mt,
        has_main_hint=has_main_hint,
        selected_hints_count=selected_hints_count,
        cands_show_count=cands_show_count,
        evidence_level=evidence_level,
        evidence_level_desc=evidence_level_desc,
        standard_rate=standard_rate,
        episode_set=episode_set,
        episode_best_files=episode_best_files,
        episode_dup_count=episode_dup_count,
        count_mismatch=count_mismatch,
    )
```

把 `decide.py` 留成 monkeypatch / compat facade，不再接受新增 rule owner。

- [ ] **Step 4: 复跑 share resolver 全链回归**

Run: `python3 -m pytest -q tests/unit/test_decide_decision_rules_direct_submodules_pr178.py tests/unit/test_share_resolver_hotspots_pr16.py tests/property/test_pre_resolve_properties.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add application/usecases/share_resolver/decide.py application/usecases/share_resolver/decision_rules.py tests/property/test_pre_resolve_properties.py
git commit -m "refactor: thin share resolver decide facade"
```

### Task 4: PR-A14 同步 compat owner 收口台账

**Files:**
- Modify: `findings.md`
- Modify: `progress.md`

- [ ] **Step 1: 写失败检查，锁定 `PR-A14` 必须被写入交付记录**

```python
from pathlib import Path


def test_progress_mentions_pr_a14_owner_cutover() -> None:
    progress = Path("progress.md").read_text(encoding="utf-8")
    findings = Path("findings.md").read_text(encoding="utf-8")
    assert "PR-A14" in progress and "thin delegate" in progress
    assert "PR-A14" in findings and "decide.py" in findings
```

- [ ] **Step 2: 跑检查确认当前台账缺失**

Run: `python3 - <<'PY'\nfrom pathlib import Path\nprogress = Path('progress.md').read_text(encoding='utf-8')\nfindings = Path('findings.md').read_text(encoding='utf-8')\nassert 'PR-A14' in progress and 'thin delegate' in progress\nassert 'PR-A14' in findings and 'decide.py' in findings\nPY`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

```markdown
## findings.md
- `PR-A14`: share resolver 的 compat facade owner 已进一步收口，`decide.py` 只保留 thin delegate / monkeypatch 面

## progress.md
- `PR-A14`: `decision_rules.py` 与 `flow_types.py` 继续作为 canonical owner，`decide.py` 只保留 thin delegate / monkeypatch 面，不再承接新增规则实现
```

- [ ] **Step 4: 复跑台账检查**

Run: `python3 - <<'PY'\nfrom pathlib import Path\nprogress = Path('progress.md').read_text(encoding='utf-8')\nfindings = Path('findings.md').read_text(encoding='utf-8')\nassert 'PR-A14' in progress and 'thin delegate' in progress\nassert 'PR-A14' in findings and 'decide.py' in findings\nPY`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add findings.md progress.md
git commit -m "docs: record share resolver compat owner cutover"
```

## Review Loop

- Reviewer prompt: `/Users/dala/.codex/superpowers/skills/writing-plans/plan-document-reviewer-prompt.md`
- Spec: `/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-04-02-solution-a-refactor-spec.md`
- Iteration 1 (`2026-04-03`): Issues Found，旧版只有一个“大而全”的 compat owner cleanup task。
- Iteration 2 (`2026-04-03`): Issues Found，缺 `findings.md / progress.md` 的 compat 台账同步步骤。
- Iteration 3 (`2026-04-03`): Approved，share-resolver docs-sync blocker 已修复，active plan set reviewer 已确认无阻塞性问题。
- Iteration 4 (`2026-04-03`): Approved，统一补齐 Python 3.12 dev 环境前置与 buildability 约束后，active plan set reviewer 已确认无新的阻塞性问题。

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-04-02-solution-a-share-resolver.md`. Two execution options:

1. Subagent-Driven (recommended) - Use @superpowers:subagent-driven-development。
2. Inline Execution - Use @superpowers:executing-plans。

Current status: reviewer approved；可以直接向人类提供两种执行选项。

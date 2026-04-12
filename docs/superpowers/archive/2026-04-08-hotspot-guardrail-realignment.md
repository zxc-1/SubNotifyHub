# Hotspot Guardrail Realignment Implementation Plan

> 归档说明（2026-04-12）：本文档作为 `2026-04-08` 热点护栏对齐实施计划的历史快照入库归档，保留用于追溯当时的治理范围、步骤设计与验证口径。
> 对应结果已通过 `PR #31` 合并进主线；正文中的任务复选框与过程性表述保持原始状态，不回填为“当前全部已完成”。
> 当前已生效的门禁、contract 与 truth source 仍以仓库现行 `CI / pre-commit / docs / tests` 配置为准。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把当前 strict hotspot 护栏从历史热点名单收敛到已经确认的真实热区，并把这次收敛同步落到 `CI / pre-commit / 文档 / contract` 四个表面。

**Architecture:** 这份计划只处理“热点护栏对齐”这一条写集，不碰 `TG 入口 owner`、`运行交付默认姿势`、`ci-full tests-only 分类修复` 等其它独立治理域。做法是先写 contract 锁住新增真实热区路径，再分别同步 PR Gate、pre-commit 和文档 truth source，最后用显式 `--paths` 护栏命令与 contract 测试确认新 bundle 已可执行。

**Tech Stack:** Python 3.12, pytest, FastAPI repo-local guardrails, GitHub Actions YAML, pre-commit, Markdown docs

---

## Scope Check

这份 plan 只实现 `热点治理总控 spec` 里的 `Phase A / hotspot truth source 对齐`，明确不包含：

- `ci-full.yml` 的 tests-only 分类修复
- `pyright / mypy` 真相源统一
- `contract marker` 语义统一
- `split 部署 / probes / 资源模板`
- `TG 分享入口 / Crawler / Parser / Share Resolver` 的 owner 收口

这些内容必须留给后续独立 spec/plan，不能和本计划混写。

## File Map

- Modify: `.github/workflows/ci.yml`
  - PR Gate 的 active strict hotspot bundle；这里是线上门禁真相源之一。
- Modify: `.pre-commit-config.yaml`
  - 本地 strict hotspot hook 的 regex 和 `args` 清单；必须与 CI 同步。
- Modify: `docs/CI_LAYERED_STRATEGY.md`
  - 人类可读的当前 strict hotspot bundle 说明与维护约定。
- Modify: `docs/GOVERNANCE_LEDGER.md`
  - 当前 active merge gate、strict hotspot bundle 和治理职责边界台账。
- Modify: `tests/contract/test_governance_guardrails_contract.py`
  - 锁定 strict hotspot bundle 在 `CI / pre-commit / docs` 三处同步的 contract。
- Verify only: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
  - 它继续锁旧的 phase2 路径子集；本计划不改变其职责，只确认没有被破坏。

## Target Paths To Add

本计划要把以下真实热区纳入 active strict hotspot bundle：

```python
REAL_HEAT_HOTSPOTS = [
    "tg_bot/features/share/callbacks.py",
    "tg_bot/common/parser_share.py",
    "core/logging/logging_setup.py",
    "services/dedup/factory.py",
]
```

这些路径已经在热点总控 spec 中被明确标记为真实复杂度中心，但当前还没有完全进入 active strict hotspot bundle。

注意：其中 `tg_bot/features/share/callbacks.py`、`core/logging/logging_setup.py` 已经在 `docs/GOVERNANCE_LEDGER.md` 的其它 owner/write-set 段落里出现过，所以 contract 不能只做“全文包含路径”断言；必须把文档断言锚定到 `strict hotspot bundle` 对应章节，否则会出现假绿。

### Task 1: 锁定新增真实热区 contract

**Files:**
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Verify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`

- [ ] **Step 1: 写失败 contract，要求新增真实热区必须出现在所有护栏表面的 strict hotspot 上下文里**

在 `tests/contract/test_governance_guardrails_contract.py` 中补一组常量、Markdown section helper 和断言，要求以下路径必须同时出现在：
- `.github/workflows/ci.yml`
- `.pre-commit-config.yaml`
- `docs/CI_LAYERED_STRATEGY.md` 的 `## 三期对齐锁门` 章节
- `docs/GOVERNANCE_LEDGER.md` 的 `## strict hotspot bundle` 章节

示例断言骨架：

```python
REAL_HEAT_HOTSPOTS = [
    "tg_bot/features/share/callbacks.py",
    "tg_bot/common/parser_share.py",
    "core/logging/logging_setup.py",
    "services/dedup/factory.py",
]

def _markdown_section(content: str, heading: str) -> str:
    anchor = content.index(heading)
    tail = content[anchor:]
    next_heading = tail.find("\n## ", len(heading))
    return tail if next_heading == -1 else tail[:next_heading]

def test_real_heat_hotspots_are_synced_across_guardrail_surfaces() -> None:
    ci_doc_section = _markdown_section(_read(CI_DOC), "## 三期对齐锁门")
    ledger_section = _markdown_section(_read(GOVERNANCE_LEDGER), "## strict hotspot bundle")
    sources = {
        ".github/workflows/ci.yml": _read(CI_WORKFLOW),
        ".pre-commit-config.yaml": _read(PRECOMMIT),
        "docs/CI_LAYERED_STRATEGY.md#三期对齐锁门": ci_doc_section,
        "docs/GOVERNANCE_LEDGER.md#strict hotspot bundle": ledger_section,
    }
    for label, content in sources.items():
        missing = [path for path in REAL_HEAT_HOTSPOTS if path not in content]
        assert not missing, f"{label} 缺少真实热区热点路径: {missing}"
```

不要偷懒直接对整份 Markdown 做全文搜索；`docs/GOVERNANCE_LEDGER.md` 里已有其它章节提到 `callbacks.py` 和 `logging_setup.py`，那样会把“bundle 没同步”误判成通过。

- [ ] **Step 2: 运行 contract，确认当前确实失败**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_governance_guardrails_contract.py::test_real_heat_hotspots_are_synced_across_guardrail_surfaces
```

Expected:
- FAIL
- 报错至少指出 `.github/workflows/ci.yml` 或 `.pre-commit-config.yaml` 或文档里缺少新增路径

- [ ] **Step 3: 只做最小实现，让 contract 能表达真实需求**

如果失败信息不够明确，收紧断言消息，但不要在这一步修改 CI / docs / pre-commit。

- [ ] **Step 4: 重跑失败 contract，确保红灯仍然稳定且可读**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_governance_guardrails_contract.py::test_real_heat_hotspots_are_synced_across_guardrail_surfaces
```

Expected:
- FAIL
- 报错能明确告诉实现者：哪一处表面缺了哪一个路径

- [ ] **Step 5: 提交 contract 红灯准备**

```bash
git add tests/contract/test_governance_guardrails_contract.py
git commit -m "test(governance): 锁定真实热区热点护栏合同"
```

### Task 2: 同步 PR Gate 与 pre-commit 的 active strict hotspot bundle

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `.pre-commit-config.yaml`

- [ ] **Step 1: 修改 PR Gate 的 strict hotspot bundle**

在 `.github/workflows/ci.yml` 的 `Modularity guardrail (strict hotspots)` step 中，把以下路径追加到 `--paths` 列表：

```text
tg_bot/features/share/callbacks.py
tg_bot/common/parser_share.py
core/logging/logging_setup.py
services/dedup/factory.py
```

- [ ] **Step 2: 修改 pre-commit strict hotspot hook 的 regex 与 args**

在 `.pre-commit-config.yaml` 的 `check-modularity-strict-hotspots` hook 里：
- 把上述四个路径补到 `files:` regex
- 把同样四个路径补到 `args:`

确保 regex 和 args 同时更新，不允许只改一边。

- [ ] **Step 3: 重跑 Task 1 的失败 contract，确认 CI / pre-commit 部分已满足**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_governance_guardrails_contract.py::test_real_heat_hotspots_are_synced_across_guardrail_surfaces
```

Expected:
- 仍可能 FAIL
- 但缺失项只应剩文档面，不应再是 `.github/workflows/ci.yml` 或 `.pre-commit-config.yaml`

- [ ] **Step 4: 显式跑新 bundle 的 modularity 护栏**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths \
  tg_bot/features/share/callbacks.py \
  tg_bot/common/parser_share.py \
  core/logging/logging_setup.py \
  services/dedup/factory.py
```

Expected:
- Exit code 0
- 不出现 file-too-large / function-too-large / complexity 报错

- [ ] **Step 5: 提交门禁配置同步**

```bash
git add .github/workflows/ci.yml .pre-commit-config.yaml
git commit -m "ci(governance): 同步真实热区严格热点护栏"
```

### Task 3: 同步治理文档 truth source

**Files:**
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`

- [ ] **Step 1: 更新 CI 策略文档中的 strict hotspot bundle**

在 `docs/CI_LAYERED_STRATEGY.md` 的 active strict hotspot bundle 说明里，补入这四个新增真实热区路径，并保持“维护约定”表述不变：
- 这是 active bundle
- docs / CI / pre-commit / contract 必须同步
- 新路径进入 bundle 的条件仍然是高频修改 + 高回归风险 + 复杂度失控

- [ ] **Step 2: 更新治理台账中的 strict hotspot 现行口径**

在 `docs/GOVERNANCE_LEDGER.md`：
- 把四个新增真实热区补到 `strict hotspot bundle`
- 保留 “热点簇顺序 != strict hotspot bundle 职责” 这条规则
- 不要顺手改 phase、例外审批或其它治理域说明

- [ ] **Step 3: 重跑 contract，确认四个表面全部同步**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_governance_guardrails_contract.py::test_real_heat_hotspots_are_synced_across_guardrail_surfaces \
  tests/contract/test_hotspot_guardrails_phase2_contract.py
```

Expected:
- PASS
- phase2 子集 contract 继续通过，没有被新增路径破坏

- [ ] **Step 4: 跑现有治理 contract 套件做回归**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py
```

Expected:
- PASS
- 不出现 strict hotspot / broad-exception truth source 回归

- [ ] **Step 5: 提交文档 truth source 同步**

```bash
git add docs/CI_LAYERED_STRATEGY.md docs/GOVERNANCE_LEDGER.md
git commit -m "docs(governance): 同步真实热区热点台账"
```

### Task 4: 做收尾验证并记录执行边界

**Files:**
- Verify only: `.github/workflows/ci.yml`
- Verify only: `.pre-commit-config.yaml`
- Verify only: `docs/CI_LAYERED_STRATEGY.md`
- Verify only: `docs/GOVERNANCE_LEDGER.md`
- Verify only: `tests/contract/test_governance_guardrails_contract.py`
- Verify only: `tests/contract/test_hotspot_guardrails_phase2_contract.py`

- [ ] **Step 1: 跑本计划范围内的完整验证命令**

Run:

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q \
  tests/contract/test_governance_guardrails_contract.py \
  tests/contract/test_hotspot_guardrails_phase2_contract.py \
  tests/contract/test_no_broad_exception_outside_boundaries.py
```

Run:

```bash
PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths \
  tg_bot/features/share/callbacks.py \
  tg_bot/common/parser_share.py \
  core/logging/logging_setup.py \
  services/dedup/factory.py
```

Run:

```bash
PYTHONPATH=. .venv/bin/python -m tools.check_layering --baseline tools/baselines/check_layering.txt
```

Expected:
- 全部 PASS

- [ ] **Step 2: 做 diff sanity 检查**

Run:

```bash
git diff --check -- \
  .github/workflows/ci.yml \
  .pre-commit-config.yaml \
  docs/CI_LAYERED_STRATEGY.md \
  docs/GOVERNANCE_LEDGER.md \
  tests/contract/test_governance_guardrails_contract.py
```

Expected:
- 无 whitespace / conflict marker / malformed hunk 报错

- [ ] **Step 3: 记录本计划明确没有处理的内容**

在提交说明或 handoff 备注里明确写出：
- 没修 `ci-full.yml` 的 tests-only 分类 bug
- 没统一 `pyright / mypy`
- 没改 split 部署、探针、资源模板
- 没动 `TG 分享入口 / Parser / Share Resolver / Dedup Factory / Logging` 的业务 owner

- [ ] **Step 4: 提交收尾验证结果**

```bash
git add .github/workflows/ci.yml .pre-commit-config.yaml docs/CI_LAYERED_STRATEGY.md docs/GOVERNANCE_LEDGER.md tests/contract/test_governance_guardrails_contract.py
git commit -m "chore(governance): 完成真实热区热点护栏对齐"
```

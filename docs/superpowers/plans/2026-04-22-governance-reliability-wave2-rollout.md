# Governance Reliability Wave 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不和现有“兼容代理 / 动态边界收口”主线抢写集的前提下，完成 `guardrail 真相源收口`、`真实 integration tests 扩容`、`异常语义三分法落地`、`TMDB autopick 热点函数治理` 与 `局部类型严格度提升` 这 5 条治理/可靠性主线。

**Architecture:** 这不是新的“大一统重构计划”，而是一份并行治理编排方案。整体按 `P0 基础设施先行 -> P0 行为验证补强 -> P0 异常语义落地 -> P1 热点函数治理 -> P1 局部类型收紧` 的顺序推进，其中 `guardrail manifest` 是其它几条线的基础前置；`integration tests` 与 `异常语义` 可以在 manifest 稳定后并行；`autopick` 与 `pyright strict targets` 只在前面两条线稳定后进入。

**Tech Stack:** Python 3.12、pytest、GitHub Actions、pre-commit、Pyright、repo-local governance docs/contracts

---

## 2026-04-26 核查状态

- 状态：`partial`
- 已落实：`guardrail manifest`、runtime policy registry、5 条 integration lane、异常语义字段和 `wave2` 门禁已由后续已跟踪 rollout 与主线提交吸收落地。
- 未落实：本稿原设想的 `pyrightconfig.strict-targets.json` 与 `tests/contract/test_typecheck_targets_contract.py` 没有按本文路线产出；类型治理实际改走 `tools/typecheck_targets.py` 与 `tests/contract/test_typecheck_rollout_contract.py`。
- 关键证据：`tools/guardrail_manifest.py`、`tools/runtime_policy_targets.py`、`tests/contract/test_runtime_reliability_rollout_contract.py`、`core/exceptions/policy.py`、`tests/contract/test_typecheck_rollout_contract.py`
- 处理意见：保留为历史草稿；后续以 `2026-04-23-wave2-*` 与 `2026-04-25-wave2-governance-hardening-finish.md` 为准。

## Scope

- 本计划覆盖 5 条 workstream：
  - `WS1`：guardrail 真相源收口
  - `WS2`：真实 integration tests 扩容
  - `WS3`：异常语义三分法与日志口径统一
  - `WS4`：`domain/tmdb_match/autopick.py` 热点函数治理
  - `WS5`：`share_resolver / tg_bot/app / integrations` 局部类型严格度提升
- 本计划明确不包含：
  - 当前已由其他人推进的“兼容代理 / 动态边界收口”主线
  - 跨仓拆分、微服务拆分、数据库 schema 大改
  - 全仓一次性提升类型严格度
  - 全仓 broad catch 一次性清零

## Working Rules

- 任何 task 都必须遵守“小写集、先红后绿、定向验证、频繁提交”的节奏。
- `docs/GOVERNANCE_LEDGER.md` 视为全局共享写集，不允许多个 implementer 同时修改。
- 只要涉及 `.github/workflows/*`、`.pre-commit-config.yaml`、`tools/*guardrail*`、`tests/contract/*`，都必须把验证口径写进提交说明。
- 本计划所有新增规则都必须以“机器真相源优先，文档解释其次”为原则，不再接受把同一份规则复制到 4-5 个位置维护。

## Wave Plan

| Wave | Workstream | 是否可并行 | 说明 |
| --- | --- | --- | --- |
| Wave 0 | WS1 / Task 1 | 否 | 先落 `guardrail manifest` 基础结构 |
| Wave 1 | WS1 / Task 2-3 | 否 | CI / pre-commit / contract 改为消费 manifest |
| Wave 2 | WS2 + WS3 | 可并行 | integration 扩容与异常语义落地写集基本分离 |
| Wave 3 | WS4 | 否 | `autopick` 规则拆分，单独推进 |
| Wave 4 | WS5 | 半并行 | 先 nightly/non-blocking，再决定是否升为 PR gate |

## File Map

### WS1: Guardrail 真相源收口

- Create: `tools/guardrail_manifest.py`
- Create: `tests/contract/test_guardrail_manifest_contract.py`
- Modify: `tools/guardrail_targets.py`
- Modify: `.github/workflows/ci.yml`
- Modify: `.pre-commit-config.yaml`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Modify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`

### WS2: 真实 integration tests 扩容

- Modify: `tests/integration/test_tg_share_entry_flow.py`
- Create: `tests/integration/test_plugin_bootstrap_flow.py`
- Create: `tests/integration/test_crawler_service_loop_flow.py`
- Create: `tests/integration/test_notifier_worker_runtime_flow.py`
- Create: `tests/integration/test_forward_bridge_subscription_flow.py`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `.github/workflows/ci-nightly.yml`

### WS3: 异常语义三分法与日志口径统一

- Create: `core/exceptions/policy.py`
- Create: `tests/unit/test_exception_policy_registry.py`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Modify: `bootstrap/http_errors.py`
- Modify: `core/http/exception_handler.py`
- Modify: `core/exceptions/db_handler.py`
- Modify: `tools/scan_swallowed_exceptions.py`
- Modify: `tests/contract/test_exception_policy_rollout_contract.py`
- Modify: `tests/contract/test_exception_runtime_policy_contract.py`
- Modify: `tests/unit/tools/test_scan_swallowed_exceptions.py`

### WS4: TMDB autopick 热点函数治理

- Create: `domain/tmdb_match/autopick_rules.py`
- Create: `tests/unit/test_tmdb_autopick_rule_matrix.py`
- Create: `tools/hotspot_scorecard.py`
- Modify: `domain/tmdb_match/autopick.py`
- Modify: `tests/unit/test_tmdb_autopick_structure_pr304.py`
- Modify: `tests/unit/test_tmdb_autopick_year_guard.py`
- Modify: `tests/property/test_autopick_properties.py`

### WS5: 局部类型严格度提升

- Create: `pyrightconfig.strict-targets.json`
- Create: `tests/contract/test_typecheck_targets_contract.py`
- Modify: `package.json`
- Modify: `.github/workflows/ci-nightly.yml`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `pyrightconfig.json`

## Workstream 1: Guardrail 真相源收口

### Task 1: 建立统一 `guardrail manifest`，替代散落常量与文档复制

**Files:**
- Create: `tools/guardrail_manifest.py`
- Create: `tests/contract/test_guardrail_manifest_contract.py`
- Modify: `tools/guardrail_targets.py`
- Test: `tests/contract/test_guardrail_manifest_contract.py`

- [ ] **Step 1: 先写红测，锁定 manifest 的最小机器真相结构**

```python
from tools.guardrail_manifest import MANIFEST


def test_manifest_exposes_shared_guardrail_truth_sources() -> None:
    assert "strict_hotspot_paths" in MANIFEST
    assert "contract_guardrail_tests" in MANIFEST
    assert "truth_source_surfaces" in MANIFEST
```

- [ ] **Step 2: 跑红测确认 manifest 还不存在**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_guardrail_manifest_contract.py`
Expected: FAIL，失败点集中在 `tools.guardrail_manifest` 不存在或缺少关键字段。

- [ ] **Step 3: 写最小实现，建立 stdlib-only manifest 模块**

```python
MANIFEST = {
    "strict_hotspot_paths": (...),
    "contract_guardrail_tests": (...),
    "truth_source_surfaces": {...},
    "doc_markers": {...},
}
```

要求：
- 只用 Python stdlib，保证 GitHub Actions `changes` job 在未安装依赖前也能运行。
- `tools/guardrail_targets.py` 改为从 manifest 读 `strict_hotspot_paths`，不再自持第二份 registry。

- [ ] **Step 4: 复跑 contract**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_guardrail_manifest_contract.py tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tools/guardrail_manifest.py tools/guardrail_targets.py tests/contract/test_guardrail_manifest_contract.py tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py
git commit -m "refactor(guardrail): 收口共享真相源清单"
```

### Task 2: 让 CI changed-file detect 改为消费 manifest，而不是内嵌大段 shell 规则

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `tools/guardrail_manifest.py`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Test: `tests/contract/test_governance_guardrails_contract.py`

- [ ] **Step 1: 先写红测，锁 `ci.yml` 必须调用 manifest CLI**

```python
def test_ci_detect_step_uses_guardrail_manifest_cli() -> None:
    content = CI_WORKFLOW.read_text(encoding="utf-8")
    assert "python -m tools.guardrail_manifest ci-classify" in content
```

- [ ] **Step 2: 跑红测确认当前 workflow 仍内嵌大段分类逻辑**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_governance_guardrails_contract.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现，为 manifest 增加 `ci-classify` CLI**

```python
python -m tools.guardrail_manifest ci-classify --base <sha> --head <sha>
```

输出格式：
- `docs_only=true|false`
- `python_code=true|false`
- `guardrail_truth_sources=true|false`
- 其它 surface flag

workflow 改造要求：
- `changes` job 只保留 checkout + 调用 manifest CLI + 写 `$GITHUB_OUTPUT`
- 不再在 YAML 里手搓大段 marker 匹配逻辑

- [ ] **Step 4: 复跑 contract**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add .github/workflows/ci.yml tools/guardrail_manifest.py tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py
git commit -m "refactor(ci): 让 guardrail 分类消费 manifest"
```

### Task 3: pre-commit、contract、docs 全部改成“引用 manifest + 解释原因”，不再复制清单

**Files:**
- Modify: `.pre-commit-config.yaml`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Modify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`

- [ ] **Step 1: 先写红测，锁文档必须声明 manifest 为机器真相源**

```python
def test_docs_point_to_guardrail_manifest_as_machine_truth() -> None:
    assert "tools/guardrail_manifest.py" in CI_DOC.read_text(encoding="utf-8")
    assert "tools/guardrail_manifest.py" in GOVERNANCE_LEDGER.read_text(encoding="utf-8")
```

- [ ] **Step 2: 跑红测确认文档仍主要靠复制规则列表维持同步**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现，文档改成“说明原则 + 指向 manifest”**

要求：
- `.pre-commit-config.yaml` 中 strict hotspot hook 继续调用 `tools.guardrail_targets` 或 manifest CLI，但热点清单只保留在 manifest。
- `docs/CI_LAYERED_STRATEGY.md` 和 `docs/GOVERNANCE_LEDGER.md` 只保留：
  - 为什么需要这些 guardrail
  - 哪些 surface 属于真相源
  - 机器真相源位置
- 不再在两份文档里重复抄完整热点列表与 contract 列表。

- [ ] **Step 4: 复跑 contract**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_guardrail_manifest_contract.py tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add .pre-commit-config.yaml docs/CI_LAYERED_STRATEGY.md docs/GOVERNANCE_LEDGER.md tests/contract/test_guardrail_manifest_contract.py tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py
git commit -m "docs(guardrail): 收口真相源说明口径"
```

## Workstream 2: 真实 integration tests 扩容

### Task 4: 先补 TG 分享入口链和 plugin bootstrap 的真实联动用例

**Files:**
- Modify: `tests/integration/test_tg_share_entry_flow.py`
- Create: `tests/integration/test_plugin_bootstrap_flow.py`
- Test: `tests/integration/test_tg_share_entry_flow.py`
- Test: `tests/integration/test_plugin_bootstrap_flow.py`

- [ ] **Step 1: 先写红测，锁分享入口链从 router/workflow 到 fallback 的完整路径**

```python
@pytest.mark.asyncio
async def test_share_entry_flow_preserves_trace_and_final_channel(...):
    ...
```

同时新增 plugin bootstrap integration：

```python
def test_create_app_loads_required_plugin_router_and_marks_optional_plugin_optional():
    ...
```

- [ ] **Step 2: 跑红测确认现有 integration 面不覆盖 bootstrap 与完整 share route**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_tg_share_entry_flow.py tests/integration/test_plugin_bootstrap_flow.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现，只补测试夹具与必要 seam**

要求：
- 生产代码只允许增加测试 seam，不允许顺手改业务逻辑。
- `test_plugin_bootstrap_flow.py` 直接覆盖 `bootstrap.bootstrap_app_factory.create_app()` 的 required/optional plugin path。

- [ ] **Step 4: 复跑 integration**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_tg_share_entry_flow.py tests/integration/test_plugin_bootstrap_flow.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/integration/test_tg_share_entry_flow.py tests/integration/test_plugin_bootstrap_flow.py
git commit -m "test(integration): 补强分享入口与插件装配链路"
```

### Task 5: 补 crawler 主循环与 notifier worker 的真实联动测试

**Files:**
- Create: `tests/integration/test_crawler_service_loop_flow.py`
- Create: `tests/integration/test_notifier_worker_runtime_flow.py`
- Modify: `tests/unit/test_notifier_worker_owner_boundary.py`
- Test: `tests/integration/test_crawler_service_loop_flow.py`
- Test: `tests/integration/test_notifier_worker_runtime_flow.py`

- [ ] **Step 1: 先写红测，锁 main loop / worker runtime 的最小 happy path 与失败语义**

```python
@pytest.mark.asyncio
async def test_crawler_service_loop_runs_discover_then_sleep(...):
    ...

@pytest.mark.asyncio
async def test_notifier_worker_runtime_handles_retry_and_deadletter_boundary(...):
    ...
```

- [ ] **Step 2: 跑红测确认这两条链路当前主要靠 unit test 支撑**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_crawler_service_loop_flow.py tests/integration/test_notifier_worker_runtime_flow.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现，仅补 test doubles / fixture seam**

要求：
- 不在这条 task 里顺手收 notifier 主代码结构债。
- `notifier/worker.py` 的 owner boundary 仍以现有 unit test 为准，integration 只锁 runtime 协作行为。

- [ ] **Step 4: 复跑 integration**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_crawler_service_loop_flow.py tests/integration/test_notifier_worker_runtime_flow.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/integration/test_crawler_service_loop_flow.py tests/integration/test_notifier_worker_runtime_flow.py tests/unit/test_notifier_worker_owner_boundary.py
git commit -m "test(integration): 补强 crawler 与 notifier runtime 链路"
```

### Task 6: 补 forward bridge 联动测试，并把 integration suite 接进 main/nightly 路由

**Files:**
- Create: `tests/integration/test_forward_bridge_subscription_flow.py`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `.github/workflows/ci-nightly.yml`
- Test: `tests/integration/test_forward_bridge_subscription_flow.py`

- [ ] **Step 1: 先写红测，锁 forward bridge 订阅查询/刷新/通知边界**

```python
@pytest.mark.asyncio
async def test_forward_bridge_subscription_flow_preserves_auth_and_refresh_boundary(...):
    ...
```

- [ ] **Step 2: 跑红测确认当前 integration 面还没锁住这条桥接路径**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_forward_bridge_subscription_flow.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现，并把新增 integration 文件纳入 CI 路由**

要求：
- `ci-full.yml` 的 integration target 路由仍保持 changed-file detect，不要粗暴回退到全量 integration。
- `ci-nightly.yml` 保持全量 integration 覆盖。

- [ ] **Step 4: 复跑 integration + workflow contract**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_forward_bridge_subscription_flow.py tests/contract/test_governance_guardrails_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/integration/test_forward_bridge_subscription_flow.py .github/workflows/ci-full.yml .github/workflows/ci-nightly.yml
git commit -m "test(integration): 接入 forward bridge 关键链路"
```

## Workstream 3: 异常语义三分法与日志口径统一

### Task 7: 先把三分法做成机器可用的 policy registry，而不是只写在文档里

**Files:**
- Create: `core/exceptions/policy.py`
- Create: `tests/unit/test_exception_policy_registry.py`
- Modify: `docs/EXCEPTION_HANDLING.md`
- Modify: `tests/contract/test_exception_policy_rollout_contract.py`

- [ ] **Step 1: 先写红测，锁 policy registry 的 3 档策略与路径映射**

```python
from core.exceptions.policy import ExceptionPolicy, POLICY_REGISTRY


def test_policy_registry_contains_three_tiers() -> None:
    assert ExceptionPolicy.FAIL_FAST.value == "fail-fast"
    assert ExceptionPolicy.DEGRADE_WITH_LOG.value == "degrade-with-log"
    assert ExceptionPolicy.BEST_EFFORT.value == "best-effort"
```

- [ ] **Step 2: 跑红测确认当前只有文档，没有机器 registry**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_exception_policy_registry.py tests/contract/test_exception_policy_rollout_contract.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现，建立 registry**

```python
class ExceptionPolicy(StrEnum):
    FAIL_FAST = "fail-fast"
    DEGRADE_WITH_LOG = "degrade-with-log"
    BEST_EFFORT = "best-effort"
```

要求：
- registry 里至少覆盖：启动链路、配置保存、认证、缓存、UI 辅助、parser 辅助路径。
- `docs/EXCEPTION_HANDLING.md` 改为“文档解释 + 指向 registry”，不再只靠 prose 锁规则。

- [ ] **Step 4: 复跑 unit + contract**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_exception_policy_registry.py tests/contract/test_exception_policy_rollout_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add core/exceptions/policy.py tests/unit/test_exception_policy_registry.py docs/EXCEPTION_HANDLING.md tests/contract/test_exception_policy_rollout_contract.py
git commit -m "feat(exception): 建立异常策略 registry"
```

### Task 8: 让 `bootstrap/http_errors.py`、HTTP/DB handler 统一消费 policy registry 和结构化日志字段

**Files:**
- Modify: `bootstrap/http_errors.py`
- Modify: `core/http/exception_handler.py`
- Modify: `core/exceptions/db_handler.py`
- Modify: `tests/contract/test_exception_runtime_policy_contract.py`
- Test: `tests/contract/test_exception_runtime_policy_contract.py`

- [ ] **Step 1: 先写红测，锁关键 handler 必须产出统一 policy / error_code / log_fields**

```python
def test_http_runtime_policy_exposes_policy_and_error_code(monkeypatch):
    ...
```

- [ ] **Step 2: 跑红测确认当前 handler 仍混用 message prose 与局部 warn_once key**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_exception_runtime_policy_contract.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现，统一结构化日志口径**

要求：
- 所有关键 handler 日志字段统一包含：
  - `error_code`
  - `policy`
  - `failure_stage`
  - `trace_id`（若适用）
- 不再在关键异常日志里复制大段“建议查看 traceback”模板文案。
- `warn_once` 只留在真正的 `best-effort` 辅助失败路径。

- [ ] **Step 4: 复跑 contract**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_exception_runtime_policy_contract.py tests/contract/test_exception_policy_rollout_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add bootstrap/http_errors.py core/http/exception_handler.py core/exceptions/db_handler.py tests/contract/test_exception_runtime_policy_contract.py tests/contract/test_exception_policy_rollout_contract.py
git commit -m "refactor(exception): 统一运行时策略与日志字段"
```

### Task 9: 升级静默异常扫描工具，让它按三分法分类，而不是只抓“吞异常”

**Files:**
- Modify: `tools/scan_swallowed_exceptions.py`
- Modify: `tests/unit/tools/test_scan_swallowed_exceptions.py`
- Modify: `docs/EXCEPTION_HANDLING.md`

- [ ] **Step 1: 先写红测，锁 scanner 至少区分 `blocking / degrade / best_effort`**

```python
def test_scan_swallowed_exceptions_classifies_policy_tiers() -> None:
    ...
```

- [ ] **Step 2: 跑红测确认当前 scanner 只会报 broad catch，不理解策略层级**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/tools/test_scan_swallowed_exceptions.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现，输出新增分类字段**

要求：
- 扫描器输出中新增 `policy_tier`
- 对 `bootstrap/`、`admin/routes_config.py`、`tg_bot/common/parser_share.py` 继续保留高优先级规则
- 不把所有 `except Exception` 一股脑都判成同样严重

- [ ] **Step 4: 复跑 unit**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/tools/test_scan_swallowed_exceptions.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tools/scan_swallowed_exceptions.py tests/unit/tools/test_scan_swallowed_exceptions.py docs/EXCEPTION_HANDLING.md
git commit -m "refactor(exception): 让异常扫描理解策略层级"
```

## Workstream 4: TMDB autopick 热点函数治理

### Task 10: 把 `_should_block_share_flow_candidate` 拆成规则条目 + 组合判定

**Files:**
- Create: `domain/tmdb_match/autopick_rules.py`
- Create: `tests/unit/test_tmdb_autopick_rule_matrix.py`
- Modify: `domain/tmdb_match/autopick.py`
- Modify: `tests/unit/test_tmdb_autopick_structure_pr304.py`
- Modify: `tests/unit/test_tmdb_autopick_year_guard.py`
- Modify: `tests/property/test_autopick_properties.py`

- [ ] **Step 1: 先写红测，锁 `autopick.py` 改为消费 rule list，而不是长串 if**

```python
def test_autopick_source_uses_rule_matrix_module() -> None:
    source = AUTOPICK_PATH.read_text(encoding="utf-8")
    assert "from .autopick_rules import BLOCK_RULES" in source
```

- [ ] **Step 2: 跑红测确认当前逻辑仍内联在 `_should_block_share_flow_candidate()`**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_autopick_structure_pr304.py tests/unit/test_tmdb_autopick_year_guard.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现，建立规则矩阵**

```python
@dataclass(frozen=True)
class BlockRule:
    name: str
    predicate: Callable[[ShareFlowSignals, QueryProfile], bool]
```

要求：
- `autopick.py` 只保留数据准备、规则求值、最终汇总。
- 规则命名必须显式，例如：
  - `count_mismatch_low_confidence`
  - `query_year_missing_candidate_year`
  - `collision_risky_low_confidence`
- 不能改变现有用户行为，property tests 必须继续过。

- [ ] **Step 4: 复跑 unit + property**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_autopick_structure_pr304.py tests/unit/test_tmdb_autopick_year_guard.py tests/unit/test_tmdb_autopick_rule_matrix.py tests/property/test_autopick_properties.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add domain/tmdb_match/autopick.py domain/tmdb_match/autopick_rules.py tests/unit/test_tmdb_autopick_structure_pr304.py tests/unit/test_tmdb_autopick_year_guard.py tests/unit/test_tmdb_autopick_rule_matrix.py tests/property/test_autopick_properties.py
git commit -m "refactor(tmdb): 拆分 autopick 阻断规则矩阵"
```

### Task 11: 顺手把类似“单函数承载整套策略”的热点做成 scorecard

**Files:**
- Create: `tools/hotspot_scorecard.py`
- Modify: `.github/workflows/ci-nightly.yml`
- Test: `tests/unit/test_tmdb_autopick_structure_pr304.py`

- [ ] **Step 1: 先写红测，锁 nightly 会产出热点报告**

```python
def test_hotspot_scorecard_reports_autopick_and_router_hotspots() -> None:
    ...
```

- [ ] **Step 2: 跑红测确认仓库还没有统一热点清单产物**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_autopick_structure_pr304.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

要求：
- scorecard 至少输出：
  - 文件路径
  - 文件行数
  - 最大函数行数
  - Ruff complexity（若可得）
  - broad catch 数量
- 首批热点至少包含：
  - `domain/tmdb_match/autopick.py`
  - `tg_bot/app/router.py`
  - `bootstrap/bootstrap_app_factory.py`
  - `notifier/worker.py`

- [ ] **Step 4: 复跑生成脚本与 nightly 配置检查**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.hotspot_scorecard`
Expected: 在 stdout 或 `artifacts/` 看到热点报告输出。

- [ ] **Step 5: 提交**

```bash
git add tools/hotspot_scorecard.py .github/workflows/ci-nightly.yml tests/unit/test_tmdb_autopick_structure_pr304.py
git commit -m "chore(hotspot): 增加夜间热点体检报告"
```

## Workstream 5: 局部类型严格度提升

### Task 12: 先建立 targeted strict config，不直接把全仓 Pyright 拉满

**Files:**
- Create: `pyrightconfig.strict-targets.json`
- Create: `tests/contract/test_typecheck_targets_contract.py`
- Modify: `package.json`
- Modify: `pyrightconfig.json`

- [ ] **Step 1: 先写红测，锁 strict targets 只覆盖 3 个目录**

```python
def test_typecheck_targets_are_limited_to_high_risk_paths() -> None:
    ...
```

- [ ] **Step 2: 跑红测确认 targeted strict config 还不存在**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_typecheck_targets_contract.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

要求：
- `pyrightconfig.strict-targets.json` 只包含：
  - `application/usecases/share_resolver`
  - `tg_bot/app`
  - `integrations`
- `package.json` 增加：
  - `typecheck`
  - `typecheck:strict-targets`
- 先把 `reportGeneralTypeIssues`、`reportOptional*`、`reportPossiblyUnboundVariable` 对 strict targets 提升为更严格级别。

- [ ] **Step 4: 复跑 contract + targeted pyright**

Run: `npm ci && npx pyright -p pyrightconfig.strict-targets.json`
Expected: 首轮可能 FAIL；如果失败，记录基线并缩到“先清当前最明显告警，再接 CI”。

- [ ] **Step 5: 提交**

```bash
git add pyrightconfig.json pyrightconfig.strict-targets.json package.json tests/contract/test_typecheck_targets_contract.py
git commit -m "build(typecheck): 建立局部严格检查配置"
```

### Task 13: 先把 targeted strict check 接入 nightly，再决定是否升到 PR gate

**Files:**
- Modify: `.github/workflows/ci-nightly.yml`
- Modify: `.github/workflows/ci-full.yml`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`

- [ ] **Step 1: 先写红测，锁 nightly 必须跑 strict targets**

```python
def test_nightly_runs_typecheck_strict_targets() -> None:
    ...
```

- [ ] **Step 2: 跑红测确认当前 workflow 只跑全仓 standard pyright**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_typecheck_targets_contract.py tests/contract/test_governance_guardrails_contract.py`
Expected: FAIL

- [ ] **Step 3: 写最小实现**

要求：
- `ci-nightly.yml` 新增 `npx pyright -p pyrightconfig.strict-targets.json`
- `ci-full.yml` 先不设 Required，只在 merge 后/手动场景观测
- 文档写清楚：
  - 当前是 non-blocking 还是 blocking
  - 升级为 PR gate 的准入条件

- [ ] **Step 4: 复跑 contract**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_typecheck_targets_contract.py tests/contract/test_governance_guardrails_contract.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add .github/workflows/ci-nightly.yml .github/workflows/ci-full.yml docs/CI_LAYERED_STRATEGY.md docs/GOVERNANCE_LEDGER.md tests/contract/test_typecheck_targets_contract.py
git commit -m "ci(typecheck): 接入局部严格检查波次"
```

## Final Verification Bundle

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_guardrail_manifest_contract.py tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/integration/test_tg_share_entry_flow.py tests/integration/test_plugin_bootstrap_flow.py tests/integration/test_crawler_service_loop_flow.py tests/integration/test_notifier_worker_runtime_flow.py tests/integration/test_forward_bridge_subscription_flow.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_exception_policy_rollout_contract.py tests/contract/test_exception_runtime_policy_contract.py tests/unit/test_exception_policy_registry.py tests/unit/tools/test_scan_swallowed_exceptions.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tmdb_autopick_structure_pr304.py tests/unit/test_tmdb_autopick_year_guard.py tests/unit/test_tmdb_autopick_rule_matrix.py tests/property/test_autopick_properties.py`
- `npm ci && npx pyright -p pyrightconfig.strict-targets.json`
- `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering --baseline tools/baselines/check_layering.txt`

## Rollout Risks

- `WS1` 最大风险是 CI changed-file detect 改坏后导致错误跳过或误跑；必须先靠 contract test 锁死行为，再动 workflow。
- `WS2` 最大风险是把 integration tests 写成“大型 unit test”；必须要求每个用例至少跨 2 个 owner module。
- `WS3` 最大风险是“换了一套更花的日志文案，但策略没变成机器规则”；所以必须先做 `policy.py`。
- `WS4` 最大风险是 autopick 行为回归；property tests 和年限 guard tests 不能省。
- `WS5` 最大风险是一下子把 strict targets 直接挂进 PR gate；必须先 nightly/non-blocking 观察。

## Review Notes

- 按 `writing-plans` 的理想流程，这份计划完成后应进入 reviewer loop。
- 当前线程没有单独的上游 spec 文件，这份计划直接以用户给定的 5 条治理要求为输入。
- 若后续需要继续严格对齐 superpowers 流程，建议下一步补一份配套 spec，再用 reviewer 子代理做一轮 plan review。

# Hotspot Governance Cloud115 Offline Entry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在遵守 `2026-04-08` hotspot master spec 的前提下，把 `Cloud115 / offline entry` 这条共享写集收口成一份可继续执行的正式 plan，固定完成离线提交回执 contract、router/type-hub offline 入口对齐，以及 offline path 下的 dispatcher 薄入口化。

**Architecture:** 本计划只覆盖 `Cloud115 离线提交 + offline entry` 这条共享写集，不碰 `TG 分享入口链` 的 share-path 主治理，也不碰 parser 主治理、share resolver、mediahelp 或其他横切热点。执行顺序固定为“先锁回执 contract，再收 router/type-hub offline 入口，最后清退 dispatcher 的 offline helper 残余”，并且必须晚于 [2026-04-12-hotspot-governance-tg-entry-chain-rollout.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-12-hotspot-governance-tg-entry-chain-rollout.md) 稳定后再启动。

**Tech Stack:** Python 3.12、pytest、Telegram bot routing modules、repo-local governance docs/ledger

---

## Scope

- 上位 spec：
  - `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
  - `docs/superpowers/specs/2026-04-06-hotspot-governance-next-wave-design.md`
  - `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- 本计划只处理一条共享写集：
  - `tg_bot/app/handlers_cloud115.py`
  - `tg_bot/features/type_hub/type_hub_usecase.py`
  - `tg_bot/app/router.py`
  - `tg_bot/app/dispatcher.py`
  - `tg_bot/app/dispatch_message.py`
- 本计划明确不包含：
  - `tg_bot/features/share/*`
  - `tg_bot/common/parser.py`
  - `tg_bot/common/parser_share.py`
  - `application/usecases/share_resolver/*`
  - `tg_bot/app/dispatch_callback.py`
  - `tg_bot/app/dispatch_audit.py`
  - `tg_bot/features/mediahelp/*`
  - 任何 `Dedup Factory / Logging` 横切治理

## Phase / Gate 前提

- 这是 `Phase C` 计划，不是 `Phase B / Parser gate` 计划。
- 只有在 `docs/GOVERNANCE_LEDGER.md` 中存在一条当前有效的 `phase-b-parser-gate-unlock` 记录时，才允许启动本计划；没有这条记录时，执行者必须先停回 parser 侧 plan。
- `phase-b-parser-gate-unlock` 的 `evidence link` 必须同时说明三类证据都已存在：
  - corpus 锁
  - parser contract 锁
  - parser 输出 shape 锁
- parser contract 锁必须指向一条真正的 parser contract 证据；若当前仓库还没有 dedicated parser contract test，则必须先由 parser 侧 plan 新增并跑通一条明确的 contract 用例，再回写到 `phase-b-parser-gate-unlock`。
- 本计划必须晚于 [2026-04-12-hotspot-governance-tg-entry-chain-rollout.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-04-12-hotspot-governance-tg-entry-chain-rollout.md) 的 `Task 1 ~ Task 3` 全部稳定后再启动，因为两份计划都共享 `router.py / dispatcher.py`。
- 这里的“已稳定”不是口头状态，而是必须满足以下两项：
  - `docs/GOVERNANCE_LEDGER.md` 中存在一条当前有效的 `plan-tg-entry-chain-phase-c` 记录
  - 该记录的 `evidence link` 已明确回填上一份 plan 的 `Task 1 ~ Task 3` 的 `Step 4` 验证全部通过，且当前分支已收口相关改动
- `task-7-cloud115-offline-submit` 与 `task-8-dispatcher-entry-thinning` 只可作为历史背景证据，不能代替 `phase-b-parser-gate-unlock` 或当前计划级审批。
- 真正开始执行前，先在 `docs/GOVERNANCE_LEDGER.md` 追加或刷新一条新的计划级审批记录，建议标题为 `plan-cloud115-offline-entry-phase-c`。
- `plan-cloud115-offline-entry-phase-c` 必填字段必须与当前 ledger 模板一一对齐：
  - `approval type`
  - `approved by`
  - `approval date`
  - `owner code write set`
  - `ancillary write set`
  - `stop condition / rollback trigger`
  - `evidence link`
- `owner code write set` 必须只包含本计划的共享写集代码文件；`ancillary write set` 只允许测试文件、`docs/GOVERNANCE_LEDGER.md` 和当前 plan 文档。

## Shared Write-Set 规则

- `Task 1 -> Task 2 -> Task 3` 是强制串行顺序。
- 任一 task 一旦触碰 `tg_bot/features/share/*`、`parser / share_resolver / mediahelp / dedup / logging` 主体，立即停止并退回 spec review。
- `handlers_cloud115.py` 只允许继续承担离线提交 owner 与回执 contract，不允许把新的入口编排吸回去。
- `router.py` 与 `type_hub_usecase.py` 只允许保留 offline path 的入口分发、后台任务调度与进度桥接，禁止继续自持提交流程细节。
- `dispatcher.py` 只能继续变薄；offline helper 若仍存在，只允许是短期 compat shim，不允许继续增长。

## 当前状态快照（2026-04-12 仓库静态核对）

| Task | 当前状态 | 当前结论 |
| --- | --- | --- |
| `Task 1` Cloud115 回执 contract | `已完成` | `handlers_cloud115.run_cloud115_offline_submit()` 的回执 shape 已由 direct handler / type-hub 合同测试共同锁定；新增空输入 contract 后指定 pytest 直接 PASS。 |
| `Task 2` Router / TypeHub offline 入口收口 | `已完成` | `router.py` 与 `type_hub_usecase.py` 的 offline 分支都已稳定复用同一 submit owner，且 `terminal / error_code` 语义已由入口测试锁死，不再额外追加成功提示。 |
| `Task 3` Dispatcher offline helper 清退 | `已完成` | `dispatcher.py` 中遗留的 `_run_cloud115_offline_submit()` helper 已删除，围绕旧 shim 的 integration / live-module 测试已改成薄入口与源码 absence contract。 |

## File Map

### Offline Submit Owner

- Modify: `tg_bot/app/handlers_cloud115.py`
- Modify: `tg_bot/features/type_hub/type_hub_usecase.py`
- Test: `tests/unit/test_cloud115_offline_submit_contract.py`
- Test: `tests/unit/test_type_hub_offline_submit_contract.py`
- Test: `tests/integration/test_cloud115_offline_submit_flow.py`
- Neighbor test: `tests/unit/test_cloud115_offline_submit_flow_poll_direct_submodules_pr162.py`
- Neighbor test: `tests/unit/test_cloud115_offline_submit_usecase_direct_dedup_flow_pr163.py`
- Neighbor test: `tests/unit/test_cloud115_offline_submit_helpers_delegate_pr52.py`

### Offline Entry Routing

- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/type_hub/type_hub_usecase.py`
- Test: `tests/unit/test_app_router_direct_submodules_pr132.py`
- Test: `tests/unit/test_type_hub_offline_submit_contract.py`
- Test: `tests/integration/test_cloud115_offline_submit_flow.py`

### Offline Dispatcher

- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Test: `tests/unit/test_app_dispatcher_entry_contract.py`
- Test: `tests/unit/test_tg_dispatcher_pr2.py`
- Test: `tests/integration/test_cloud115_offline_submit_flow.py`

### Task 1: 补齐 Cloud115 离线提交回执 contract

**Execution note（2026-04-12）:** 已补充空输入 contract 与 type-hub 对 `edit_message_id / job_id` 透传合同。执行 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_submit_contract.py tests/unit/test_type_hub_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py` 直接 PASS，因此当前回执 contract 实现已在位，本轮收口动作主要落在合同测试与 ledger 留证。

**Files:**
- Modify: `tests/unit/test_cloud115_offline_submit_contract.py`
- Modify: `tests/unit/test_type_hub_offline_submit_contract.py`
- Modify: `tests/integration/test_cloud115_offline_submit_flow.py`
- Modify: `tg_bot/app/handlers_cloud115.py`
- Modify: `tg_bot/features/type_hub/type_hub_usecase.py`
- Test: `tests/unit/test_cloud115_offline_submit_contract.py`
- Test: `tests/unit/test_type_hub_offline_submit_contract.py`
- Test: `tests/integration/test_cloud115_offline_submit_flow.py`

- [x] **Step 1: 先把回执 contract 的失败测试补齐**

```python
def test_cloud115_submit_contract_keeps_job_id_error_code_processing_message_and_terminal() -> None:
    result = asyncio.run(run_cloud115_offline_submit(...))
    assert result == {
        "job_id": "job-1",
        "error_code": "timeout",
        "messages": [],
        "processing_message_id": 55,
        "terminal": True,
    }


@pytest.mark.asyncio
async def test_type_hub_offline_branch_uses_same_submit_contract() -> None:
    payload = await run_type_hub_offline_branch(...)
    assert payload["job_id"] == "job-2"
    assert payload["terminal"] in {True, False}
    assert payload["error_code"] in {None, "timeout", "internal_error", "empty_receipt"}
```

- [x] **Step 2: 跑回执 contract 测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_submit_contract.py tests/unit/test_type_hub_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py`
Expected: FAIL，失败点集中在 `job_id / error_code / processing_message_id / terminal` shape 不一致，或 `type_hub` 与 direct handler 回执语义不统一。
Actual（2026-04-12）: PASS；说明当前回执 contract live code 已符合计划要求，无需额外生产代码改动。

- [x] **Step 3: 用最小实现锁定单一回执 contract**

```python
def _build_submit_contract(...):
    return {
        "job_id": str(job_id or ""),
        "error_code": error_code,
        "messages": list(messages or []),
        "processing_message_id": int(processing_message_id) if processing_message_id else None,
        "terminal": bool(terminal),
    }
```

Actual（2026-04-12）: `tg_bot/app/handlers_cloud115.py` 已存在该统一 contract helper；本轮只补合同测试，不新增生产代码。

- [x] **Step 4: 复跑回执 contract 与邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_submit_contract.py tests/unit/test_type_hub_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py tests/unit/test_cloud115_offline_submit_flow_poll_direct_submodules_pr162.py tests/unit/test_cloud115_offline_submit_usecase_direct_dedup_flow_pr163.py tests/unit/test_cloud115_offline_submit_helpers_delegate_pr52.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/unit/test_cloud115_offline_submit_contract.py tests/unit/test_type_hub_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py tg_bot/app/handlers_cloud115.py tg_bot/features/type_hub/type_hub_usecase.py
git commit -m "test(cloud115): 锁定离线提交回执契约"
```

### Task 2: 收口 Router / TypeHub 的 offline 入口语义

**Execution note（2026-04-12）:** 已补齐 `router` 侧对 non-terminal / error_code 语义的入口锁，与既有 `type_hub` 合同一起确认两边都不再追加错误成功提示。执行 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_router_direct_submodules_pr132.py tests/unit/test_type_hub_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py` 通过，说明 offline 入口语义已稳定收口。

**Files:**
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/type_hub/type_hub_usecase.py`
- Modify: `tests/unit/test_app_router_direct_submodules_pr132.py`
- Modify: `tests/unit/test_type_hub_offline_submit_contract.py`
- Modify: `tests/integration/test_cloud115_offline_submit_flow.py`
- Test: `tests/unit/test_app_router_direct_submodules_pr132.py`
- Test: `tests/unit/test_type_hub_offline_submit_contract.py`
- Test: `tests/integration/test_cloud115_offline_submit_flow.py`

- [x] **Step 1: 先写 offline 入口边界的失败测试**

```python
@pytest.mark.asyncio
async def test_router_offline_branch_reuses_handlers_entry_contract(monkeypatch) -> None:
    result = await run_router_offline_branch(...)
    assert result["job_id"] == "job-router"
    assert result["terminal"] is False


@pytest.mark.asyncio
async def test_type_hub_offline_branch_does_not_append_success_when_error_code_exists(monkeypatch) -> None:
    result = await run_type_hub_offline_branch(...)
    assert result["error_code"] == "timeout"
```

- [x] **Step 2: 跑 offline 入口测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_router_direct_submodules_pr132.py tests/unit/test_type_hub_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py`
Expected: FAIL，失败点集中在 router/type-hub 仍自持终态提示、进度消息或 non-terminal 目录选择语义。
Actual（2026-04-12）: PASS；说明当前 `router.py / type_hub_usecase.py` 已满足 offline 入口语义约束。

- [x] **Step 3: 用最小实现统一 offline 入口行为**

```python
result = await run_cloud115_offline_submit(
    chat_id=chat_id,
    user_id=user_id,
    urls=list(offline_urls),
    wp_path_id_override=wp_path_id_override,
    edit_message_id=processing_message_id,
    job_id=job_id,
)

if not bool(result.get("terminal", True)):
    return result
if result.get("error_code"):
    return result
await progress.done_ok("离线提交流程已结束（如上方显示了提交回执，则以回执为准）。")
return result
```

Actual（2026-04-12）: live code 已符合该行为；本轮没有新增生产代码，只补 router 入口测试合同。

- [x] **Step 4: 复跑 offline 入口测试与邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_router_direct_submodules_pr132.py tests/unit/test_type_hub_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py tests/unit/test_tg_link_routing_policy_v8.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/app/router.py tg_bot/features/type_hub/type_hub_usecase.py tests/unit/test_app_router_direct_submodules_pr132.py tests/unit/test_type_hub_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py
git commit -m "refactor(cloud115): 收口 offline 入口语义"
```

### Task 3: 清退 Dispatcher 的 offline helper 残余

**Execution note（2026-04-12）:** 已新增 helper absence contract，并删除 `dispatcher.py::_run_cloud115_offline_submit()`。围绕旧 shim 的 integration/live-module 测试已改成“源码不再保留 shim + `process_update` 主入口继续可用”的薄入口验证。执行 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_tg_dispatcher_pr2.py tests/integration/test_cloud115_offline_submit_flow.py tests/unit/test_app_dispatcher_live_modules_pr103.py tests/unit/test_app_dispatcher_live_session_manager_pr124.py tests/unit/test_app_dispatcher_live_common_helpers_pr127.py` 通过。

**Files:**
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tests/unit/test_app_dispatcher_entry_contract.py`
- Modify: `tests/unit/test_tg_dispatcher_pr2.py`
- Modify: `tests/integration/test_cloud115_offline_submit_flow.py`
- Test: `tests/unit/test_app_dispatcher_entry_contract.py`
- Test: `tests/unit/test_tg_dispatcher_pr2.py`
- Test: `tests/integration/test_cloud115_offline_submit_flow.py`

- [x] **Step 1: 先写 dispatcher 清退测试**

```python
def test_dispatcher_source_does_not_keep_cloud115_submit_shim() -> None:
    source = Path("tg_bot/app/dispatcher.py").read_text(encoding="utf-8")
    assert "_run_cloud115_offline_submit" not in source


@pytest.mark.asyncio
async def test_message_path_delegates_without_offline_helper_owner(monkeypatch) -> None:
    result = await run_message_path(...)
    assert result["delegated_to"] == "dispatch_message"
```

- [x] **Step 2: 跑 dispatcher 清退测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_tg_dispatcher_pr2.py tests/integration/test_cloud115_offline_submit_flow.py`
Expected: FAIL，失败点集中在 `dispatcher.py` 仍保留 `_run_cloud115_offline_submit()` shim，或 integration 测试仍绑定旧 helper。
Actual（2026-04-12）: FAIL；失败点锁定为 `dispatcher.py` 仍定义 `_run_cloud115_offline_submit()`。

- [x] **Step 3: 用最小实现只保留 dispatcher 委派入口**

```python
async def route_update(*, update: dict[str, Any], _log_pfx: str, update_id: str, trace_id: str) -> None:
    await _process_update_inner(update=update, _log_pfx=_log_pfx, update_id=update_id, trace_id=trace_id)
```

Actual（2026-04-12）: 已删除 `dispatcher.py::_run_cloud115_offline_submit()`，dispatcher 只保留 update 级委派入口。

- [x] **Step 4: 复跑 dispatcher 清退测试与邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_tg_dispatcher_pr2.py tests/integration/test_cloud115_offline_submit_flow.py tests/unit/test_app_dispatcher_live_modules_pr103.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/app/dispatcher.py tg_bot/app/dispatch_message.py tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_tg_dispatcher_pr2.py tests/integration/test_cloud115_offline_submit_flow.py
git commit -m "refactor(dispatcher): 清退 offline helper 残余"
```

## Verification Checklist

- 本计划完成的判定标准不是“跑一遍摘要清单”，而是 `Task 1 ~ Task 3` 的 `Step 4` 命令全部通过。
- 建议在最后再串跑一次整条共享写集的闭环验证：
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_cloud115_offline_submit_contract.py tests/unit/test_type_hub_offline_submit_contract.py tests/integration/test_cloud115_offline_submit_flow.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_router_direct_submodules_pr132.py tests/unit/test_type_hub_offline_submit_contract.py tests/unit/test_tg_link_routing_policy_v8.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_tg_dispatcher_pr2.py tests/unit/test_app_dispatcher_live_modules_pr103.py`
- 若任一验证要求临时扩大写集到 `tg_bot/features/share/*`、`parser / share_resolver / mediahelp`，停止执行，回到本 plan review。

**Terminal state（2026-04-12）:** `Task 1 ~ Task 3` 的 Step 4 验证已全部通过；`Cloud115 Offline Entry` 当前已达到本计划的完成判定。

## Commit Rhythm

- `Task 1` 一个提交。
- `Task 2` 一个提交。
- `Task 3` 一个提交。
- 不允许把三个 task 挤成一个大提交。

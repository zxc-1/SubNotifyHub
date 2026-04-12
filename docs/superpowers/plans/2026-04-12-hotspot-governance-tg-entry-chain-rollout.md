# Hotspot Governance TG Entry Chain Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在遵守 `2026-04-08` hotspot master spec 的前提下，把 `TG 分享入口链` 这条共享写集收口成一份可继续执行的正式 plan，按固定顺序完成分享入口行为锁、share owner 收口，以及 share-path 下的 dispatcher/router 薄入口化。

**Architecture:** 本计划只覆盖 master spec 附表 A 中的 `TG 分享入口链` 共享写集，不碰 parser 主治理、share resolver 深水区、Cloud115 离线提交、mediahelp 或其他横切热点。执行顺序固定为“先锁分享入口行为，再收 share owner，最后收 share-path 下的 dispatcher/router 入口”，三个 task 共用同一条共享写集，必须单线程串行推进，不能拆成并行 PR。

**Tech Stack:** Python 3.12、pytest、Telegram bot routing modules、repo-local governance docs/ledger

---

## Scope

- 上位 spec：
  - `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
  - `docs/superpowers/specs/2026-04-06-hotspot-governance-next-wave-design.md`
  - `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- 本计划只处理一条共享写集：
  - `tg_bot/app/router.py`
  - `tg_bot/app/dispatcher.py`
  - `tg_bot/app/dispatch_message.py`
  - `tg_bot/app/dispatch_callback.py`
  - `tg_bot/features/share/callbacks.py`
  - `tg_bot/features/share/resolve_no_tmdb.py`
  - `tg_bot/features/share/share_submit_workflow.py`
  - `tg_bot/features/share/share_subscription_gateway.py`
  - `tg_bot/features/share/share_entry_context.py`
- 本计划明确不包含：
  - `tg_bot/common/parser.py`
  - `tg_bot/common/parser_share.py`
  - `application/usecases/share_resolver/*`
  - `tg_bot/app/handlers_cloud115.py`
  - `tg_bot/features/type_hub/type_hub_usecase.py`
  - `tg_bot/app/dispatch_audit.py`
  - `tg_bot/features/mediahelp/*`
  - 任何 `Dedup Factory / Logging` 横切治理

## Phase / Gate 前提

- 这是 `Phase C` 计划，不是 `Phase B / Parser gate` 计划。
- 只有在 `docs/GOVERNANCE_LEDGER.md` 中存在一条当前有效的 `phase-b-parser-gate-unlock` 记录时，才允许启动本计划；没有这条记录时，执行者必须先停回 parser 侧 plan。
- `phase-b-parser-gate-unlock` 记录的 `evidence link` 至少要锚定一次最近通过的 parser 证据，推荐直接写入以下验证结果：
  - `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/tg_bot/test_parser_corpus.py`
  - `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py`
  - `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_tg_link_routing_policy_v8.py`
- 如果 parser 侧只剩旧审批、没有上述测试证据或输出 shape 锁的最新执行记录，默认视为 `Phase B` 未解锁，本计划不得开工。
- `phase-b-parser-gate-unlock` 的 `evidence link` 必须同时说明三类证据都已存在：
  - corpus 锁
  - parser contract 锁
  - parser 输出 shape 锁
- parser contract 锁必须指向一条真正的 parser contract 证据；若当前仓库还没有 dedicated parser contract test，则必须先由 parser 侧 plan 新增并跑通一条明确的 contract 用例，再回写到 `phase-b-parser-gate-unlock`。
- 如果 parser 侧目前没有独立 contract 测试或等价 contract 证据，这份 plan 继续保持阻塞，直到 parser 侧先补齐。
- `task-3-share-entry-workflow`、`task-4-share-entry-owner` 只可作为历史背景证据，不能代替 `phase-b-parser-gate-unlock`。
- 真正开始执行前，先在 `docs/GOVERNANCE_LEDGER.md` 追加或刷新一条新的计划级审批记录，建议标题为 `plan-tg-entry-chain-phase-c`。
- `plan-tg-entry-chain-phase-c` 必填字段必须与当前 ledger 模板一一对齐：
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
- 任一 task 一旦触碰 `parser / share_resolver / handlers_cloud115 / type_hub_usecase / mediahelp / dedup / logging` 主体，立即停止并退回 spec review。
- `router.py` 与 `dispatcher.py` 只能继续变薄，禁止重新吸入新的业务编排。
- `callbacks.py`、`resolve_no_tmdb.py` 只允许保留 callback/fallback 相关薄委派，不允许继续回长成新的 owner。

## 当前状态快照（2026-04-12 仓库静态核对）

| Task | 当前状态 | 当前结论 |
| --- | --- | --- |
| `Task 1` 分享入口行为锁 | `已完成` | `tests/unit/test_share_callbacks_pr2.py`、`tests/unit/test_tg_share_entry_workflow.py` 与 `tests/integration/test_tg_share_entry_flow.py` 已补齐 merged-request、edit_message 复用与 fallback 终态行为锁；新增合同落地后指定 pytest 直接 PASS，说明当前实现已满足该行为面。 |
| `Task 2` 分享入口 owner 收口 | `已完成` | `router.build_share_route_trace()`、`callbacks.build_share_entry_trace()` 与 `resolve_no_tmdb.handle_share_without_tmdb()` 当前都只保留薄委派，submit owner 稳定收口到 `share_submit_workflow`；新增 owner 合同后指定 pytest 直接 PASS。 |
| `Task 3` Share-path Dispatcher / Router 薄入口 | `已完成` | `dispatcher.py` 中遗留的 `_run_share_urls()` share helper 已删除，share-path 入口只保留 `process_update / build_update_context / route_update` 与 callback/message 委派；contract、live-module 与邻接回归均已 PASS。 |

## File Map

### Share Entry

- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tg_bot/features/share/resolve_no_tmdb.py`
- Modify: `tg_bot/features/share/share_submit_workflow.py`
- Modify: `tg_bot/features/share/share_subscription_gateway.py`
- Modify: `tg_bot/features/share/share_entry_context.py`
- Test: `tests/unit/test_share_callbacks_pr2.py`
- Test: `tests/unit/test_tg_share_entry_workflow.py`
- Test: `tests/integration/test_tg_share_entry_flow.py`
- Neighbor test: `tests/unit/test_tg_link_routing_policy_v8.py`

### Share-path Dispatcher

- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/app/dispatch_callback.py`
- Test: `tests/unit/test_app_dispatcher_entry_contract.py`
- Neighbor test: `tests/unit/test_tg_dispatcher_pr2.py`
- Neighbor test: `tests/unit/test_tg_link_routing_policy_v8.py`

### Task 1: 补齐 TG 分享入口行为锁

**Execution note（2026-04-12）:** 已补齐 merged-request 复用旧 processing message、`edit_message_id` 先复用再 fallback、以及 explicit TMDB route trace 不带 fallback step 的行为锁。新增合同后执行 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py` 直接 PASS，因此本 task 无需新增生产代码改动，收口点落在测试合同与 plan / ledger 留证。

**Files:**
- Modify: `tests/unit/test_share_callbacks_pr2.py`
- Modify: `tests/unit/test_tg_share_entry_workflow.py`
- Modify: `tests/integration/test_tg_share_entry_flow.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tg_bot/features/share/resolve_no_tmdb.py`
- Test: `tests/unit/test_share_callbacks_pr2.py`
- Test: `tests/unit/test_tg_share_entry_workflow.py`
- Test: `tests/integration/test_tg_share_entry_flow.py`

- [x] **Step 1: 先把缺的失败测试补齐**

```python
@pytest.mark.asyncio
async def test_share_entry_merged_request_reuses_existing_processing_message() -> None:
    trace = callbacks.build_share_entry_trace(tmdb_id=None)
    result = await run_share_entry_with_duplicate_guard(...)
    assert trace["steps"] == ["route", "submit", "fallback"]
    assert result["reply_code"] == "share_no_tmdb_fallback"


@pytest.mark.asyncio
async def test_share_entry_edit_message_id_is_reused_before_fallback() -> None:
    observed = await run_share_entry_with_edit_message(...)
    assert observed["processing_message_id"] == 501
    assert observed["final_channel"] == "edit"
```

- [x] **Step 2: 跑分享入口行为锁确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py`
Expected: FAIL，失败点集中在 merged-request、processing message 复用、fallback 终态或 route trace 仍不稳定。
Actual（2026-04-12）: PASS；说明当前 `share_submit_workflow / resolve_no_tmdb / handlers_share` 实现已满足新增合同，无需补额外生产代码。

- [x] **Step 3: 用最小实现把 route / submit / fallback 三段行为钉死**

```python
trace = ShareEntryTrace(
    route_name="share_entry",
    submit_owner="share_submit_workflow",
    fallback_reply_code="share_no_tmdb_fallback",
)

return {
    "route": trace.route_name,
    "submit_owner": trace.submit_owner,
    "fallback_reply_code": trace.fallback_reply_code,
    "steps": ["route", "submit", "fallback"],
}
```

Actual（2026-04-12）: 本轮无新增生产代码；现有实现已满足该 contract，最小收口动作转为补齐行为锁测试与 ledger / plan 留证。

- [x] **Step 4: 复跑分享入口行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py tg_bot/app/router.py tg_bot/features/share/callbacks.py tg_bot/features/share/resolve_no_tmdb.py
git commit -m "test(tg_bot): 补齐分享入口行为锁"
```

### Task 2: 收口 Share Submit owner，清退双轨入口细节

**Execution note（2026-04-12）:** 已补齐 public entry 必须落到 `ShareSubmitWorkflow.handle_submit()`、route trace 必须稳定声明 `submit_owner=share_submit_workflow` 的 owner 合同。执行 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py tests/unit/test_tg_link_routing_policy_v8.py` 直接 PASS，因此本 task 也无需新增生产代码改动，当前收口点落在 owner contract 与 plan 状态同步。

**Files:**
- Modify: `tg_bot/features/share/share_submit_workflow.py`
- Modify: `tg_bot/features/share/share_subscription_gateway.py`
- Modify: `tg_bot/features/share/share_entry_context.py`
- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tg_bot/features/share/resolve_no_tmdb.py`
- Modify: `tg_bot/app/router.py`
- Test: `tests/unit/test_share_callbacks_pr2.py`
- Test: `tests/unit/test_tg_share_entry_workflow.py`
- Test: `tests/integration/test_tg_share_entry_flow.py`
- Neighbor test: `tests/unit/test_tg_link_routing_policy_v8.py`

- [x] **Step 1: 先写 owner 边界的失败测试**

```python
def test_share_submit_workflow_remains_single_submit_owner() -> None:
    trace = router.build_share_route_trace(tmdb_id=None)
    assert trace["submit_owner"] == "share_submit_workflow"


@pytest.mark.asyncio
async def test_resolve_no_tmdb_public_entry_preserves_share_submit_contract(monkeypatch) -> None:
    observed: dict[str, object] = {}

    async def _fake_handle_submit(ctx):
        observed["chat_id"] = ctx.chat_id
        observed["share_url"] = ctx.share_url

    monkeypatch.setattr("tg_bot.features.share.share_submit_workflow.ShareSubmitWorkflow.handle_submit", _fake_handle_submit)
    await resolve_no_tmdb.handle_share_without_tmdb(chat_id=1, user_id=2, share_url="https://115.com/s/demo")
    assert observed == {"chat_id": 1, "share_url": "https://115.com/s/demo"}
```

- [x] **Step 2: 跑 owner 边界测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py tests/unit/test_tg_link_routing_policy_v8.py`
Expected: FAIL，失败点集中在 `callbacks.py`、`resolve_no_tmdb.py` 或 `router.py` 仍共持 submit owner 细节。
Actual（2026-04-12）: PASS；说明当前 public entry / route trace 已满足 submit owner 合同，无需补额外生产代码。

- [x] **Step 3: 用最小实现把入口细节推回 workflow / gateway**

```python
async def handle_share_without_tmdb(...):
    await ShareSubmitWorkflow().handle_submit(
        ShareEntryContext(
            chat_id=chat_id,
            user_id=user_id,
            share_url=share_url,
            hint_text=hint_text,
            hint_text_raw=hint_text_raw,
            season_hint=season_hint,
            edit_message_id=edit_message_id,
        )
    )
```

Actual（2026-04-12）: 当前 live code 已符合该目标；本轮没有新增生产代码，owner 收口通过新增测试合同完成落账。

- [x] **Step 4: 复跑 owner 边界与邻接路由测试**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py tests/unit/test_tg_link_routing_policy_v8.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tg_bot/features/share/share_submit_workflow.py tg_bot/features/share/share_subscription_gateway.py tg_bot/features/share/share_entry_context.py tg_bot/features/share/callbacks.py tg_bot/features/share/resolve_no_tmdb.py tg_bot/app/router.py
git commit -m "refactor(tg_bot): 收口分享入口 owner"
```

### Task 3: 收薄 share-path 下的 Dispatcher / Router 入口

**Execution note（2026-04-12）:** 已把 dispatcher 中遗留的 `_run_share_urls()` share helper 删除，进一步收薄 share-path 入口，只保留 update 级委派与 Cloud115 helper。执行 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_app_dispatcher_live_modules_pr103.py tests/unit/test_tg_dispatcher_pr2.py tests/unit/test_tg_link_routing_policy_v8.py` 通过，说明 share-path 薄入口 contract 与 live-module 行为一致。

**Files:**
- Modify: `tg_bot/app/dispatcher.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/app/dispatch_callback.py`
- Modify: `tg_bot/app/router.py`
- Test: `tests/unit/test_app_dispatcher_entry_contract.py`
- Neighbor test: `tests/unit/test_tg_dispatcher_pr2.py`
- Neighbor test: `tests/unit/test_tg_link_routing_policy_v8.py`

- [x] **Step 1: 先把 share-path 薄入口 contract 写成失败测试**

```python
def test_dispatcher_only_keeps_process_update_build_context_and_route_update() -> None:
    assert exported_functions("tg_bot/app/dispatcher.py") == {
        "process_update",
        "build_update_context",
        "route_update",
    }


@pytest.mark.asyncio
async def test_share_message_path_delegates_without_self_holding_owner_logic() -> None:
    result = await run_share_route_from_dispatch_message(...)
    assert result["share_owner"] == "share_submit_workflow"
```

- [x] **Step 2: 跑 share-path 薄入口 contract 测试确认先红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_tg_dispatcher_pr2.py tests/unit/test_tg_link_routing_policy_v8.py`
Expected: FAIL，失败点集中在 `dispatcher.py`、`dispatch_message.py`、`dispatch_callback.py` 或 `router.py` 仍共持 share-path 入口细节。
Actual（2026-04-12）: FAIL；失败点锁定为 `dispatcher.py` 仍保留 `_run_share_urls()` 私有 share helper。

- [x] **Step 3: 用最小实现只保留 share-path 委派入口**

```python
async def route_update(*, update: dict[str, Any], _log_pfx: str, update_id: str, trace_id: str) -> None:
    if isinstance(update.get("callback_query"), dict):
        await process_callback_update(...)
        return
    await process_message_update(...)
```

Actual（2026-04-12）: 已删除 `dispatcher.py::_run_share_urls()` 与对应 share module 依赖；`route_update()` / `_process_update_inner()` 继续只保留 callback/message 委派。

- [x] **Step 4: 复跑 share-path 薄入口 contract 与邻接回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_tg_dispatcher_pr2.py tests/unit/test_tg_link_routing_policy_v8.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/unit/test_app_dispatcher_entry_contract.py tg_bot/app/dispatcher.py tg_bot/app/dispatch_message.py tg_bot/app/dispatch_callback.py tg_bot/app/router.py
git commit -m "refactor(dispatcher): 收薄 tg 入口链"
```

## Verification Checklist

- 本计划完成的判定标准不是“跑一遍摘要清单”，而是 `Task 1 ~ Task 3` 的 `Step 4` 命令全部通过。
- 建议在最后再串跑一次整条共享写集的闭环验证：
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py tests/unit/test_tg_link_routing_policy_v8.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_tg_dispatcher_pr2.py tests/unit/test_tg_link_routing_policy_v8.py`
- 若任一验证要求临时扩大写集到 `parser / share_resolver / handlers_cloud115 / type_hub_usecase / mediahelp`，停止执行，回到本 plan review。

**Terminal state（2026-04-12）:** `Task 1 ~ Task 3` 的 Step 4 验证已全部通过；`TG 分享入口链` 当前已达到本计划的完成判定，后续可以解除 `Cloud115 Offline Entry` 对 `router.py / dispatcher.py` 的等待阻塞。

## Commit Rhythm

- `Task 1` 一个提交。
- `Task 2` 一个提交。
- `Task 3` 一个提交。
- 不允许把三个 task 挤成一个大提交。

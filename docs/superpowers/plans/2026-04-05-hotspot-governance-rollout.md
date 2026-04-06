# Hotspot Governance Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不回退现有 compat / guardrail / strict-alignment 成果的前提下，按热点簇逐步收回边界，解决超长函数、职责混杂、分支爆炸、broad except 泛滥、解析/编排/IO 混杂和热点模块边界失真问题。

**Architecture:** 本计划不按“坏味道类型”切任务，而按“热点簇 + 直接上下游 + 兼容层”切任务。第一阶段先把现有护栏变成真门禁，再按 `Crawler -> Parser -> Forward Bridge -> Dedup Factory` 的顺序推进；每一簇都必须先锁行为契约，再收口 owner 边界，最后再清 compat facade 与 broad except 存量债。

**Tech Stack:** Python 3.12, pytest, Ruff, Pyright, GitHub Actions, repo-local guardrails (`tools/check_modularity.py`, `tools/check_layering.py`, `tools/scan_swallowed_exceptions.py`)

---

## Scope Decision

- 这是总控 rollout plan，不是“一口气全仓重构”。
- 当前计划以已批准的 `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md` 和已对齐的 `docs/GOVERNANCE_LEDGER.md` 为基线；若执行前再次变更总纲，必须先回到 plan review。
- 总纲覆盖 4 个热点簇，但 execution handoff 不是四簇一起开工：
  - `0-30 天` 只执行 `Guardrails + Crawler`
  - `31-60 天` 再解锁 `Parser`
  - `61-90 天` 再解锁 `Forward Bridge`，同时只允许做 `Dedup` 护栏准备
  - `90 天后` 才允许正式进入 `Dedup Factory` 主治理
- `services/pages/dashboard_service_loader.py` 只作为机会式清理，不单独占一个主任务。
- compat facade、lazy wrapper、barrel export、function bag handler 统一视为“过渡结构”，不能在实施中继续吸入新逻辑。

## File Map

### Shared Governance / Guardrails

- Modify: `.github/workflows/ci.yml`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Modify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`

### Crawler Cluster

- Modify: `services/crawler/usecases.py`
- Modify: `admin/routes_crawler.py`
- Modify: `services/crawler/config_handlers.py`
- Modify: `services/crawler/delivery_handlers.py`
- Modify: `services/crawler/plan_handlers.py`
- Modify: `services/crawler/status_query_handlers.py`
- Modify: `services/crawler/item_query_handlers.py`
- Modify: `services/crawler/subscription_handlers.py`
- Modify: `services/crawler/run_handlers.py`
- Modify: `services/crawler/item_handlers.py`
- Create: `services/crawler/handler_context.py`
- Create: `services/crawler/config_service.py`
- Create: `services/crawler/plan_service.py`
- Create: `services/crawler/status_service.py`
- Create: `services/crawler/query_service.py`
- Create: `services/crawler/runtime_bootstrap.py`
- Test: `tests/unit/test_crawler_usecases_pr3.py`
- Test: `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Test: `tests/unit/test_crawler_admin_chains_pr123.py`
- Test: `tests/unit/test_crawler_runs_endpoints_pr2.py`
- Test: `tests/contract/test_no_broad_exception_outside_boundaries.py`

### Parser Cluster

- Modify: `tg_bot/common/parser.py`
- Modify: `tg_bot/common/parser_share.py`
- Modify: `tg_bot/common/parser_commands.py`
- Modify: `tg_bot/common/parser_urls.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/app/parse_urls.py`
- Create: `tg_bot/common/parse_models.py`
- Create: `tg_bot/common/message_normalizer.py`
- Create: `tg_bot/common/url_classifier.py`
- Create: `tests/unit/tg_bot/test_parser_corpus.py`
- Test: `tests/unit/test_share115_parse.py`
- Test: `tests/unit/test_hint_text_raw_and_tv_hint.py`
- Test: `tests/unit/test_app_parse_urls_live_hdhive_helper_pr111.py`
- Test: `tests/unit/test_app_parse_urls_live_telegra_helpers_pr125.py`
- Test: `tests/unit/test_common_parser_live_share_helpers_pr116.py`
- Test: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`

### Forward Bridge Cluster

- Modify: `forward_bridge/subscriptions_tasks.py`
- Modify: `forward_bridge/subscriptions_core.py`
- Modify: `forward_bridge/subscription_api.py`
- Modify: `forward_bridge/sub_cache.py`
- Modify: `forward_bridge/sub_ops.py`
- Modify: `forward_bridge/jobs.py`
- Modify: `forward_bridge/routes.py`
- Modify: `forward_bridge/routes_subscription.py`
- Modify: `forward_bridge/subscriptions.py`
- Create: `forward_bridge/payload_normalizer.py`
- Create: `forward_bridge/mediahelp_subscription_gateway.py`
- Create: `forward_bridge/subscription_state_repo.py`
- Create: `forward_bridge/subscription_workflow.py`
- Create: `forward_bridge/subscription_events.py`
- Create: `forward_bridge/catalog_resolver.py`
- Create: `tests/unit/test_forward_bridge_subscription_workflow.py`
- Test: `tests/unit/test_forward_bridge_route_split.py`
- Test: `tests/unit/test_forward_bridge_route_delegation_prb.py`
- Test: `tests/contract/test_forward_bridge_legacy_attr_boundary.py`

### Dedup Factory Cluster

- Modify: `services/dedup/factory.py`
- Modify: `services/dedup/api/config.py`
- Modify: `services/dedup/api/scan.py`
- Modify: `services/dedup/api/sources.py`
- Modify: `services/dedup/services/file_ops.py`
- Modify: `services/dedup/services/scanner_sources_cloud115.py`
- Modify: `services/dedup/services/cleaner.py`
- Create: `services/dedup/config_provider.py`
- Create: `services/dedup/client_registry.py`
- Create: `services/dedup/cloud115_gateway.py`
- Create: `services/dedup/emby_gateway.py`
- Create: `services/dedup/bootstrap.py`
- Create: `tests/unit/test_dedup_factory_lifecycle.py`
- Test: `tests/unit/test_scanner_sources_refactor.py`
- Test: `tests/unit/test_dedup_scan_api_live_imports_pr72.py`
- Test: `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`

## Rollout Order

1. `0-30 天`: Task 1 Guardrails, Task 2 Crawler
2. `31-60 天`: Task 3 Parser
3. `61-90 天`: Task 4 Forward Bridge + Dedup prep only
4. `90 天后`: Task 5 Dedup Factory
5. Opportunistic dashboard cleanup only if touched by related work

## Phase Gates

- `Gate A`: 只有 `Task 1` 与 `Task 2` 默认进入当前 execution handoff。
- `Gate B`: `Task 3` 只能在 Crawler 边界收口并稳定后启动。
- `Gate C`: `Task 4` 只能在 parser corpus / golden 样本稳定后启动。
- `Gate D`: `Task 5` 在 `90 天后` 才能启动；`61-90 天` 期间只允许补 lifecycle 测试、消费者清单和 guardrail 准备，不允许正式拆 `services/dedup/factory.py`。

## Layer Matrix

- `parser / normalizer / policy`
  - 允许：纯字符串处理、结构化结果构造、轻量映射
  - 禁止：文件 IO、数据库访问、HTTP 调用、读取全局状态、broad except
- `gateway / repository / external adapter`
  - 允许：外部 API、DB、文件、缓存、环境读取
  - 必须：把底层异常映射为显式错误语义
  - 禁止：拼装 HTTP/TG 响应、做业务决策
- `orchestrator / facade`
  - 允许：阶段编排、调用顺序、错误聚合、结构化 side-effects
  - 禁止：直接揉原始 JSON、直接读 env/file/db 细节
- `composition root / bootstrap`
  - 允许：注册依赖、构造实例、生命周期管理
  - 禁止：被业务模块反向导入后承载业务逻辑
- `compat facade / barrel export`
  - 只允许：过渡导出、迁移告警
  - 禁止：新逻辑落地

## Hotspot Baseline Table

| Cluster | Primary hotspot | Current symptoms | First-stage success bar |
| --- | --- | --- | --- |
| Crawler | `services/crawler/usecases.py` | `1063` 行；配置/DB/bootstrap/facade/service-locator 混杂；`12` 处 broad except | `status/config/pool/self-check` 分离成 typed services；handler 不再传 function bag |
| Parser | `tg_bot/common/parser.py` + `parser_share.py` | `338` 行主解析函数；share/URL/command/hint heuristic 糊在一起；`20` 处 broad except 主要集中在 `parser_share.py` | 建立 `ParsedInboundMessage` 契约；parser 主函数只做组装 |
| Forward Bridge | `forward_bridge/subscriptions_tasks.py` + `subscriptions_core.py` | `531` 行 workflow；compat facade 继续做 barrel export | `subscriptions_core.py` 降级为纯 compat；workflow 只保留 ensure subscription 编排 |
| Dedup Factory | `services/dedup/factory.py` | 伪 factory，实为 config + registry + gateway + lifecycle 混合；`17` 处 broad except | client registry / gateway / bootstrap 分离；API 不再碰私有函数 |

## Review Loop

- Plan reviewer 必须检查：
  - 是否按“热点簇”而不是“单文件”组织任务
  - 是否给出清晰的 layer matrix
  - 是否把 `broad except` contract 接入 PR gate
  - 是否把 compat facade 显式标成过渡结构
- 如果 reviewer 指出任务顺序或边界定义仍然模糊，必须先修 plan，再进入执行。

### Task 1: Harden Guardrails Before Refactoring

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Modify: `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- Modify: `tests/contract/test_no_broad_exception_outside_boundaries.py`

- [x] **Step 1: Write the failing contract for broad-exception gate wiring**

```python
def test_ci_contract_step_runs_broad_exception_baseline() -> None:
    content = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "tests/contract/test_no_broad_exception_outside_boundaries.py" in content
```

- [x] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py tests/contract/test_governance_guardrails_contract.py`
Expected: FAIL because PR gate does not yet include the broad-exception contract path.

- [x] **Step 3: Wire the broad-exception contract into PR gate and governance docs**

```yaml
- name: Run contract guardrail tests (PR gate)
  run: |
    pytest -q \
      tests/contract/test_governance_guardrails_contract.py \
      tests/contract/test_hotspot_guardrails_phase2_contract.py \
      tests/contract/test_no_broad_exception_outside_boundaries.py
```

- [x] **Step 4: Keep one layering truth source**

Update `docs/CI_LAYERED_STRATEGY.md` to state:

```text
check_layering.py is the only active merge gate.
check_layering_imports.py stays offline until its rules match the live gate.
```

- [x] **Step 5: Run guardrail verification**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: PASS

- [x] **Step 6: Run static guardrail commands**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m tools.check_layering --baseline tools/baselines/check_layering.txt`
Expected: `check_layering: OK`

- [x] **Step 7: Commit**

```bash
git add .github/workflows/ci.yml docs/GOVERNANCE_LEDGER.md docs/CI_LAYERED_STRATEGY.md tests/contract/test_governance_guardrails_contract.py tests/contract/test_hotspot_guardrails_phase2_contract.py tests/contract/test_no_broad_exception_outside_boundaries.py
git commit -m "test(governance): 加固 broad exception 门禁"
```

### Task 2: Rebuild the Crawler Boundary as Typed Services

**Files:**
- Create: `services/crawler/handler_context.py`
- Create: `services/crawler/config_service.py`
- Create: `services/crawler/status_service.py`
- Create: `services/crawler/query_service.py`
- Create: `services/crawler/runtime_bootstrap.py`
- Modify: `services/crawler/usecases.py`
- Modify: `admin/routes_crawler.py`
- Modify: `services/crawler/config_handlers.py`
- Modify: `services/crawler/plan_handlers.py`
- Modify: `services/crawler/status_query_handlers.py`
- Modify: `services/crawler/item_query_handlers.py`
- Modify: `services/crawler/subscription_handlers.py`
- Modify: `services/crawler/run_handlers.py`
- Modify: `services/crawler/item_handlers.py`
- Test: `tests/unit/test_crawler_usecases_pr3.py`
- Test: `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- Test: `tests/unit/test_crawler_admin_handlers_pr10.py`
- Test: `tests/unit/test_crawler_admin_chains_pr123.py`
- Test: `tests/unit/test_crawler_runs_endpoints_pr2.py`

- [x] **Step 1: Write failing tests for stable response shapes**

```python
def test_status_preserves_response_shape():
    data = usecases.status(...)
    assert {"ok", "data", "meta", "error"} <= set(data)

def test_config_update_preserves_public_keys():
    data = usecases.config_update(...)
    assert "crawler" in data["data"]
```

- [x] **Step 2: Run targeted crawler tests to capture the current contract**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/unit/test_crawler_usecases_pr3.py tests/unit/crawler/test_crawler_usecases_config_migration.py`
Expected: FAIL once the new shape-lock tests are added and before refactor begins.

- [x] **Step 3: Introduce a typed handler context instead of function bags**

```python
@dataclass(slots=True)
class CrawlerHandlerContext:
    get_pool: Callable[[], Any]
    resp_ok: Callable[..., dict[str, Any]]
    resp_err: Callable[..., dict[str, Any]]
```

- [x] **Step 4: Extract runtime bootstrap and config service**

```python
class CrawlerRuntimeBootstrap:
    def get_pool(self) -> Any: ...

class CrawlerConfigService:
    def load_snapshot(self) -> dict[str, Any]: ...
```

- [x] **Step 5: Declare how existing downshifted handlers are treated**

Record one explicit decision in the PR description and code comments:

```text
config_handlers.py / status_query_handlers.py / item_query_handlers.py
= reuse as owner modules, or continue thinning after the facade split
```

- [x] **Step 6: Extract status and query services**

```python
class CrawlerStatusService:
    def status(self) -> dict[str, Any]: ...

class CrawlerQueryService:
    def items(self, ...) -> dict[str, Any]: ...
```

- [x] **Step 7: Collapse `usecases.py` into a thin facade**

Run: keep the public entrypoints, but make them delegate to typed services instead of inline helpers.

- [x] **Step 8: Run crawler tests**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/unit/test_crawler_usecases_pr3.py tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py tests/unit/test_crawler_runs_endpoints_pr2.py tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: PASS

- [x] **Step 9: Run strict hotspot modularity**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m tools.check_modularity --paths services/crawler/usecases.py`
Expected: PASS

- [x] **Step 10: Commit**

```bash
git add services/crawler/usecases.py services/crawler/handler_context.py services/crawler/config_service.py services/crawler/status_service.py services/crawler/query_service.py services/crawler/runtime_bootstrap.py admin/routes_crawler.py services/crawler/config_handlers.py services/crawler/plan_handlers.py services/crawler/status_query_handlers.py services/crawler/item_query_handlers.py services/crawler/subscription_handlers.py services/crawler/run_handlers.py services/crawler/item_handlers.py tests/unit/test_crawler_usecases_pr3.py tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py tests/unit/test_crawler_runs_endpoints_pr2.py
git commit -m "refactor(crawler): 收口 usecases 边界与上下文传递"
```

Task 2 execution note (2026-04-06):

- added stable response-shape coverage in `tests/unit/test_crawler_usecases_pr3.py`
  for `status()` and `config_update()` public envelopes
- replayed the historical pre-refactor red phase in isolated worktree
  `.worktrees/task2-step2-red-replay` at detached `f511b21` by grafting only
  `test_status_preserves_response_shape` and
  `test_config_update_preserves_public_keys`; the same Step 2 command now reports
  `14 passed, 2 failed`, and the only failures are exactly those two shape-lock tests
- introduced `CrawlerHandlerContext`, `CrawlerRuntimeBootstrap`,
  `CrawlerConfigService`, `CrawlerPlanService`, `CrawlerStatusService`,
  `CrawlerQueryService`
- kept `config_handlers.py` as thin adapter and retained
  `status_query_handlers.py` / `item_query_handlers.py` as owner modules after
  the facade split; recorded this decision in code comments
- verified crawler task bundle:
  `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/unit/test_crawler_usecases_pr3.py tests/unit/crawler/test_crawler_usecases_config_migration.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py tests/unit/test_crawler_runs_endpoints_pr2.py tests/contract/test_no_broad_exception_outside_boundaries.py`
- verified hotspot modularity:
  `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m tools.check_modularity --paths services/crawler/usecases.py`

### Task 3: Lock the Parser Contract Before Splitting Heuristics

**Files:**
- Create: `tg_bot/common/parse_models.py`
- Create: `tg_bot/common/message_normalizer.py`
- Create: `tg_bot/common/url_classifier.py`
- Create: `tests/unit/tg_bot/test_parser_corpus.py`
- Create: `tests/unit/test_common_message_normalizer_live_owner_pr126.py`
- Create: `tests/unit/test_app_parse_urls_live_parser_share_helpers_pr126.py`
- Modify: `tg_bot/common/parser.py`
- Modify: `tg_bot/common/parser_share.py`
- Modify: `tg_bot/common/parser_commands.py`
- Modify: `tg_bot/common/parser_urls.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/app/parse_urls.py`
- Test: `tests/unit/test_share115_parse.py`
- Test: `tests/unit/test_hint_text_raw_and_tv_hint.py`
- Test: `tests/unit/test_app_parse_urls_live_hdhive_helper_pr111.py`
- Test: `tests/unit/test_app_parse_urls_live_telegra_helpers_pr125.py`
- Test: `tests/unit/test_app_parse_urls_live_parser_share_helpers_pr126.py`
- Test: `tests/unit/test_common_parser_live_share_helpers_pr116.py`
- Test: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
- Test: `tests/unit/test_common_parser_live_patterns_pr120.py`
- Test: `tests/unit/test_common_message_normalizer_live_owner_pr126.py`

- [x] **Step 1: Write failing corpus tests from real message samples**

```python
@pytest.mark.parametrize("text, expected_kind", [...])
def test_parse_incoming_text_corpus(text, expected_kind):
    result = parse_incoming_text(text)
    assert result.kind == expected_kind
```

- [x] **Step 2: Run parser tests to capture the live contract**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/unit/tg_bot/test_parser_corpus.py tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py`
Expected: FAIL until corpus expectations are fully encoded.

- [x] **Step 3: Introduce `ParsedInboundMessage` and warning/result types**

```python
@dataclass(slots=True)
class ParsedInboundMessage:
    kind: str
    share_urls: list[str]
    hint_text: str
    hint_text_raw: str
    tmdb_id: int | None
    season: int | None
```

- [x] **Step 4: Extract message normalization and URL classification**

```python
def normalize_message_text(text: str) -> str: ...
def classify_urls(urls: list[str]) -> list[str]: ...
```

- [x] **Step 5: Keep `parser_share.py` focused on share resolution**

Move only share-specific heuristics there; leave DTO assembly in `parser.py`.

- [x] **Step 6: Update `dispatch_message.py` to consume the explicit contract**

Use the new parse model instead of relying on implicit dict shape and helper side-effects.

- [x] **Step 7: Run parser regression tests**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/unit/tg_bot/test_parser_corpus.py tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_app_parse_urls_live_hdhive_helper_pr111.py tests/unit/test_app_parse_urls_live_telegra_helpers_pr125.py tests/unit/test_app_parse_urls_live_parser_share_helpers_pr126.py tests/unit/test_common_parser_live_share_helpers_pr116.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py tests/unit/test_common_parser_live_patterns_pr120.py tests/unit/test_common_message_normalizer_live_owner_pr126.py`
Expected: PASS

- [x] **Step 8: Run strict hotspot modularity for parser paths**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m tools.check_modularity --paths tg_bot/common/parser.py tg_bot/common/parser_share.py`
Expected: PASS

- [x] **Step 9: Commit**

```bash
git add docs/superpowers/plans/2026-04-05-hotspot-governance-rollout.md tg_bot/common/parser.py tg_bot/common/parser_share.py tg_bot/common/parser_commands.py tg_bot/common/parser_urls.py tg_bot/common/parse_models.py tg_bot/common/message_normalizer.py tg_bot/common/url_classifier.py tg_bot/app/dispatch_message.py tg_bot/app/parse_urls.py tests/unit/tg_bot/test_parser_corpus.py tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_app_parse_urls_live_hdhive_helper_pr111.py tests/unit/test_app_parse_urls_live_telegra_helpers_pr125.py tests/unit/test_app_parse_urls_live_parser_share_helpers_pr126.py tests/unit/test_common_parser_live_share_helpers_pr116.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py tests/unit/test_common_parser_live_patterns_pr120.py tests/unit/test_common_message_normalizer_live_owner_pr126.py
git commit -m "refactor(tg_bot): 固化解析契约并拆分启发式链路"
```

### Task 4: Shrink Forward Bridge Into a Real Subscription Workflow

**Files:**
- Create: `forward_bridge/payload_normalizer.py`
- Create: `forward_bridge/mediahelp_subscription_gateway.py`
- Create: `forward_bridge/subscription_state_repo.py`
- Create: `forward_bridge/subscription_workflow.py`
- Create: `forward_bridge/subscription_events.py`
- Create: `forward_bridge/catalog_resolver.py`
- Modify: `forward_bridge/subscriptions_tasks.py`
- Modify: `forward_bridge/subscriptions_core.py`
- Modify: `forward_bridge/subscription_api.py`
- Modify: `forward_bridge/sub_cache.py`
- Modify: `forward_bridge/sub_ops.py`
- Modify: `forward_bridge/jobs.py`
- Modify: `forward_bridge/routes.py`
- Modify: `forward_bridge/routes_subscription.py`
- Modify: `forward_bridge/subscriptions.py`
- Create: `tests/unit/test_forward_bridge_subscription_workflow.py`
- Test: `tests/unit/test_forward_bridge_route_split.py`
- Test: `tests/unit/test_forward_bridge_route_delegation_prb.py`
- Test: `tests/contract/test_forward_bridge_legacy_attr_boundary.py`

- [x] **Step 1: Write failing workflow-matrix tests**

```python
@pytest.mark.parametrize("case", ["already_subscribed", "append_season", "create_new", "mh_400_exists"])
async def test_subscription_workflow_cases(case):
    ...
```

- [x] **Step 2: Run the workflow tests and confirm they fail**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/unit/test_forward_bridge_subscription_workflow.py`
Expected: FAIL because the behavior matrix is not yet encoded.

- [x] **Step 3: Extract payload normalizer, subscription state repo, and catalog resolver**

```python
class PayloadNormalizer:
    def normalize(self, payload: ForwardSubscribePayload) -> ForwardSubscribePayload: ...

class SubscriptionStateRepo:
    async def get_entry(self, tmdb_id: int) -> dict[str, Any] | None: ...

class CatalogResolver:
    async def enrich_payload(self, payload: ForwardSubscribePayload) -> ForwardSubscribePayload: ...
```

- [x] **Step 4: Extract MediaHelp gateway and workflow side-effects from business branching**

```python
class MediaHelpSubscriptionGateway:
    async def ensure_subscription(...): ...

class SubscriptionEvents:
    async def emit_success(...): ...
    async def emit_failure(...): ...
```

- [x] **Step 5: Downgrade `subscriptions_core.py` to compat facade only**

Keep exports and migration warnings there; move live logic out.

- [x] **Step 6: Update compat re-export surfaces explicitly**

Ensure `routes.py` and `subscriptions.py` only re-export stable public entrypoints and never absorb new workflow logic.

- [x] **Step 7: Make `subscriptions_tasks.py` a narrow orchestration entry**

It should delegate to `SubscriptionWorkflow.ensure_subscription(...)`.

- [x] **Step 8: Run forward-bridge tests**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/unit/test_forward_bridge_subscription_workflow.py tests/unit/test_forward_bridge_route_split.py tests/unit/test_forward_bridge_route_delegation_prb.py tests/contract/test_forward_bridge_legacy_attr_boundary.py`
Expected: PASS

- [x] **Step 9: Run broad-exception baseline contract**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: PASS with no accidental non-boundary catch-all additions.

- [x] **Step 10: Commit**

```bash
git add forward_bridge/subscriptions_tasks.py forward_bridge/subscriptions_core.py forward_bridge/subscription_api.py forward_bridge/sub_cache.py forward_bridge/sub_ops.py forward_bridge/jobs.py forward_bridge/routes.py forward_bridge/routes_subscription.py forward_bridge/subscriptions.py forward_bridge/payload_normalizer.py forward_bridge/mediahelp_subscription_gateway.py forward_bridge/subscription_state_repo.py forward_bridge/subscription_workflow.py forward_bridge/subscription_events.py forward_bridge/catalog_resolver.py tests/unit/test_forward_bridge_subscription_workflow.py tests/unit/test_forward_bridge_route_split.py tests/unit/test_forward_bridge_route_delegation_prb.py tests/contract/test_forward_bridge_legacy_attr_boundary.py
git commit -m "refactor(forward_bridge): 收口订阅工作流与兼容出口"
```

### Task 5: Deferred Dedup Factory Refactor After 90-Day Gate

**Files:**
- Create: `services/dedup/config_provider.py`
- Create: `services/dedup/client_registry.py`
- Create: `services/dedup/cloud115_gateway.py`
- Create: `services/dedup/emby_gateway.py`
- Create: `services/dedup/bootstrap.py`
- Modify: `services/dedup/factory.py`
- Modify: `services/dedup/api/config.py`
- Modify: `services/dedup/api/scan.py`
- Modify: `services/dedup/api/sources.py`
- Modify: `services/dedup/services/file_ops.py`
- Modify: `services/dedup/services/scanner_sources_cloud115.py`
- Modify: `services/dedup/services/cleaner.py`
- Create: `tests/unit/test_dedup_factory_lifecycle.py`
- Test: `tests/unit/test_dedup_scan_api_live_imports_pr72.py`
- Test: `tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`

- [ ] **Step 1: Verify the 90-day gate is open before touching the factory**

Record in the PR or task log:

```text
Task 5 is unlocked only after Guardrails / Crawler / Parser / Forward Bridge are complete,
and after the 90-day milestone allows full Dedup boundary work.
```

Gate status note (2026-04-06):

- verified current gate is still closed for full Dedup boundary work
- earliest unlock date for formal factory governance remains `2026-07-04`
- this pass happened before the `61-90 天` prep-only window and must not be counted as Task 5 progress

- [ ] **Step 2: During days 61-90, do preparation only**

Allowed prep checklist:

```text
- inventory lifecycle consumers
- add or refresh lifecycle tests
- refresh broad-exception baseline notes
- do not split services/dedup/factory.py yet
```

Pre-window exploratory note (2026-04-06, not counted toward Step 2 completion):

- inventoried current lifecycle consumers and private-helper leak points:
  `services/dedup/api/config.py`,
  `services/dedup/api/scan.py`,
  `services/dedup/api/sources.py`,
  `services/dedup/services/file_ops.py`,
  `services/dedup/services/scanner_sources_cloud115.py`,
  `services/dedup/services/cleaner.py`
- added lifecycle characterization coverage in `tests/unit/test_dedup_factory_lifecycle.py`
  for `reset_clients()`, `get_cloud115_client(force_new=True)`,
  `get_cloud115_file_ops(force_new=True)`, `get_emby_ops(force_new=True)`
- verified prep-only test bundle:
  `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_scan_api_live_imports_pr72.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
- verified lint:
  `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m ruff check tests/unit/test_dedup_factory_lifecycle.py`
- refreshed broad-exception baseline notes without editing the shared baseline file:
  current baseline already covers `services/dedup/factory.py` entries for
  `_get_cloud115_cookie`, `get_cloud115_client`, `get_cloud115_file_ops`,
  `move_files`, `delete_files`, `_get_http_client`, `get_library_stats`,
  `_get_total_size_fast`, `_get_libraries`, `_get_item_counts`, `_get_total_size`,
  `_get_emby_config`
- `tools/baselines/broad_exception_paths.txt` has unrelated in-flight crawler edits in this workspace,
  so this prep-only pass intentionally avoided direct baseline file edits to prevent mixing write sets
- `services/dedup/factory.py` remains unsplit in this prep-only pass

- [ ] **Step 3: After the 90-day gate opens, write failing lifecycle tests**

```python
def test_reset_clients_clears_registry():
    ...

def test_force_new_rebuilds_cloud115_client():
    ...
```

- [ ] **Step 4: Run lifecycle tests and confirm they fail**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/unit/test_dedup_factory_lifecycle.py`
Expected: FAIL before the lifecycle contract is made explicit.

- [ ] **Step 5: Extract config provider and client registry**

```python
class DedupConfigProvider:
    def get_cloud115_cookie(self) -> str | None: ...

class ClientRegistry:
    def reset(self) -> None: ...
```

- [ ] **Step 6: Extract Cloud115 and Emby gateways**

```python
class Cloud115Gateway:
    async def move_files(...): ...

class EmbyGateway:
    async def get_library_stats(...): ...
```

- [ ] **Step 7: Keep `factory.py` as bootstrap/compat layer only**

Remove private helper consumption from API modules; route them through public bootstrap/query services.

- [ ] **Step 8: Run dedup lifecycle and consumer tests**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m pytest -q tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_scan_api_live_imports_pr72.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py`
Expected: PASS

- [ ] **Step 9: Run hotspot modularity and broad-exception checks**

Run: `PYTHONPATH=. $(test -x .venv/bin/python3.12 && echo .venv/bin/python3.12 || echo ../../.venv/bin/python3.12) -m tools.check_modularity --paths services/dedup/factory.py`
Expected: PASS

- [ ] **Step 10: Commit**

```bash
git add services/dedup/factory.py services/dedup/config_provider.py services/dedup/client_registry.py services/dedup/cloud115_gateway.py services/dedup/emby_gateway.py services/dedup/bootstrap.py services/dedup/api/config.py services/dedup/api/scan.py services/dedup/api/sources.py services/dedup/services/file_ops.py services/dedup/services/scanner_sources_cloud115.py services/dedup/services/cleaner.py tests/unit/test_dedup_factory_lifecycle.py tests/unit/test_dedup_scan_api_live_imports_pr72.py tests/unit/test_dedup_root_and_inner_package_live_exports_pr71.py
git commit -m "refactor(dedup): 拆分工厂注册表与网关边界"
```

## Risk Register

- `high`: 误把 compat facade 当正式边界，导致文件拆了但依赖方向没变。
- `high`: 先动缺少行为矩阵的 Forward Bridge，导致主链路盲飞。
- `medium`: parser 改动只有 wiring tests，没有 corpus/golden，出现假绿灯。
- `medium`: broad-exception contract 继续没进 PR gate，导致政策形同虚设。
- `medium`: dedup factory 脱离消费者单独治理，造成 lifecycle 语义回归。

## Success Metrics

- `services/crawler/usecases.py` 不再承担 config + bootstrap + handler wiring 的三合一职责。
- `tg_bot/common/parser.py` 的公开结果由显式数据模型承载，不再靠隐式 dict shape。
- `forward_bridge/subscriptions_core.py` 不再吸入新逻辑。
- `services/dedup/factory.py` 不再同时承担 config / registry / gateway / bootstrap。
- 非 boundary 层新增 broad catch 为 `0`。
- 目标簇新增需求时，改动主要集中在 owner 模块，不再横跨 4-5 层。

## Execution Handoff

Default execution mode for this plan is `Subagent-Driven`:

- Start with `Task 1` then `Task 2`
- Treat `Task 3` / `Task 4` / `Task 5` as gated follow-up slices, not same-round work
- Only switch to inline execution if the human explicitly overrides this default before implementation begins

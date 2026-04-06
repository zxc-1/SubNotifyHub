# SubNotifyHub Hotspot Governance Rollout Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不打破现有兼容契约、admin/API 返回 shape、strict hotspot 和 live-path 的前提下，把热点治理从“文档约束”推进为“可合并、可回滚、可验收的 15 个 PR 波次”。

**Architecture:** 先收紧 merge gate，再为每个热点补“测试锁”，最后做“薄 façade + 明确边界 + 新模块承接”拆分。执行顺序以文末 `Merge Order` 为准，固定为 `Guardrails -> Crawler -> Crawler Pipeline -> Parser -> TG Share Entry -> Forward Bridge -> Dedup Factory -> Cloak Backend`；Task 编号保留原始主线连续性，Top 20 深读新增波次增补在文末。跨波次排队和下一轮扩展治理项统一转移到独立文档 `docs/superpowers/plans/2026-04-06-hotspot-governance-overall-roadmap.md`。

**Tech Stack:** Python 3.12, FastAPI, pytest, Ruff, pyright, repo-local guardrails scripts
**Execution Environment:** 先在仓库根目录准备开发环境：`python3.12 -m venv .venv && source .venv/bin/activate && python -m pip install -r requirements/requirements-dev.txt`。下文默认命令都在该环境中执行。

---

## Baseline

- 仓库当前约 `807` 个 Python 文件、约 `148168` 行 Python 代码。
- `tools/baselines/broad_exception_paths.txt` 当前有 `298` 条 broad-exception 基线。
- 现有热点一手量化信号：
  - `services/crawler/usecases.py`：`1063` 行、`12` 处 broad catch。
  - `tg_bot/common/parser.py::parse_incoming_text`：`338` 行、复杂度 `66`。
  - `tg_bot/common/parser_share.py::_extract_valid_share_urls`：`232` 行、文件内 `20` 处 broad catch。
  - `forward_bridge/subscriptions_tasks.py::_create_mediahelp_sub_task_impl`：`531` 行、复杂度 `50`。
  - `services/dedup/factory.py`：`513` 行、`17` 处 broad catch。
- 已有治理资产并不弱：`.github/workflows/ci.yml`、`.pre-commit-config.yaml`、`tools/check_modularity.py`、`tools/check_layering.py`、`tools/scan_swallowed_exceptions.py`、`tests/contract/test_no_broad_exception_outside_boundaries.py`、`docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md` 都已存在。
- 当前最大流程缺口：
  - `docs/**` / `*.md` 改动会绕过 PR workflow。
  - broad-exception contract 存在，但还没进现行 PR contract gate。
  - `tools/check_layering_imports.py` 已有脚本，但没接进 CI / pre-commit。

## Top 20 Deep-Read Delta

- 新晋主计划热点：
  - `crawler/pipeline/run_job.py`：从 crawler 子模块上升为独立治理波次，重点是阶段编排、游标一致性、失败回滚语义。
  - `tg_bot/features/share/callbacks.py`：从 share 辅助热点上升为主计划，必须与 `tg_bot/app/router.py`、`tg_bot/features/share/resolve_no_tmdb.py` 作为同一 `TG 分享入口` 簇治理。
  - `web_access/executors/stealth_backends/cloak_backend.py`：从 deferred candidate 上升为主计划，不能继续放到下一轮。
- 现有阶段必须扩围：
  - `Parser` 波次必须显式覆盖 `tg_bot/app/parse_urls.py`，把 `telegra`、离线直达、`HDHive` 辅助入口都纳入 corpus 和 split 范围。
  - `Crawler` 主线之外，需要单列 `crawler/pipeline/run_job.py` 的测试锁与拆分波次，避免 `services/crawler/usecases.py` 变薄后，编排泥球转移到 pipeline。
- `TG 分享入口` 结论：
  - `tg_bot/app/router.py`、`tg_bot/features/share/resolve_no_tmdb.py`、`tg_bot/features/share/callbacks.py` 共享一条提交流程与订阅回流链路，必须成簇治理，不能各拆各的。
  - `tg_bot/common/parser_share.py` 仍算 parser helper 级热点，保持并入 parser 波次，不单独插队。
- 二级观察结论：
  - `application/usecases/share_resolver/tmdb_lookup_parts.py`、`application/usecases/share_resolver/flow_candidate_helpers.py` 继续挂在既有 `share_resolver / TMDB` 热点簇下，不单开新阶段。
  - `tg_bot/features/crawler/handlers.py`、`tg_bot/features/mediahelp/handlers.py`、`tg_bot/app/dispatcher.py`、`tg_bot/app/handlers_cloud115.py`、`services/dashboard/usecases.py` 维持 backlog/watchlist 管理。
- 护栏盲区必须入账：
  - 当前 broad-exception contract 的扫描根只覆盖 `services/`、`application/usecases/`、`web_access/executors/`，对 `tg_bot/app/*` 与 `core/*` 仍是盲区。
  - 本轮不强行扩大扫描面，但必须在 `docs/GOVERNANCE_LEDGER.md` / 相关治理文档里明确记录这个限制，避免出现“contract 绿了就等于全仓干净”的误判。

## Gate Persistence Rule

- `Task 1` 不只负责把治理 gate 接进 PR，还要建立 promoted hotspot registry，把以下热点纳入 repo-local strict hotspot bundle / 台账追踪：
  - `services/crawler/usecases.py`
  - `crawler/pipeline/run_job.py`
  - `tg_bot/common/parser.py`
  - `tg_bot/common/parser_share.py`
  - `tg_bot/app/parse_urls.py`
  - `tg_bot/app/router.py`
  - `tg_bot/features/share/callbacks.py`
  - `tg_bot/features/share/resolve_no_tmdb.py`
  - `forward_bridge/subscriptions_tasks.py`
  - `services/dedup/factory.py`
  - `web_access/executors/stealth_backends/cloak_backend.py`
- promoted hotspot 在对应拆分波次完成前可以先以 advisory / baseline 方式挂账，但不能游离在 CI / pre-commit / ledger 之外。
- 每个“拆分类 PR”（`PR-G3`、`PR-G5`、`PR-G7`、`PR-G9`、`PR-G11`、`PR-G13`、`PR-G15`）都必须同步刷新 strict hotspot bundle 与治理台账，把对应热点从 advisory 提升为 hard-fail 或等价强约束，避免治理完成后下一轮回潮。

## File Map

- Modify: `.github/workflows/ci.yml`
- Modify: `.pre-commit-config.yaml`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/MODULE_STRUCTURE.md`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Modify: `tests/contract/test_docs_compat_ledger_consistency.py`
- Modify: `tests/unit/test_crawler_usecases_pr3.py`
- Modify: `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- Create: `tests/integration/test_crawler_admin_degraded_paths.py`
- Modify: `tests/unit/crawler/test_run_job_pr3.py`
- Modify: `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
- Create: `tests/integration/test_crawler_pipeline_consistency.py`
- Modify: `services/crawler/usecases.py`
- Modify: `admin/routes_crawler.py`
- Modify: `services/crawler/config_handlers.py`
- Modify: `services/crawler/plan_handlers.py`
- Modify: `services/crawler/run_handlers.py`
- Modify: `services/crawler/item_handlers.py`
- Modify: `services/crawler/subscription_handlers.py`
- Modify: `crawler/pipeline/run_job.py`
- Create: `tests/unit/test_crawler_usecases_split_guard.py`
- Modify: `crawler/pipeline/job_prepare_flow.py`
- Modify: `crawler/pipeline/job_persist_flow.py`
- Modify: `crawler/pipeline/job_finalize_flow.py`
- Create: `crawler/pipeline/job_cursor_state.py`
- Create: `crawler/pipeline/job_stage_runtime.py`
- Create: `services/crawler/config_service.py`
- Create: `services/crawler/runtime_bootstrap.py`
- Create: `services/crawler/status_service.py`
- Create: `services/crawler/handler_context.py`
- Modify: `tests/unit/test_share115_parse.py`
- Modify: `tests/unit/test_hint_text_raw_and_tv_hint.py`
- Modify: `tests/unit/test_tg_link_routing_policy_v8.py`
- Modify: `tests/unit/test_common_parser_live_offline_helper_pr117.py`
- Modify: `tests/unit/test_common_parser_live_hdhive_helper_pr112.py`
- Modify: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
- Create: `tests/contract/test_parser_inbound_corpus_contract.py`
- Create: `tests/property/test_parser_share_urls_properties.py`
- Create: `tests/fixtures/parser_inbound_cases.json`
- Modify: `tg_bot/common/parser.py`
- Modify: `tg_bot/common/parser_share.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/app/parse_urls.py`
- Create: `tg_bot/common/inbound_message.py`
- Create: `tg_bot/common/message_normalizer.py`
- Create: `tg_bot/common/command_parser.py`
- Create: `tg_bot/common/share_url_resolver.py`
- Create: `tg_bot/common/url_classifier.py`
- Create: `tg_bot/common/hint_extractor.py`
- Modify: `tests/unit/test_share_callbacks_pr2.py`
- Create: `tests/unit/test_tg_share_entry_workflow.py`
- Create: `tests/integration/test_tg_share_entry_flow.py`
- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/share/resolve_no_tmdb.py`
- Create: `tg_bot/features/share/share_submit_workflow.py`
- Create: `tg_bot/features/share/share_subscription_gateway.py`
- Create: `tg_bot/features/share/share_entry_context.py`
- Modify: `tests/unit/test_forward_bridge_route_delegation_prb.py`
- Create: `tests/unit/test_forward_bridge_subscription_workflow.py`
- Create: `tests/integration/test_forward_bridge_subscription_flow.py`
- Modify: `forward_bridge/subscription_api.py`
- Modify: `forward_bridge/routes.py`
- Modify: `forward_bridge/jobs.py`
- Modify: `forward_bridge/routes_subscription.py`
- Modify: `forward_bridge/subscriptions_tasks.py`
- Modify: `forward_bridge/subscriptions_core.py`
- Modify: `forward_bridge/subscriptions.py`
- Create: `forward_bridge/payload_normalizer.py`
- Create: `forward_bridge/mediahelp_gateway.py`
- Create: `forward_bridge/subscription_repo.py`
- Create: `forward_bridge/subscription_events.py`
- Create: `forward_bridge/subscription_workflow.py`
- Modify: `tests/unit/test_scanner_sources_refactor.py`
- Create: `tests/unit/test_dedup_factory_lifecycle.py`
- Create: `tests/integration/test_dedup_factory_consumers.py`
- Modify: `services/dedup/factory.py`
- Modify: `services/dedup/api/config.py`
- Modify: `services/dedup/api/scan.py`
- Modify: `services/dedup/api/sources.py`
- Create: `services/dedup/config_provider.py`
- Create: `services/dedup/client_registry.py`
- Create: `services/dedup/cloud115_gateway.py`
- Create: `services/dedup/emby_gateway.py`
- Create: `services/dedup/bootstrap.py`
- Modify: `tests/unit/web_access/test_stealth_backends.py`
- Modify: `tests/unit/web_access/test_cloak_backend_pr3.py`
- Create: `tests/integration/test_web_access_cloak_backend_flow.py`
- Modify: `web_access/executors/stealth_backends/cloak_backend.py`
- Modify: `web_access/executors/stealth_backends/cloak_support.py`
- Create: `web_access/executors/stealth_backends/cloak_navigation.py`
- Create: `web_access/executors/stealth_backends/cloak_challenge_state.py`
- Create: `web_access/executors/stealth_backends/cloak_session_runtime.py`

### Task 1: PR-G1 Guardrails 收紧

**Files:**
- Modify: `.github/workflows/ci.yml`
- Modify: `.pre-commit-config.yaml`
- Modify: `docs/CI_LAYERED_STRATEGY.md`
- Modify: `docs/GOVERNANCE_LEDGER.md`
- Modify: `docs/MODULE_STRUCTURE.md`
- Modify: `tests/contract/test_governance_guardrails_contract.py`
- Modify: `tests/contract/test_docs_compat_ledger_consistency.py`

- [ ] **Step 1: 先补失败 contract，锁住新门禁要求**

```python
def test_ci_contract_gate_includes_broad_exception_contract() -> None:
    text = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "tests/contract/test_no_broad_exception_outside_boundaries.py" in text


def test_pre_commit_includes_check_layering_imports() -> None:
    text = Path(".pre-commit-config.yaml").read_text(encoding="utf-8")
    assert "check-layering-imports" in text


def test_governance_docs_do_not_bypass_pr_gate() -> None:
    text = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "docs/GOVERNANCE_LEDGER.md" not in text.split("paths-ignore:")[-1]
    assert "docs/CI_LAYERED_STRATEGY.md" not in text.split("paths-ignore:")[-1]


def test_governance_docs_flip_change_detection_and_job_conditions() -> None:
    text = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "docs_only" in text
    assert "ci_files" in text or "governance_docs" in text
    assert "tests_fast" in text
    assert "contract" in text


def test_promoted_hotspots_are_registered_for_persistent_tracking() -> None:
    text = Path("docs/GOVERNANCE_LEDGER.md").read_text(encoding="utf-8")
    assert "crawler/pipeline/run_job.py" in text
    assert "tg_bot/app/parse_urls.py" in text
    assert "tg_bot/app/router.py" in text
    assert "tg_bot/features/share/callbacks.py" in text
    assert "tg_bot/features/share/resolve_no_tmdb.py" in text
    assert "web_access/executors/stealth_backends/cloak_backend.py" in text
```

- [ ] **Step 2: 跑定向 contract，确认当前会红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_governance_guardrails_contract.py tests/contract/test_docs_compat_ledger_consistency.py`
Expected: FAIL，原因应指向缺少 `broad-exception contract` 或 `check_layering_imports` 接线。

- [ ] **Step 3: 更新 CI / pre-commit / docs**

要求：
- `docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/MODULE_STRUCTURE.md` 变更不能再绕过治理 gate。
- 不能只改 `paths-ignore`；还要一并改 `docs_only` 判定，让治理文档变更能跑 PR contract step。
- 不能只改 `paths-ignore`；还要一并改 change-detection 输出与 `tests_fast` / contract job 的 `if` 条件。治理文档改动至少要让 `ci_files=true` 或等价的 `governance_docs=true`，保证 PR contract step 真的会跑。
- PR contract step 增加 `tests/contract/test_no_broad_exception_outside_boundaries.py`。
- `lint` 与 `pre-commit` 都要接入 `tools.check_layering_imports.py`。
- promoted hotspot registry 要落到 `docs/GOVERNANCE_LEDGER.md` / `docs/MODULE_STRUCTURE.md` 等可追踪位置，并把 `crawler/pipeline/run_job.py`、`tg_bot/app/parse_urls.py`、`tg_bot/app/router.py`、`tg_bot/features/share/callbacks.py`、`tg_bot/features/share/resolve_no_tmdb.py`、`web_access/executors/stealth_backends/cloak_backend.py` 纳入 repo-local strict hotspot bundle；未完成拆分前允许 advisory / baseline，完成拆分后切到 hard-fail。
- 不要把 `tools.run_guardrails` 整包塞进 PR gate；只接明确、稳定、不会误伤工作树洁净度的子检查。
- 在 `docs/GOVERNANCE_LEDGER.md` 或等价治理文档里明确记录 broad-exception contract 目前仍未覆盖 `tg_bot/app/*` 与 `core/*`，把盲区先入账，再决定下一轮是否扩扫描根。

- [ ] **Step 4: 复跑 Guardrails 定向验证**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_governance_guardrails_contract.py tests/contract/test_docs_compat_ledger_consistency.py tests/contract/test_no_broad_exception_outside_boundaries.py`
Expected: PASS

- [ ] **Step 5: 跑静态护栏命令**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_layering_imports`
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add .github/workflows/ci.yml .pre-commit-config.yaml docs/CI_LAYERED_STRATEGY.md docs/GOVERNANCE_LEDGER.md docs/MODULE_STRUCTURE.md tests/contract/test_governance_guardrails_contract.py tests/contract/test_docs_compat_ledger_consistency.py
git commit -m "ci(governance): 收紧热点治理门禁"
```

### Task 2: PR-G2 Crawler 治理前测试加固

**Files:**
- Modify: `tests/unit/test_crawler_usecases_pr3.py`
- Modify: `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- Create: `tests/integration/test_crawler_admin_degraded_paths.py`
- Modify: `services/crawler/usecases.py`（仅允许为了测试 seam 做最小调整）

- [ ] **Step 1: 写失败测试，补齐 Crawler IO / degraded 面**

补的场景至少包括：
- `overrides JSON` 损坏时回退空配置。
- `_write_overrides` 写失败时保留明确错误语义。
- `_get_pool` lazy-init / DDL 失败时不把状态接口整崩。
- `web_access report` 文件缺失或坏 JSON 时走 degraded fallback。

- [ ] **Step 2: 跑定向测试确认会红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_usecases_pr3.py tests/unit/crawler/test_crawler_usecases_config_migration.py tests/integration/test_crawler_admin_degraded_paths.py`
Expected: FAIL

- [ ] **Step 3: 只做最小实现修补，不提前大拆**

要求：
- 允许补 seam、提纯 helper、修正明确 bug。
- 禁止在这个 PR 里大面积搬模块。
- 保持 `CrawlerAdminUsecase` 对外返回 shape 不变。

- [ ] **Step 4: 复跑 Crawler 定向测试**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_usecases_pr3.py tests/unit/crawler/test_crawler_usecases_config_migration.py tests/integration/test_crawler_admin_degraded_paths.py`
Expected: PASS

- [ ] **Step 5: 跑 strict hotspot 静态检查**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths services/crawler/usecases.py`
Expected: 若仍有历史债，可暂存；但不得新增复杂度/体积回归。

- [ ] **Step 6: 提交**

```bash
git add tests/unit/test_crawler_usecases_pr3.py tests/unit/crawler/test_crawler_usecases_config_migration.py tests/integration/test_crawler_admin_degraded_paths.py services/crawler/usecases.py
git commit -m "test(crawler): 补齐治理前降级与 IO 行为锁"
```

### Task 3: PR-G3 Crawler 薄 Façade 拆分

**Files:**
- Modify: `services/crawler/usecases.py`
- Modify: `admin/routes_crawler.py`
- Modify: `services/crawler/config_handlers.py`
- Modify: `services/crawler/plan_handlers.py`
- Modify: `services/crawler/run_handlers.py`
- Modify: `services/crawler/item_handlers.py`
- Modify: `services/crawler/subscription_handlers.py`
- Create: `tests/unit/test_crawler_usecases_split_guard.py`
- Create: `services/crawler/config_service.py`
- Create: `services/crawler/runtime_bootstrap.py`
- Create: `services/crawler/status_service.py`
- Create: `services/crawler/handler_context.py`

- [ ] **Step 1: 先写结构性回归测试**

Create: `tests/unit/test_crawler_usecases_split_guard.py`

```python
def test_crawler_usecases_keeps_thin_facade() -> None:
    text = Path("services/crawler/usecases.py").read_text(encoding="utf-8")
    assert "from services.crawler.config_service import" in text
    assert "class CrawlerHandlerContext" in Path("services/crawler/handler_context.py").read_text(encoding="utf-8")
```

- [ ] **Step 2: 让 `usecases.py` 退回 façade**

要求：
- 配置读取与合并逻辑迁到 `config_service.py`。
- 运行时 pool / health / circuit 相关逻辑迁到 `runtime_bootstrap.py` 与 `status_service.py`。
- 把 dict-of-callables 依赖包替换成 typed `CrawlerHandlerContext`。
- `config_handlers.py`、`plan_handlers.py`、`run_handlers.py`、`item_handlers.py`、`subscription_handlers.py` 同步改成显式吃 `CrawlerHandlerContext` 或明确 typed 依赖。
- 保留 `CrawlerAdminUsecase`、`admin/routes_crawler.py` 的外部 URL / response shape。

- [ ] **Step 3: 复跑 Crawler 行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_crawler_usecases_pr3.py tests/unit/test_crawler_admin_handlers_pr10.py tests/unit/test_crawler_admin_chains_pr123.py tests/unit/test_crawler_runs_endpoints_pr2.py tests/integration/test_crawler_admin_degraded_paths.py`
Expected: PASS

- [ ] **Step 4: 跑 strict hotspot 与定向 lint**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths services/crawler/usecases.py services/crawler/config_service.py services/crawler/runtime_bootstrap.py services/crawler/status_service.py`
Expected: PASS
- 同步更新 repo-local strict hotspot bundle / `docs/GOVERNANCE_LEDGER.md`，把 `services/crawler/usecases.py` 从“热点入账”推进到稳定 hard-fail 约束。

- [ ] **Step 5: 提交**

```bash
git add services/crawler/usecases.py admin/routes_crawler.py services/crawler/config_handlers.py services/crawler/plan_handlers.py services/crawler/run_handlers.py services/crawler/item_handlers.py services/crawler/subscription_handlers.py services/crawler/config_service.py services/crawler/runtime_bootstrap.py services/crawler/status_service.py services/crawler/handler_context.py tests/unit/test_crawler_usecases_split_guard.py
git commit -m "refactor(crawler): 收薄 admin usecase 热点"
```

### Task 4: PR-G4 Parser 语料与契约锁定

**Files:**
- Modify: `tests/unit/test_share115_parse.py`
- Modify: `tests/unit/test_hint_text_raw_and_tv_hint.py`
- Modify: `tests/unit/test_tg_link_routing_policy_v8.py`
- Modify: `tests/unit/test_common_parser_live_offline_helper_pr117.py`
- Modify: `tests/unit/test_common_parser_live_hdhive_helper_pr112.py`
- Modify: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
- Create: `tests/contract/test_parser_inbound_corpus_contract.py`
- Create: `tests/property/test_parser_share_urls_properties.py`
- Create: `tests/fixtures/parser_inbound_cases.json`

- [ ] **Step 1: 先建 parser corpus**

语料至少覆盖：
- 多行分享链接 + 提取码配对
- `hnpassportapi` redirect 解包
- token-only / bare share code
- `wp_path_id`
- `season / tmdb_id / hint_text_raw`
- `telegra` 页面解包后的分享入口
- `HDHive` 辅助入口与 hint 提取
- 离线直达 / `parse_urls.py` 旁路入口
- `http_other_ctx`
- plain-text fallback

- [ ] **Step 2: 先让 corpus contract 失败**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_parser_inbound_corpus_contract.py tests/property/test_parser_share_urls_properties.py`
Expected: FAIL

- [ ] **Step 3: 只冻结行为，不顺手大改 parser 结构**

规则：
- 当前 PR 只修明显错误或补齐缺失样本。
- `tg_bot/app/parse_urls.py` 的 `telegra` / 离线 / `HDHive` 旁路行为要以语料方式冻结，不能留到拆分 PR 再“顺手改”。
- 如果发现争议行为，先在 corpus 里写明“当前行为”与“目标行为”，把语义分离到后续重构 PR。

- [ ] **Step 4: 复跑 parser 行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_tg_link_routing_policy_v8.py tests/unit/test_common_parser_live_offline_helper_pr117.py tests/unit/test_common_parser_live_hdhive_helper_pr112.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py tests/contract/test_parser_inbound_corpus_contract.py tests/property/test_parser_share_urls_properties.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_tg_link_routing_policy_v8.py tests/unit/test_common_parser_live_offline_helper_pr117.py tests/unit/test_common_parser_live_hdhive_helper_pr112.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py tests/contract/test_parser_inbound_corpus_contract.py tests/property/test_parser_share_urls_properties.py tests/fixtures/parser_inbound_cases.json
git commit -m "test(parser): 冻结入站解析语料契约"
```

### Task 5: PR-G5 Parser 模块化拆分

**Files:**
- Modify: `tg_bot/common/parser.py`
- Modify: `tg_bot/common/parser_share.py`
- Modify: `tg_bot/app/dispatch_message.py`
- Modify: `tg_bot/app/parse_urls.py`
- Modify: `tests/unit/test_common_parser_live_offline_helper_pr117.py`
- Modify: `tests/unit/test_common_parser_live_hdhive_helper_pr112.py`
- Modify: `tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py`
- Create: `tg_bot/common/inbound_message.py`
- Create: `tg_bot/common/message_normalizer.py`
- Create: `tg_bot/common/command_parser.py`
- Create: `tg_bot/common/share_url_resolver.py`
- Create: `tg_bot/common/url_classifier.py`
- Create: `tg_bot/common/hint_extractor.py`

- [ ] **Step 1: 维持 `parse_incoming_text` 作为稳定入口**

要求：
- `parser.py` 只做组装与兼容导出。
- 新逻辑分别进入 `MessageNormalizer`、`CommandParser`、`ShareUrlResolver`、`UrlClassifier`、`HintExtractor`。
- `tg_bot/app/parse_urls.py` 必须显式退回 side-entry façade，`telegra`、离线直达、`HDHive` 相关 helper 不允许继续糊在单函数里。
- 纯规则 helper 禁止继续 broad catch；边界 catch 只留在真正需要容错的 resolver/gateway。

- [ ] **Step 2: 用现有 corpus 测试驱动拆分**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_parser_inbound_corpus_contract.py tests/unit/test_common_parser_live_share_helpers_pr116.py tests/unit/test_common_parser_share_live_helpers_pr119.py tests/unit/test_common_parser_live_offline_helper_pr117.py tests/unit/test_common_parser_live_hdhive_helper_pr112.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py tests/unit/test_app_dispatch_message_live_parser_pr121.py`
Expected: 先红后绿

- [ ] **Step 3: 跑 parser 全套定向回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share115_parse.py tests/unit/test_hint_text_raw_and_tv_hint.py tests/unit/test_tg_link_routing_policy_v8.py tests/unit/test_common_parser_live_offline_helper_pr117.py tests/unit/test_common_parser_live_hdhive_helper_pr112.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py tests/contract/test_parser_inbound_corpus_contract.py tests/property/test_parser_share_urls_properties.py`
Expected: PASS

- [ ] **Step 4: 跑热点静态门禁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/common/parser.py tg_bot/common/parser_share.py tg_bot/app/parse_urls.py`
Expected: `parse_incoming_text`、`_extract_valid_share_urls`、`_resolve_telegra_share_urls` 明显收缩，不再是单函数大泥球。
- 同步刷新 strict hotspot bundle / 台账，把 `tg_bot/app/parse_urls.py` 和 parser 主入口一起纳入持续 hard-fail 约束。

- [ ] **Step 5: 提交**

```bash
git add tg_bot/common/parser.py tg_bot/common/parser_share.py tg_bot/app/dispatch_message.py tg_bot/app/parse_urls.py tests/unit/test_common_parser_live_offline_helper_pr117.py tests/unit/test_common_parser_live_hdhive_helper_pr112.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py tg_bot/common/inbound_message.py tg_bot/common/message_normalizer.py tg_bot/common/command_parser.py tg_bot/common/share_url_resolver.py tg_bot/common/url_classifier.py tg_bot/common/hint_extractor.py
git commit -m "refactor(parser): 拆分入站解析主流程"
```

### Task 6: PR-G6 Forward Bridge Workflow 行为锁

**Files:**
- Modify: `tests/unit/test_forward_bridge_route_delegation_prb.py`
- Create: `tests/unit/test_forward_bridge_subscription_workflow.py`
- Create: `tests/integration/test_forward_bridge_subscription_flow.py`
- Modify: `forward_bridge/subscription_api.py`
- Modify: `forward_bridge/subscriptions_tasks.py`

- [ ] **Step 1: 先把 workflow 当被测对象，而不是只测 route 壳**

至少覆盖：
- invalid `tmdbid`
- 已存在订阅
- 全季订阅
- 补季更新
- `400 duplicate`
- 非 `200`
- 非 JSON
- metadata fallback
- unsubscribe with season
- unsubscribe all

- [ ] **Step 2: 跑定向测试确认当前缺口会暴露**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_subscription_workflow.py tests/integration/test_forward_bridge_subscription_flow.py`
Expected: FAIL

- [ ] **Step 3: 只加 seam / observability，不提前拆 workflow**

要求：
- 允许补 `subscription_api.py` 的 payload 规范化 seam。
- 允许把难 mock 的请求/缓存/通知入口包到 helper。
- 禁止这个 PR 顺手把 `subscriptions_tasks.py` 大拆。

- [ ] **Step 4: 复跑 Forward Bridge 定向回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_route_delegation_prb.py tests/unit/test_forward_bridge_subscription_workflow.py tests/integration/test_forward_bridge_subscription_flow.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/unit/test_forward_bridge_route_delegation_prb.py tests/unit/test_forward_bridge_subscription_workflow.py tests/integration/test_forward_bridge_subscription_flow.py forward_bridge/subscription_api.py forward_bridge/subscriptions_tasks.py
git commit -m "test(forward_bridge): 补齐订阅工作流行为锁"
```

### Task 7: PR-G7 Forward Bridge Workflow 拆分

**Files:**
- Modify: `forward_bridge/subscription_api.py`
- Modify: `forward_bridge/routes.py`
- Modify: `forward_bridge/jobs.py`
- Modify: `forward_bridge/routes_subscription.py`
- Modify: `forward_bridge/subscriptions_tasks.py`
- Modify: `forward_bridge/subscriptions_core.py`
- Modify: `forward_bridge/subscriptions.py`
- Create: `forward_bridge/payload_normalizer.py`
- Create: `forward_bridge/mediahelp_gateway.py`
- Create: `forward_bridge/subscription_repo.py`
- Create: `forward_bridge/subscription_events.py`
- Create: `forward_bridge/subscription_workflow.py`

- [ ] **Step 1: 固定 `subscription_api.py` 为唯一稳定入口**

规则：
- 新代码禁止再直接 import `subscriptions_tasks` / `subscriptions_core` 承担业务主链。
- `routes.py`、`jobs.py`、`routes_subscription.py` 同步改走 `subscription_api.py` / `subscription_workflow.py`，不再直接绕回旧 surface。
- `subscriptions.py` 只保留 compat façade，不再吸入新逻辑。

- [ ] **Step 2: 把 `_create_mediahelp_sub_task_impl` 切到 workflow**

拆分边界：
- `PayloadNormalizer`
- `MediaHelpGateway`
- `SubscriptionRepo`
- `SubscriptionEvents`
- `SubscriptionWorkflow`

- [ ] **Step 3: 复跑行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_forward_bridge_route_split.py tests/unit/test_forward_bridge_route_delegation_prb.py tests/unit/test_forward_bridge_subscription_workflow.py tests/integration/test_forward_bridge_subscription_flow.py tests/property/test_forward_properties.py`
Expected: PASS

- [ ] **Step 4: 跑热点静态门禁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths forward_bridge/subscriptions_tasks.py forward_bridge/subscription_workflow.py`
Expected: `_create_mediahelp_sub_task_impl` 不再维持 500+ 行单函数。
- 同步刷新 strict hotspot bundle / 台账，把 `forward_bridge/subscriptions_tasks.py` 的治理结果固化到后续 PR merge gate。

- [ ] **Step 5: 提交**

```bash
git add forward_bridge/subscription_api.py forward_bridge/routes.py forward_bridge/jobs.py forward_bridge/routes_subscription.py forward_bridge/subscriptions_tasks.py forward_bridge/subscriptions_core.py forward_bridge/subscriptions.py forward_bridge/payload_normalizer.py forward_bridge/mediahelp_gateway.py forward_bridge/subscription_repo.py forward_bridge/subscription_events.py forward_bridge/subscription_workflow.py
git commit -m "refactor(forward_bridge): 收口订阅工作流与兼容层"
```

### Task 8: PR-G8 Dedup Factory 生命周期行为锁

**Files:**
- Modify: `tests/unit/test_scanner_sources_refactor.py`
- Create: `tests/unit/test_dedup_factory_lifecycle.py`
- Create: `tests/integration/test_dedup_factory_consumers.py`
- Modify: `services/dedup/factory.py`

- [ ] **Step 1: 先补 factory 自身行为测试**

至少覆盖：
- `get_cloud115_client` 有配置 / 无配置
- `force_new`
- `reset`
- `Cloud115ClientAdapter` 异常降级
- `EmbySpaceOps` 部分失败返回默认值
- consumer 真正拿到 registry 生命周期产物

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_dedup_factory_lifecycle.py tests/integration/test_dedup_factory_consumers.py`
Expected: FAIL

- [ ] **Step 3: 只补 seam，不大拆**

要求：
- 可以增加 reset / registry seam。
- 禁止这个 PR 提前改 API consumer 结构。

- [ ] **Step 4: 复跑 Dedup Factory 定向回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_factory_lifecycle.py tests/integration/test_dedup_factory_consumers.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_factory_lifecycle.py tests/integration/test_dedup_factory_consumers.py services/dedup/factory.py
git commit -m "test(dedup): 补齐工厂生命周期行为锁"
```

### Task 9: PR-G9 Dedup Factory 退回真实工厂

**Files:**
- Modify: `services/dedup/factory.py`
- Modify: `services/dedup/api/config.py`
- Modify: `services/dedup/api/scan.py`
- Modify: `services/dedup/api/sources.py`
- Create: `services/dedup/config_provider.py`
- Create: `services/dedup/client_registry.py`
- Create: `services/dedup/cloud115_gateway.py`
- Create: `services/dedup/emby_gateway.py`
- Create: `services/dedup/bootstrap.py`

- [ ] **Step 1: API consumer 不再碰私有 helper**

规则：
- API 层禁止再 import `_get_cloud115_cookie`、`_get_emby_config` 等私有 helper。
- API 层禁止再直调 `_get_http_client()`、`_get_libraries()` 之类 `_` 方法。

- [ ] **Step 2: 拆成配置、注册表、gateway、bootstrap**

目标：
- `config_provider.py`：只负责配置读取。
- `client_registry.py`：只负责单例 / 生命周期。
- `cloud115_gateway.py` / `emby_gateway.py`：只负责外部能力封装。
- `bootstrap.py`：只负责装配。
- `factory.py`：退回薄兼容入口。

- [ ] **Step 3: 复跑行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_scanner_sources_refactor.py tests/unit/test_dedup_factory_lifecycle.py tests/integration/test_dedup_factory_consumers.py tests/property/test_dedup_api.py`
Expected: PASS

- [ ] **Step 4: 跑定向静态门禁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths services/dedup/factory.py services/dedup/client_registry.py services/dedup/cloud115_gateway.py services/dedup/emby_gateway.py`
Expected: PASS
- 同步刷新 strict hotspot bundle / 台账，把 `services/dedup/factory.py` 从人工检查升级为持续 hard-fail 约束。

- [ ] **Step 5: 提交**

```bash
git add services/dedup/factory.py services/dedup/api/config.py services/dedup/api/scan.py services/dedup/api/sources.py services/dedup/config_provider.py services/dedup/client_registry.py services/dedup/cloud115_gateway.py services/dedup/emby_gateway.py services/dedup/bootstrap.py
git commit -m "refactor(dedup): 收口工厂与外部依赖边界"
```

### Task 10: PR-G10 Crawler Pipeline 编排行为锁

**Files:**
- Modify: `tests/unit/crawler/test_run_job_pr3.py`
- Modify: `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
- Create: `tests/integration/test_crawler_pipeline_consistency.py`
- Modify: `crawler/pipeline/run_job.py`（仅允许为了测试 seam / observability 做最小调整）

- [ ] **Step 1: 先补 pipeline 行为测试**

至少覆盖：
- stage 顺序固定，不允许 `prepare / persist / finalize` 串线。
- cursor 写入失败时不能伪装整条 job 成功。
- partial item failure 与 finalize failure 要保留可观测状态，而不是被 broad catch 吃平。
- 重试同一 job 时，已有阶段产物与游标状态要满足幂等 / 一致性约束。

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py`
Expected: FAIL

- [ ] **Step 3: 只补 seam，不提前拆编排层**

要求：
- 允许增加 stage trace、cursor snapshot、错误分类 seam。
- 禁止这个 PR 顺手把 `run_job.py` 拆成一堆新模块。
- 保持现有 crawler pipeline 对调度方的调用入口与返回语义兼容。

- [ ] **Step 4: 复跑 pipeline 行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py`
Expected: PASS

- [ ] **Step 5: 跑热点静态检查**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths crawler/pipeline/run_job.py`
Expected: 若仍有历史债可暂存，但不得新增复杂度 / 体积回归。

- [ ] **Step 6: 提交**

```bash
git add tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py crawler/pipeline/run_job.py
git commit -m "test(crawler): 补齐 pipeline 编排行为锁"
```

### Task 11: PR-G11 Crawler Pipeline 薄编排拆分

**Files:**
- Modify: `crawler/pipeline/run_job.py`
- Modify: `crawler/pipeline/job_prepare_flow.py`
- Modify: `crawler/pipeline/job_persist_flow.py`
- Modify: `crawler/pipeline/job_finalize_flow.py`
- Create: `crawler/pipeline/job_cursor_state.py`
- Create: `crawler/pipeline/job_stage_runtime.py`

- [ ] **Step 1: 让 `run_job.py` 退回 orchestration façade**

要求：
- `run_job.py` 只保留阶段编排、依赖装配、兼容导出。
- 游标推进 / rollback 规则迁到 `job_cursor_state.py`。
- stage runtime / trace / fail-fast 判定迁到 `job_stage_runtime.py`。
- `job_prepare_flow.py`、`job_persist_flow.py`、`job_finalize_flow.py` 不再反向吸入编排细节。

- [ ] **Step 2: 用 Task 10 的行为锁驱动拆分**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py`
Expected: 先红后绿

- [ ] **Step 3: 跑 pipeline 定向回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/crawler/test_run_job_pr3.py tests/unit/crawler/test_run_job_stage_flow_pr11.py tests/integration/test_crawler_pipeline_consistency.py tests/contract/test_crawler_run_timeouts_contract.py`
Expected: PASS

- [ ] **Step 4: 跑热点静态门禁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths crawler/pipeline/run_job.py crawler/pipeline/job_cursor_state.py crawler/pipeline/job_stage_runtime.py`
Expected: `run_job.py` 不再承担游标管理、阶段失败语义和状态拼装三种职责。
- 同步刷新 strict hotspot bundle / 台账，把 `crawler/pipeline/run_job.py` 从 advisory 提升为持续 hard-fail 约束。

- [ ] **Step 5: 提交**

```bash
git add crawler/pipeline/run_job.py crawler/pipeline/job_prepare_flow.py crawler/pipeline/job_persist_flow.py crawler/pipeline/job_finalize_flow.py crawler/pipeline/job_cursor_state.py crawler/pipeline/job_stage_runtime.py
git commit -m "refactor(crawler): 收薄 pipeline 编排入口"
```

### Task 12: PR-G12 TG 分享入口行为锁

**Files:**
- Modify: `tests/unit/test_share_callbacks_pr2.py`
- Create: `tests/unit/test_tg_share_entry_workflow.py`
- Create: `tests/integration/test_tg_share_entry_flow.py`
- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/share/resolve_no_tmdb.py`

- [ ] **Step 1: 先把分享入口整条链路当被测对象**

至少覆盖：
- `router -> resolve_no_tmdb -> callbacks` 的提交流程。
- 已存在订阅 / 重复提交 / 缺少上下文时的回退语义。
- callback 确认、取消、重试时 pending state 与 UI 响应一致。
- 非 TMDB 路径与分享提交路径不能互相吞错、互相覆盖上下文。

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py`
Expected: FAIL

- [ ] **Step 3: 只补 seam / 状态可观测性，不提前大拆**

要求：
- 允许增加 callback payload 规范化、pending state seam、显式 workflow trace。
- 禁止这个 PR 顺手把 `callbacks.py`、`router.py`、`resolve_no_tmdb.py` 同时做结构性拆分。
- 保持 Telegram callback data、用户提示文案和外部入口兼容。

- [ ] **Step 4: 复跑 TG 分享入口行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py tests/unit/test_share_flow_pr6.py tests/unit/test_share_resolve_no_tmdb_direct_canonical_modules_pr251.py`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py tg_bot/features/share/callbacks.py tg_bot/app/router.py tg_bot/features/share/resolve_no_tmdb.py
git commit -m "test(share): 补齐 TG 分享入口行为锁"
```

### Task 13: PR-G13 TG 分享入口拆分

**Files:**
- Modify: `tg_bot/features/share/callbacks.py`
- Modify: `tg_bot/app/router.py`
- Modify: `tg_bot/features/share/resolve_no_tmdb.py`
- Create: `tg_bot/features/share/share_submit_workflow.py`
- Create: `tg_bot/features/share/share_subscription_gateway.py`
- Create: `tg_bot/features/share/share_entry_context.py`

- [ ] **Step 1: 固定 `router.py` 和 `callbacks.py` 为薄入口**

规则：
- `router.py` 只保留路由判定与入口分发，不再内联分享提交 workflow。
- `callbacks.py` 只保留 callback 解码、鉴权、兼容导出，不再独占提交流程和订阅回流。
- `resolve_no_tmdb.py` 退回无 TMDB 分支协调层，不再自己管理 pending state / callback state。

- [ ] **Step 2: 把提交流程收口到显式 workflow / gateway**

目标：
- `share_submit_workflow.py`：只负责分享提交主链。
- `share_subscription_gateway.py`：只负责订阅 / callback 交互。
- `share_entry_context.py`：只负责上下文、pending state、依赖装配。

- [ ] **Step 3: 复跑行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_callbacks_pr2.py tests/unit/test_tg_share_entry_workflow.py tests/integration/test_tg_share_entry_flow.py tests/unit/test_app_router_live_delegates_pr100.py tests/unit/test_app_router_direct_submodules_pr132.py`
Expected: PASS

- [ ] **Step 4: 跑热点静态门禁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/features/share/callbacks.py tg_bot/app/router.py tg_bot/features/share/resolve_no_tmdb.py tg_bot/features/share/share_submit_workflow.py`
Expected: `callbacks.py`、`router.py`、`resolve_no_tmdb.py` 不再共持分享入口主链职责。
- 同步刷新 strict hotspot bundle / 台账，把 `router.py`、`resolve_no_tmdb.py`、`callbacks.py` 作为同一簇持续纳入 hard-fail 约束。

- [ ] **Step 5: 提交**

```bash
git add tg_bot/features/share/callbacks.py tg_bot/app/router.py tg_bot/features/share/resolve_no_tmdb.py tg_bot/features/share/share_submit_workflow.py tg_bot/features/share/share_subscription_gateway.py tg_bot/features/share/share_entry_context.py
git commit -m "refactor(share): 收口 TG 分享入口工作流"
```

### Task 14: PR-G14 Cloak Backend 行为锁

**Files:**
- Modify: `tests/unit/web_access/test_stealth_backends.py`
- Modify: `tests/unit/web_access/test_cloak_backend_pr3.py`
- Create: `tests/integration/test_web_access_cloak_backend_flow.py`
- Modify: `web_access/executors/stealth_backends/cloak_backend.py`（仅允许为了测试 seam / observability 做最小调整）

- [ ] **Step 1: 先把 cloak challenge / navigation 真行为锁住**

至少覆盖：
- challenge 未解决时，不能伪装成功页继续返回 `ok`。
- session 创建失败、navigation 超时、state capture 缺失时，要保留明确错误语义。
- degraded fallback 只能在明确允许的站点 / 条件下触发，不能兜底吞掉 challenge。
- 结果对象要能区分 `challenge_blocked`、`navigation_failed`、`session_failed`、`content_empty`。

- [ ] **Step 2: 跑定向测试确认当前会红**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_stealth_backends.py tests/unit/web_access/test_cloak_backend_pr3.py tests/integration/test_web_access_cloak_backend_flow.py`
Expected: FAIL

- [ ] **Step 3: 只补 seam，不提前拆 backend**

要求：
- 允许增加 challenge state、session trace、state capture seam。
- 禁止这个 PR 顺手把 `cloak_backend.py` 全量拆模块。
- 保持 `stealth_backends` 对外选择逻辑和返回 shape 兼容。

- [ ] **Step 4: 复跑 Cloak 行为锁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_stealth_backends.py tests/unit/web_access/test_cloak_backend_pr3.py tests/integration/test_web_access_cloak_backend_flow.py`
Expected: PASS

- [ ] **Step 5: 跑热点静态检查**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths web_access/executors/stealth_backends/cloak_backend.py`
Expected: 若仍有历史债可暂存，但不得新增 broad catch / 复杂度回归。

- [ ] **Step 6: 提交**

```bash
git add tests/unit/web_access/test_stealth_backends.py tests/unit/web_access/test_cloak_backend_pr3.py tests/integration/test_web_access_cloak_backend_flow.py web_access/executors/stealth_backends/cloak_backend.py
git commit -m "test(web_access): 补齐 cloak backend 行为锁"
```

### Task 15: PR-G15 Cloak Backend 拆分

**Files:**
- Modify: `web_access/executors/stealth_backends/cloak_backend.py`
- Modify: `web_access/executors/stealth_backends/cloak_support.py`
- Create: `web_access/executors/stealth_backends/cloak_navigation.py`
- Create: `web_access/executors/stealth_backends/cloak_challenge_state.py`
- Create: `web_access/executors/stealth_backends/cloak_session_runtime.py`

- [ ] **Step 1: 固定 `cloak_backend.py` 为兼容 façade**

规则：
- `cloak_backend.py` 只保留 backend 装配、兼容导出、边界错误映射。
- challenge 状态判定迁到 `cloak_challenge_state.py`。
- browser session / async session 组装迁到 `cloak_session_runtime.py`。
- navigation / state capture / content 提取迁到 `cloak_navigation.py`。

- [ ] **Step 2: 用 Task 14 行为锁驱动拆分**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_stealth_backends.py tests/unit/web_access/test_cloak_backend_pr3.py tests/integration/test_web_access_cloak_backend_flow.py`
Expected: 先红后绿

- [ ] **Step 3: 跑 stealth backend 定向回归**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/web_access/test_stealth_backends.py tests/unit/web_access/test_cloak_backend_pr3.py tests/integration/test_web_access_cloak_backend_flow.py tests/unit/crawler/test_runtime_web_access_only.py`
Expected: PASS

- [ ] **Step 4: 跑热点静态门禁**

Run: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths web_access/executors/stealth_backends/cloak_backend.py web_access/executors/stealth_backends/cloak_navigation.py web_access/executors/stealth_backends/cloak_challenge_state.py web_access/executors/stealth_backends/cloak_session_runtime.py`
Expected: `cloak_backend.py` 不再同时承担 challenge 判定、session 创建、navigation 和状态抽取。
- 同步刷新 strict hotspot bundle / 台账，把 `web_access/executors/stealth_backends/cloak_backend.py` 从 advisory 提升为持续 hard-fail 约束。

- [ ] **Step 5: 提交**

```bash
git add web_access/executors/stealth_backends/cloak_backend.py web_access/executors/stealth_backends/cloak_support.py web_access/executors/stealth_backends/cloak_navigation.py web_access/executors/stealth_backends/cloak_challenge_state.py web_access/executors/stealth_backends/cloak_session_runtime.py
git commit -m "refactor(web_access): 收薄 cloak backend 入口"
```

## Related Roadmap

- 当前文档只负责主执行序列 `PR-G1` 到 `PR-G15`。
- 跨波次排队、下一轮扩展治理项、以及主波次之外的优先级关系，统一转移到：
  - `docs/superpowers/plans/2026-04-06-hotspot-governance-overall-roadmap.md`
- 如果要启动 `Cloud115 / Dispatcher / Infra / TMDB / Dashboard / HDHive / Logging` 这类下一轮治理项，应先在该路线图里确认排位，再单独起新的执行计划，不要直接把它们塞回本执行文档。

## Merge Order

1. `PR-G1` Guardrails
2. `PR-G2` Crawler tests
3. `PR-G3` Crawler split
4. `PR-G10` Crawler pipeline tests
5. `PR-G11` Crawler pipeline split
6. `PR-G4` Parser corpus
7. `PR-G5` Parser split
8. `PR-G12` TG share entry tests
9. `PR-G13` TG share entry split
10. `PR-G6` Forward Bridge tests
11. `PR-G7` Forward Bridge split
12. `PR-G8` Dedup tests
13. `PR-G9` Dedup split
14. `PR-G14` Cloak tests
15. `PR-G15` Cloak split

## Exit Criteria

- `docs/GOVERNANCE_LEDGER.md`、`docs/CI_LAYERED_STRATEGY.md`、`docs/MODULE_STRUCTURE.md` 的治理性改动不再绕过 PR gate。
- broad-exception contract 已进入 PR gate。
- broad-exception contract 对 `tg_bot/app/*`、`core/*` 的盲区已经被明确写入治理台账，不再制造“全仓已覆盖”的错觉。
- `services/crawler/usecases.py` 不再承担 God-module 角色。
- `crawler/pipeline/run_job.py` 不再承担万能编排器角色。
- `tg_bot/common/parser.py` 不再维持 300+ 行单函数主流程。
- `tg_bot/app/parse_urls.py` 不再维持 `telegra` / 离线 / `HDHive` 旁路 helper 大泥球。
- `tg_bot/app/router.py`、`tg_bot/features/share/resolve_no_tmdb.py`、`tg_bot/features/share/callbacks.py` 已按同一 `TG 分享入口` 簇治理并进入持续门禁。
- `tg_bot/features/share/callbacks.py` 不再独占分享提交 / 订阅回流主流程。
- `forward_bridge/subscriptions_tasks.py` 不再维持 500+ 行单函数 workflow。
- `services/dedup/factory.py` 不再被外围直接当 registry/gateway/lifecycle manager 使用。
- `web_access/executors/stealth_backends/cloak_backend.py` 不再允许 unresolved challenge 伪装成功页。
- 每个热点簇至少新增一组“治理前测试锁 + 治理后结构锁”。

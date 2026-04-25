# CI 分层执行策略（SubNotifyHub）

## 目标

在保证主干稳定的前提下，缩短 PR 反馈时间。

## 分层设计

### 1) PR Gate：`.github/workflows/ci.yml`

触发条件：

- `pull_request`
- `merge_group`

执行内容：

- 变更分类（基于 `git diff` 的内置检测，不依赖第三方 Action）
- `lint / format / compile`
- `tests/unit`（快速门禁）
- `tests/integration`（目标集成）
- `tools.check_modularity`（默认只扫描增量 Python 改动）
- `tools.check_layering --baseline`
- `tools.scan_swallowed_exceptions --changed-only`

说明：

- 文档类改动默认跳过测试。
- `lint / format / compile` 现在是全仓 `ruff check .` + `ruff format --check .`，不再只兜局部目录。
- changed-file detect 会把 `tools/baselines/broad_exception_paths.txt` 标成 `guardrail_truth_sources`，因此 broad-exception baseline-only 变更也会命中 `tests / unit-fast` 的 contract guardrail step；纯 docs-only PR 仍按现有策略跳过。若本地 Git 基线异常或命中条件不确定，必须做显式验证。
- `Run contract guardrail tests (PR gate)` 需要显式覆盖 `tests/contract/test_governance_guardrails_contract.py`、`tests/contract/test_hotspot_guardrails_phase2_contract.py`、`tests/contract/test_no_broad_exception_outside_boundaries.py`，把治理护栏同步和 broad-exception baseline 一起锁进现行 PR gate。
- 推荐将以下检查设为 Required：
  - `lint / format / compile`
  - `tests / unit-fast`
  - `tests / targeted-integration`

### 当前分类词表与累积验证规则

- 当前工程门禁统一使用 `docs-only`、`guardrail-truth-source-only`、`baseline-only`、`workflow-only`、`pre-commit-only`、`tests-only` 这套词表。
- 现行裁决不是先挑一个主标签拍板，而是按“触碰到的 truth-source surface 累积最低必跑验证”收口。
- changed-file detect 会显式识别 `.github/workflows/*`、`.pre-commit-config.yaml`、`tools/check_layering.py`、`tools/check_modularity.py`、`tools/scan_swallowed_exceptions.py`、`tools/baselines/*`、`tests/contract/*` 和受控 active docs surface，并统一汇总到 `guardrail_truth_sources`。
- `workflow-only`、`pre-commit-only`、`baseline-only`、`guardrail-truth-source-only` 这些分类描述的是命中的 truth-source surface，不是再额外挑一个“主标签”当裁决器。

### Layering truth source

`check_layering.py is the only active merge gate.`
`check_layering_imports.py stays offline until its rules match the live gate.`

## 本地提交护栏

推荐在本地启用 `pre-commit`，把最容易回归的静态问题挡在提交前：

```bash
.venv/bin/python -m pip install pre-commit
.venv/bin/pre-commit install
.venv/bin/pre-commit run --all-files
```

说明：

- 本地 hook 默认复用仓库内的 `.venv/bin/python`。
- `ruff` / `ruff-format` 也通过 local hook 复用仓库内的 `.venv/bin/ruff`，避免首次提交时再额外拉一套 pre-commit 隔离环境。
- `.venv/bin/...` 目前只是 repo-local hook 的过渡实现细节；现行约束是命令必须落在仓库自己的 `.venv` 里。若遇到 `本地环境异常`，先恢复 `.venv` / bootstrap，不允许临时降级到任意系统 Python。
- `scripts/dev_verify.sh` 是当前 repo-local 的单一本地验证入口；它的 canonical 口径是 `./.venv/bin/python3.12`，linked worktree 只能回落到同仓共享的 repo-local `.venv`，不允许回退到系统 Python。
- 本地 pre-commit 示例统一使用 `.venv/bin/pre-commit ...` 这种 repo-local 可执行口径；不要再把裸 `pre-commit ...` 当成现行入口。
- 首次启用前请先准备好项目开发环境（例如安装 `requirements/requirements-dev.txt` 并创建 `.venv`）。

当前本地 hook 会执行：

- `.venv/bin/ruff check --fix`
- `.venv/bin/ruff format`
- `PYTHONPATH=. .venv/bin/python -m compileall -q .`
- `PYTHONPATH=. .venv/bin/python -m tools.check_layering --baseline tools/baselines/check_layering.txt`
- `PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths <staged python files>`
- `PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths <strict hotspot bundle>`（仅当命中热点模块时触发）
- `PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions --paths <staged python files> --brief`

设计原则：

- `ruff` 与 `compileall` 负责基础代码质量与语法兜底。
- `check_layering` 负责阻止分层回归。
- `check_modularity` 只检查当前暂存的 Python 文件，避免把历史债整锅端到单次提交里。
- `check_modularity (strict hotspots)` 只盯高频回归热点；一旦碰这些模块，就强制把整组关联路径一起扫，防止“只改了入口，复杂度债躲在旁支里”。
- `scan_swallowed_exceptions` 只扫当前暂存的 Python 文件，优先阻止新增静默异常模式。

### Git 基线异常时的本地回退策略

如果你发现 `git status` 大面积 `??`、`git ls-files` 结果明显不对、或者 linked worktree 路径和 Git 元数据对不上，就别再拿 diff/staged 模式当真相源了。这属于 `Git 基线异常`，此时建议直接切到显式路径门禁：

- 遇到 `Git 基线异常` 时优先显式传 `--paths`，不要继续拿 diff / staged 模式当唯一依据。
- `PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths <strict hotspot bundle>`
- `PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions --brief --paths <显式目录>`
- 再配合定向 `pytest` / `contract` 测试确认 live path 没回归

一句人话：Git 基线都歪了，`changed-only` 只能当参考，不能当免死金牌。

## 本地热点治理

`tools.check_modularity` 默认只检查当前 Git diff 命中的 Python 文件，适合日常增量门禁。

对历史热点模块做定点治理时，使用显式路径模式，避免受当前 Git 基线是否干净影响：

```bash
PYTHONPATH=. .venv/bin/python -m tools.check_modularity --paths \
  tg_bot/features/cloud115 \
  douban_hotlist \
  crawler/config.py \
  services/crawler/usecases.py \
  crawler/pipeline/run_job.py \
  crawler/service_loops.py \
  crawler/service.py \
  crawler/subscriptions/loop.py \
  tg_bot/features/hdhive/action_discovery.py \
  tg_bot/infra/telegram_api.py \
  services/dedup/services/scanner.py \
  integrations/cd2_client.py \
  integrations/cloud115/client.py \
  api/webhook.py \
  core/middleware/response_envelope.py \
  application/usecases/share_resolver \
  integrations/share115 \
  notifier/mediahelp/format.py \
  notifier/notifiers/aggregator.py \
  notifier/telegram \
  notifier/worker.py \
  services/tgbot/usecases.py
```

维护约定：

- 这组路径与 `.pre-commit-config.yaml` 里的 `check-modularity (strict hotspots)` 必须保持同步。
- 这组路径也必须和 `tests/contract/test_governance_guardrails_contract.py`、`tests/contract/test_hotspot_guardrails_phase2_contract.py` 保持同步。
- 当热点模块继续拆分、迁移或下沉到新目录时，更新路径时要一并改 `docs` 和 `pre-commit`，别只改一个地方。
- 新模块只有在满足“高频修改 + 易回归 + 单文件复杂度容易失控”这三个条件时，才建议加入 strict hotspot bundle，别啥都往里塞，不然门禁会越来越像城门楼子。

## R1 入口链 Root Cure 执行闸门

`Wave R1` 的 Stage 0 先锁 docs / guardrail truth source，不直接触碰 `tg_bot` 生产实现。当前 `R1` owner write set 固定为：

- `tg_bot/app/router.py`
- `tg_bot/app/dispatcher.py`
- `tg_bot/app/dispatch_message.py`
- `tg_bot/app/feature_registry.py`
- `tg_bot/app/url_handler_registry.py`
- `tg_bot/common/parser.py`
- `tg_bot/features/share/service.py`
- `tg_bot/features/share/callback_compat.py`

当前 `R1` exclusion 固定为：

- `tg_bot/features/cloud115/__init__.py`
- `tg_bot/features/cloud115/service.py`
- `tg_bot/features/cloud115/offline_file_confirm.py`
- `tg_bot/app/parse_urls.py`
- `tg_bot/common/parser_share.py`
- `tg_bot/features/share/callbacks.py`

`R1` 的 shared truth sources 固定为：

- `docs/GOVERNANCE_LEDGER.md`
- `docs/CI_LAYERED_STRATEGY.md`
- `tools/guardrail_targets.py`
- `tests/contract/test_tg_entry_chain_r1_scope_contract.py`
- `tests/unit/tools/test_guardrail_targets.py`

当前验证矩阵：

- `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_tg_entry_chain_r1_scope_contract.py tests/unit/tools/test_guardrail_targets.py`
- `PYTHONPATH=. .venv/bin/python3.12 -m ruff check tools/guardrail_targets.py tests/contract/test_tg_entry_chain_r1_scope_contract.py tests/unit/tools/test_guardrail_targets.py`

当前 R1 完成态：

- `feature_registry/url_handler_registry policy contract` 已由 Task 2 锁定，后续不得回退到宽松 registry import / register 语义。
- `router/dispatcher/dispatch_message/parser/share compat` 已由 Task 3-6 锁定，后续不得把 `router.py`、`dispatcher.py`、`dispatch_message.py`、`parser.py`、`tg_bot/features/share/service.py`、`tg_bot/features/share/callback_compat.py` 再拉回动态 owner 或新主链依赖。

`R1` 推荐验证顺序：

- `Task 1`: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_tg_entry_chain_r1_scope_contract.py tests/unit/tools/test_guardrail_targets.py`
- `Task 2`: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_feature_registry_r1_policy_contract.py tests/unit/test_url_handler_registry_r1_policy_contract.py tests/unit/test_app_callback_route_helpers_live_modules_pr110.py tests/unit/test_app_route_builders_live_registry_pr104.py tests/unit/test_app_router_live_helpers_pr109.py`
- `Task 3`: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_router_r1_entry_contract.py tests/unit/test_app_router_live_delegates_pr100.py tests/unit/test_app_router_live_helpers_pr109.py`
- `Task 4`: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatcher_r1_entry_contract.py tests/unit/test_app_dispatcher_entry_contract.py tests/unit/test_app_dispatcher_live_modules_pr103.py tests/unit/test_app_dispatcher_live_prefixes_pr94.py`
- `Task 5`: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_app_dispatch_message_r1_parser_seam_contract.py tests/unit/test_common_parser_r1_root_contract.py tests/unit/test_app_dispatch_message_live_helpers_pr106.py tests/unit/test_app_dispatch_message_live_router_pr101.py tests/unit/test_app_dispatch_message_live_parser_pr121.py tests/unit/test_app_dispatch_message_live_session_manager_pr122.py tests/unit/test_common_parser_live_command_helper_pr115.py tests/unit/test_common_parser_live_share_helpers_pr116.py tests/unit/test_common_parser_live_parser_urls_helpers_pr118.py tests/unit/test_common_parser_live_patterns_pr120.py tests/contract/test_parser_phase_b_gate_contract.py`
- `Task 6`: `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/unit/test_share_service_r1_compat_contract.py tests/unit/test_share_callback_compat_r1_contract.py tests/unit/test_share_service_signature_delegate_pr63.py tests/unit/test_pick_share_ui_live_prefix_pr90.py tests/unit/test_share_service_and_callbacks_direct_submodules_pr144.py tests/unit/test_share_callbacks_service_delegate_pr55.py tests/unit/test_share_callbacks_direct_canonical_modules_pr253.py tests/unit/test_share_callbacks_dependency_registry.py tests/unit/test_share_submit_workflow.py`
- `R1 final gate`: `PYTHONPATH=. .venv/bin/python3.12 -m tools.check_modularity --paths tg_bot/app/router.py tg_bot/app/dispatcher.py tg_bot/app/dispatch_message.py tg_bot/app/feature_registry.py tg_bot/app/url_handler_registry.py tg_bot/common/parser.py tg_bot/features/share/service.py tg_bot/features/share/callback_compat.py && PYTHONPATH=. .venv/bin/python3.12 -m pytest -q tests/contract/test_tg_entry_chain_r1_scope_contract.py && PYTHONPATH=. .venv/bin/python3.12 -m ruff check tg_bot/app/router.py tg_bot/app/dispatcher.py tg_bot/app/dispatch_message.py tg_bot/app/feature_registry.py tg_bot/app/url_handler_registry.py tg_bot/common/parser.py tg_bot/features/share/service.py tg_bot/features/share/callback_compat.py`

当前停止条件：

- 若执行需要把 `tg_bot/features/cloud115/__init__.py`、`tg_bot/features/cloud115/service.py`、`tg_bot/features/cloud115/offline_file_confirm.py` 拉进主实现，立即停止并转为 `R2 follow-up design`。
- 若执行需要把 `tg_bot/app/parse_urls.py`、`tg_bot/common/parser_share.py`、`tg_bot/features/share/callbacks.py` 拉进主实现，立即停止并转为 `R4 follow-up design`。
- 若执行为了统一 `warn_once`、suppress policy 或 broad-exception 分档触碰 `R3 / R4` 主责语义，立即停止。
- `handlers_share.py`、`handlers_cloud115.py`、`command_router.py`、`dispatcher_cb_routes.py`、`text_handlers.py` 当前只允许作为只读证据，不得在 `R1 Stage 0` 升级为必改文件。

历史口径说明：

- `docs/GOVERNANCE_LEDGER.md` 中的 `plan-tg-entry-chain-phase-c`、`plan-cloud115-offline-entry-phase-c` 现在只保留历史证据，不再作为当前 active write authorization。
- 当前入口 root 以 `plan-tg-entry-chain-r1-root-cure` 为准。
- `tg_bot/features/share/callbacks.py` 当前归 `Wave R4` 主责，`tg_bot/features/cloud115/*` cross-feature 子簇当前归 `Wave R2` follow-up；不要再按旧 `Phase C` 台账直接施工。

### 2) Main Full：`.github/workflows/ci-full.yml`

触发条件：

- `push` 到 `main`
- 手动触发（`workflow_dispatch`）

执行内容：

- merge 后按 changed-file detect 生成的目标集运行 `pytest`
- `tests-only` 场景会按 suite 粒度路由：只改 `tests/unit/*` 跑 unit，只改 `tests/integration/*` 跑 integration，只改 `tests/contract/*` 跑 contract，只改 `tests/property/*` 跑 property。
- 根级 `tests/*.py` 默认按 unit 文件直跑；根级 `tests/test_*properties*.py` 按 property 文件直跑。
- `tests/conftest.py`、`tests/__init__.py`、`tests/snapshot_utils.py` 这类 helper/support 文件不会作为 pytest 文件直跑；命中时退回到四套 suite 的更宽回归。
- `workflow_dispatch` 且 `force_full=true` 时才提升为更广覆盖的全量回归
- 失败时上传 `.pytest_cache`

说明：

- Main Full 只是 merge 后的广覆盖回归，不是第二套 merge gate；PR 是否可合并仍以 `CI / PR Gate` 为准。

### 3) Nightly Regression：`.github/workflows/ci-nightly.yml`

触发条件：

- 每日定时（UTC 18:00）
- 手动触发（`workflow_dispatch`）

执行内容：

- `tests/integration`
- `tests/contract`
- `tests/property`

## 三期对齐锁门

为防止三期 exact-name 对齐在后续重构中被悄悄打回原形，CI 需要同时守三层：

- 子系统定向测试：继续验证 live path 真实经过新模块/新 helper chain，而不是只保留名字。
- 总契约测试：`tests/contract/test_plan3_alignment_contract.py` 负责检查 exact-name 模块、exact-name 类型、旧入口/旧导出仍然存在。
- strict hotspot bundle：继续通过 `tools.check_modularity --paths ...` 盯住 `douban_hotlist`、`share_resolver`、`share115`、`notifier`、`crawler`、`cloud115`、`services/tgbot/usecases.py` 这些易反弹路径。
- Guardrails 2.0：把 `services/crawler/usecases.py`、`crawler/service_loops.py`、`tg_bot/features/hdhive/action_discovery.py`、`tg_bot/infra/telegram_api.py`、`services/dedup/services/scanner.py`、`integrations/cd2_client.py`、`integrations/cloud115/client.py` 一起纳入 strict hotspot bundle，避免刚瘦完又回弹。
- 真实热区补锁：把 `tg_bot/features/share/callbacks.py`、`tg_bot/common/parser_share.py`、`core/logging/logging_setup.py`、`services/dedup/factory.py` 一起纳入 active strict hotspot bundle，避免入口链、解析链、日志初始化和 dedup 装配层悄悄回胖。

维护要求：

- 不额外新增平行 CI；把 alignment contract 纳入现有 `tests/contract` 流程即可。
- `tests/contract/test_governance_guardrails_contract.py` 与 `tests/contract/test_hotspot_guardrails_phase2_contract.py` 也要挂进现有 PR gate contract step，不额外加新 job。
- `tests/contract/test_no_broad_exception_outside_boundaries.py` 也要挂进现有 PR gate contract step，broad-exception baseline 不能只停留在离线 contract。
- 只要删掉 exact-name 模块、删掉 exact-name 类型、或者把旧入口绕开 live path，CI 应该能直接报红。
- 文档、测试、strict path 三处必须同步维护，别只改一头。

人工复核清单：

- 新增 exact-name 文件不是空壳，确实承接了真实调用链。
- 旧入口可以保留，但只能继续变薄，不能重新长胖。
- 没有引入第二套长期真相源状态对象。

## 子计划 D 锁门（数据模型治理 + dead code 台账）

这轮不额外新增平行 CI，还是挂在现有 `tests/unit` 和 `tests/contract` 流程里，但要明确守住两层：

- `tests/unit/test_dedup_scan_store_pr8.py`
  - 锁定 `scan_results` 的显式列迁移、旧库自动回填、幂等初始化。
  - 锁定 `get_stats / get_cleanable_results` 不再走 `json_extract(summary_json, ...)`。
- `tests/contract/test_governance_phase_d_contract.py`
  - 锁定 `docs/GOVERNANCE_LEDGER.md`、`docs/MODULE_STRUCTURE.md`、本文件三者对 Phase D 规则的同步描述。
  - 锁定 `dead-candidate -> verified-dead -> remove` 流程和 dedup 显式列契约没有被文档层面悄悄删掉。

维护要求：

- 改动 dedup 扫描历史 schema 时，先补失败测试，再动实现。
- 如果后续要继续删 dead-candidate，对应证据链和 contract test 必须一并更新。
- Git 基线异常时，继续优先使用显式 `--paths` 和定向测试，不准拿 `changed-only` 当护身符。

## 配置建议

1. 启用 GitHub Branch protection。  
2. 打开 Require status checks to pass before merging。  
3. 至少将 PR Gate 的 3 个作业设为 Required。  
4. 开启 Merge queue，确保 `merge_group` 流程生效。  
5. 定期查看 Nightly 失败趋势，按模块修复 flaky tests。

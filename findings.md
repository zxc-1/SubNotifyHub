# Findings & Decisions

# Findings & Decisions

## 2026-03-31：PR-F / CD-002 admin legacy alias boundary 收口结论

### 这刀真正干了什么
- `admin/routes_dedup_api.py` 这层旧 alias 现在不再只是“靠人自觉别乱加逻辑”，而是被 contract 明确锁死：
  - 必须继续从 `services.dedup.api` 导入 `canonical_router`
  - 必须保留一条 `/admin` namespace include
  - 必须保留一条历史 alias include
  - 不允许在这个文件里偷偷再长本地路由实现
- `admin.routes_base.ENV_LOCAL_PATH` 这类历史别名现在也被 contract 锁死为“只准留在定义处，不准仓库主干重新拿来当运行时真相”。

### 为什么这刀只补门禁，不硬删旧名
- `routes_dedup_api.py` 的旧 alias 还承担历史 `/api/dedup/*` 入口兼容职责，当前更稳的做法是继续保留边界，但禁止它重新长业务逻辑。
- `ENV_LOCAL_PATH` 虽然看着像老垃圾，但它仍和 legacy env 迁移叙事绑定；这会儿直接删，容易把“历史兼容入口”和“迁移观察证据”一起抹掉。
- 这类对象最容易犯的错，不是“删晚了”，而是“明明该留边界兼容，却被人顺手当现成真相继续复用”。所以先上 guardrail，性价比最高。

### 定向验证结果
- 新增 contract：
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_admin_legacy_alias_boundary.py`
- 回归通过：
  - `tests/contract/test_admin_legacy_alias_boundary.py`
  - `tests/unit/test_admin_legacy_page_redirects.py`
  - `tests/unit/test_dedup_export_api.py`
  - `ruff check tests/contract/test_admin_legacy_alias_boundary.py`

### 当前主线判断
- `CD-002` 已完成第一轮“边界锁门”。
- 下一步如果还继续这个治理主线，优先级更高的是：
  - 盘点历史 `/api/dedup/*` alias 的真实命中
  - 再决定它是继续长期 `keep`，还是转入有条件 `remove-later`

## 2026-03-31：PR-G / CD-004 settings legacy shim boundary 收口结论

### 这刀真正干了什么
- `settings._legacy_all` 现在虽然已经被 deprecated import guardrail 拦着，不让仓库主干继续用，但它还缺一层更具体的边界锁：
  - 它只能继续当薄 re-export shim
  - 不能再往里塞本地 `Settings` owner、解析 helper 或别的状态逻辑
- 这类 shim 最恶心的地方在于，看着只是旧入口，实际很容易被人顺手往里补一两个“先凑合用”的 helper，补着补着它又成半个真相源了。

### 这刀最终锁住了什么
- 已新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_settings_legacy_all_boundary.py`
  - 锁定 `settings._legacy_all` 不得新增本地函数 / 类 owner
  - 锁定导出必须继续命中 `settings.all` / `settings.runtime`
  - 锁定 import / reload 时必须发出 `DeprecationWarning`
- 证据文档与主台账已同步补到 `CD-004`
- 这意味着 `CD-004` 现在不只是“deprecated 说明写着”，而是已经变成可执行门禁：
  - 主干内部继续由 `test_no_deprecated_imports.py` 禁止回流
  - shim 自身继续由 boundary contract 保证别长成本地真相源

### 定向验证结果
- `tests/contract/test_settings_legacy_all_boundary.py`
- `tests/contract/test_settings_runtime_validity.py`
- `tests/contract/test_no_deprecated_imports.py`
- `ruff check tests/contract/test_settings_legacy_all_boundary.py`

### 当前主线判断
- `CD-004` 已完成第一轮“thin shim 锁门”。
- 下一步如果继续做配置层兼容债，优先级更高的是：
  - 盘点仓库外脚本 / 插件是否还真实依赖 `settings._legacy_all`
  - 再决定 `get_env_path / load_env_file / get_version` 这些 legacy helper 是否要拆开进入 retire 计划

## 2026-03-31：PR-H / CD-005 core shim thin boundary 收口结论

### 这刀真正干了什么
- `core.logging_setup`、`core.bizlogger_adapter`、`core.env_store` 虽然已经被 deprecated import guardrail 拦着，不让仓库主干继续回流，但它们还缺一层更细的边界锁：
  - shim 只能继续做 canonical re-export
  - shim 不能自己再长本地函数 / 类 owner
- 这类 core shim 一旦重新长肉，后面最容易演化成“看着叫 compat，实际上半仓逻辑都从它走”的假 owner。

### 这刀最终锁住了什么
- 已新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_core_shim_boundaries.py`
  - 锁定 3 个 shim 不得新增本地函数 / 类 owner
  - 锁定关键导出必须继续命中 canonical 模块
  - 锁定 import / reload 时必须发出 `DeprecationWarning`
- 证据文档与主台账已同步补到 `CD-005`
- 这意味着 `CD-005` 现在不只是“内部主干别再 import 旧入口”，而是连 shim 自己的形状也被锁住了：
  - 主干回流继续由 `test_no_deprecated_imports.py` 拦
  - shim 自身继续由 boundary contract 防止长成本地真相源

### 定向验证结果
- `tests/contract/test_core_shim_boundaries.py`
- `tests/contract/test_no_deprecated_imports.py`
- `tests/contract/test_submodule_api_properties.py`
- `ruff check tests/contract/test_core_shim_boundaries.py`

### 当前主线判断
- `CD-005` 已完成第一轮“thin shim 锁门”。
- 下一步如果继续做 core / config 这条兼容债线，优先级更高的是：
  - 盘点仓库外脚本是否还真实依赖这 3 个旧 import path
  - 再决定 warning 文案之外是否要补正式迁移对照文档

## 2026-03-31：PR-I / CD-006 notifier shim thin boundary 收口结论

### 这刀真正干了什么
- `notifier.config / models / services / security` 虽然已经被 deprecated import guardrail 拦着，不让仓库主干继续回流，但它们还缺一层更细的边界锁：
  - 顶层 shim 只能继续当 canonical re-export 薄壳
  - 顶层 shim 不能自己再长本地函数 / 类 owner
- 这类 feature 顶层壳子如果不锁，最容易演化成“老包名继续活着，真相源却又慢慢被搬回顶层”的回魂局。

### 这刀最终锁住了什么
- 已新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_notifier_shim_boundaries.py`
  - 锁定 4 个 notifier 顶层 shim 不得新增本地 owner
  - 锁定导出必须继续命中 `settings.runtime / domain.models / notifier.service.process / core.admin_auth`
  - 锁定 `notifier.config` import / reload 时必须发出 `DeprecationWarning`
- 证据文档与主台账已同步回填到既有 `CD-006`
- 这意味着 `CD-006` 现在不只是“内部主干别再 import notifier 顶层 shim”，而是连 shim 自己的形状也被锁住了：
  - 主干回流继续由 `test_no_deprecated_imports.py` 拦
  - shim 自身继续由 boundary contract 防止长回顶层真相源

### 定向验证结果
- `tests/contract/test_notifier_shim_boundaries.py`
- `tests/contract/test_no_deprecated_imports.py`
- `tests/unit/test_notifier_helpers_pr6.py`
- `tests/unit/test_notifier_pipeline_pr6.py`
- `ruff check tests/contract/test_notifier_shim_boundaries.py`

### 当前主线判断
- `CD-006` 已完成第一轮“thin shim 锁门”。
- 下一步如果继续做 notifier 这条兼容债线，优先级更高的是：
  - 盘点仓库外脚本 / 下游是否还真实依赖 `notifier` 顶层 import path
  - 再决定 `notifier.config` / `security` 是继续长期 `keep`，还是进入带迁移说明的 `remove-later`
- 补充：`2026-03-31` 我又把 `PR-F / PR-G / PR-H / PR-I` 这四组新门禁打成一捆复跑：
  - `tests/contract/test_admin_legacy_alias_boundary.py`
  - `tests/contract/test_settings_legacy_all_boundary.py`
  - `tests/contract/test_core_shim_boundaries.py`
  - `tests/contract/test_notifier_shim_boundaries.py`
  - `tests/contract/test_no_deprecated_imports.py`
  - 结果全绿，仅保留 `notifier.config` 的预期 `DeprecationWarning`，说明这波“旧 alias / 旧 shim 薄壳锁门”已经形成稳定组合基线，不是互相打架的散装补丁。

## 2026-03-31：PR-K / CD-004 CD-005 CD-006 deprecated shim import observability 收口结论

### 这刀真正干了什么
- 前面的 `PR-G / PR-H / PR-I` 只是把 shim 锁成了薄壳，防止它们继续长成本地真相源，但“到底还有谁在 import 这些旧入口”这事还基本靠猜。
- 这次新补的不是又一层锁，而是一套统一 import-hit 观测：
  - 任何目标 shim 在 import / reload 时，都会走同一个 helper
  - 统一打出 `事件="deprecated_shim_import_hit"`
  - 统一带出 `shim_module / canonical_target / caller_module / caller_file / caller_line`
- 说白了，这一步是把“兼容壳还留着”从静态事实推进成了可追溯运行时证据，不然退场计划永远容易变成嘴炮。

### 这刀最终锁住了什么
- 已新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/core/compat_observability.py`
  - 提供 `record_deprecated_shim_import(...)`
  - 用 `warn_once` 去重，避免 compat 观测把日志面刷爆
  - helper 自身保持 fail-safe，日志器异常也不能反咬 shim 导入
- 已把以下 8 个 shim 接上统一观测：
  - `settings._legacy_all`
  - `core.logging_setup`
  - `core.bizlogger_adapter`
  - `core.env_store`
  - `notifier.config`
  - `notifier.models`
  - `notifier.services`
  - `notifier.security`
- 已新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_deprecated_shim_observability.py`
  - 锁定上述 shim 在 import / reload 时必须继续命中统一 helper
- 已新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_compat_observability.py`
  - 锁定 helper 会发带来源字段的结构化事件
  - 锁定 helper 必须保持 fail-safe

### 定向验证结果
- `tests/unit/test_compat_observability.py`
- `tests/contract/test_deprecated_shim_observability.py`
- `tests/contract/test_settings_legacy_all_boundary.py`
- `tests/contract/test_core_shim_boundaries.py`
- `tests/contract/test_notifier_shim_boundaries.py`
- `ruff check core/compat_observability.py ... tests/contract/test_deprecated_shim_observability.py`
- `py_compile core/compat_observability.py ... tests/contract/test_deprecated_shim_observability.py`

### 当前主线判断
- `CD-004 / CD-005 / CD-006` 现在都已经不是“只会发 warning 的薄壳”，而是具备最小 import-hit 观测的 compat 对象。
- 下一步如果继续推进退场条件，优先级更高的是：
  - 结合 `deprecated_shim_import_hit` 结构化事件盘点真实调用来源
  - 再决定哪些对象能从 `keep` 转成更明确的 `remove-later`
  - 顺手补迁移对照文档，别让调用方以后只看到 warning 不知道往哪搬

## 2026-03-31：PR-L / CD-004 CD-005 CD-006 shim 消费面审计收口结论

### 这刀真正干了什么
- 前面虽然已经补了 `deprecated_shim_import_hit` 运行时观测，但还有个现实问题没彻底说透：
  - 仓库内到底还有没有业务代码真的在 import 这些旧 shim？
  - 还是只剩测试、迁移工具和文档示例在提它们？
- 这次我新补了 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/audit_deprecated_shim_surface.py`
  - 把“真实导入消费”和“纯文本提及”拆开
  - 能识别静态 `import` / `from ... import ...`
  - 也能识别 `importlib.import_module("...")` 这种动态导入

### 这刀最终看清了什么
- 当前仓库内真实导入消费只有 6 处，而且全在 contract 测试：
  - `settings._legacy_all`：1 处
  - `notifier.config / models / services / security`：5 处
- `core.logging_setup / core.bizlogger_adapter / core.env_store` 的仓库内真实导入消费已经是 0。
- 这说明 `CD-004 / CD-005 / CD-006` 现在卡住的，不再是“仓库主干还在偷吃旧入口”，而是：
  - contract 测试还需要这些 shim 做边界断言
  - docs / tools / 迁移脚本还需要继续提到旧路径做对照
  - 真正未证实的只剩仓库外调用方

### 定向验证结果
- `tests/unit/tools/test_audit_deprecated_shim_surface.py`
- `ruff check tools/audit_deprecated_shim_surface.py tests/unit/tools/test_audit_deprecated_shim_surface.py`
- `python -m tools.audit_deprecated_shim_surface --json`

### 当前主线判断
- `CD-004 / CD-005 / CD-006` 已经具备进入 retire gate 管理的条件。
- 下一步如果继续推进，优先级更高的是：
  - 设定明确观察窗口，例如“连续 14 天或 2 个小版本 `deprecated_shim_import_hit` 为 0”
  - 补一份对外迁移对照文档
  - 确认 contract 测试是长期保留边界，还是在 retire 当天一起切成 canonical 断言

## 2026-03-31：PR-J / CD-002 legacy alias observability 收口结论

### 这刀真正干了什么
- `CD-002` 前一刀只把 `admin/routes_dedup_api.py` 锁成了薄 alias，但还缺真正的“退场证据”。
- 现在最缺的不是再补一层“别乱改”，而是回答一个更实际的问题：
  - 历史 `/api/dedup/*` 入口到底还有没有人在打？
  - 如果有，打的是哪类路径、什么方法、频次大不大？
- 所以这刀不是继续补壳，而是给旧 alias 加最小可观测性，给后面的 `remove-later` 提供真实依据。

### 这刀最终锁住了什么
- 已在 `/Users/dala/Desktop/项目/0322/SubNotifyHub/admin/routes_dedup_api.py` 的历史 alias include 上挂 `_record_legacy_dedup_alias_hit(...)`
- 命中时会记录：
  - `事件="admin_dedup_legacy_alias_hit"`
  - `path`
  - `method`
- 已新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/unit/test_admin_dedup_legacy_alias_observability_prj.py`
  - 锁定旧 `/api/dedup/*` 会记
  - 锁定新 `/admin/api/dedup/*` 不会误记
- 这意味着 `CD-002` 现在不只是“别让 alias 长业务逻辑”，而是已经具备了最小退场观测：
  - 旧路还在不在被打，可以从结构化事件里看
  - 新路不会被误算进旧 alias 统计

### 定向验证结果
- `tests/unit/test_admin_dedup_legacy_alias_observability_prj.py`
- `tests/unit/test_dedup_export_api.py`
- `tests/contract/test_admin_legacy_alias_boundary.py`
- `ruff check admin/routes_dedup_api.py tests/unit/test_admin_dedup_legacy_alias_observability_prj.py`

### 当前主线判断
- `CD-002` 已完成“边界锁门 + 命中观测”两步。
- 下一步如果继续往退场条件推进，优先级更高的是：
  - 把 `admin_dedup_legacy_alias_hit` 接到你们实际看的日志 / 看板口径
  - 设一段观察窗口，再决定 `/api/dedup/*` 是继续 `keep` 还是进入真正的 `remove-later`

## 2026-03-24：热点收缩 2.0 / PR-10 收口结论

### 这刀真正干了什么
- `CrawlerAdminUsecase` 里原本还塞着的 `plans / subscriptions / runs / items / delivery / config` 已经外提到 6 个 handler 模块：
  - `services/crawler/plan_handlers.py`
  - `services/crawler/subscription_handlers.py`
  - `services/crawler/run_handlers.py`
  - `services/crawler/item_handlers.py`
  - `services/crawler/delivery_handlers.py`
  - `services/crawler/config_handlers.py`
- 旧入口方法名、路由调用方式和返回 shape 保持不变；`CrawlerAdminUsecase` 现在主要负责：
  - 组装依赖字典
  - 做 facade 转发
  - 保留原有 monkeypatch 注入口

### 定向验证结果
- 新增 `tests/unit/test_crawler_admin_handlers_pr10.py`，先红后绿，锁定以下旧入口真实经过新 handler：
  - `list_plans`
  - `create_plan`
  - `apply_plan`
  - `subscribe`
  - `deliver_item`
  - `run_once`
  - `list_runs`
  - `meta`
  - `items`
  - `config_update`
- 既有回归保持通过：
  - `tests/unit/test_crawler_admin_chains_pr123.py`
  - `tests/unit/test_crawler_usecases_pr3.py`
  - `tests/unit/crawler/test_crawler_usecases_config_migration.py`
  - `tests/unit/test_crawler_runs_endpoints_pr2.py`

### 体量与结构变化
- `services/crawler/usecases.py`：`2184 -> 1365` 行。
- 这说明 `CrawlerAdminUsecase` 不再是一个把 plans / runs / subscriptions / items / config 全吞着的大胖子，已经符合 `PR-10` 的 `1400` 行以内目标。

### 仍需记账但不归 PR-10 阻塞的项
- 我额外做了显式 modularity 路径检查：
  - `tools.check_modularity --paths services/crawler/usecases.py ...`
- 当前剩余报红不是新 handler 回弹，而是 `services/crawler/usecases.py` 里之前就存在的老 helper：
  - `query_queue_status`
  - `query_items_page`
- 另外 `usecases.py` 仍高于更严的 `1200` 行 guardrail。
- 结论：
  - 这些属于下一刀应继续收口的热点，不回滚 `PR-10`；
  - 继续归入后续主线治理，而不是假装没看见。

## 2026-03-24：热点收缩 2.0 / PR-11 收口结论

### `run_job.py` 的收口结果
- 新增真实 stage-flow 模块：
  - `crawler/pipeline/job_prepare_flow.py`
  - `crawler/pipeline/job_persist_flow.py`
  - `crawler/pipeline/job_finalize_flow.py`
- `run_detail_job(...)` 已改成：
  - `prepare_detail_job(...)`
  - 插件 `fetch_detail(...)` 执行
  - `persist_detail_item(...)`
  - `finalize_detail_job_success(...) / finalize_detail_job_failure(...)`
  - `build_detail_job_result(...)`
- `_download_cover_if_needed(...)` 不再吞着实际实现，只保留薄委托；discover/detail 两条链都会真实经过 `job_persist_flow.download_cover_if_needed(...)`。
- 体量结果：
  - `crawler/pipeline/run_job.py`：`956 -> 800`

### `service_loops.py` 的收口结果
- 新增真实 loop stage 模块：
  - `crawler/loop_sleep_flow.py`
  - `crawler/loop_submit_flow.py`
  - `crawler/loop_terminal_flow.py`
- `service_loops.py` 现状：
  - 保留旧 helper 名称，兼容现有 monkeypatch 测试
  - 具体逻辑真实委托到新模块
  - `DeliveryLoopContext` 继续作为 loop 执行上下文，不回撒局部变量
- 体量结果：
  - `crawler/service_loops.py`：`957 -> 646`

### 定向测试与结构门禁
- 新增定向测试：
  - `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
  - `tests/unit/test_crawler_service_stage_flow_pr11.py`
- 通过的关键验证：
  - `run_detail_job(...)` 真经过 `job_prepare_flow / job_persist_flow / job_finalize_flow`
  - `service_loops` 的 sleep / submit / terminal wrapper 真经过 `loop_sleep_flow / loop_submit_flow / loop_terminal_flow`
  - 既有 `tests/unit/crawler/test_run_job_pr3.py` 和 `tests/unit/test_crawler_service_pr4.py` 未回归
- 结构门禁结果：
  - `tools.check_modularity --paths crawler/pipeline/run_job.py ... crawler/service_loops.py ...` 已通过
  - `tools.check_layering --baseline ...` 已通过

### 当前主线判断
- `PR-10` 与 `PR-11` 已完成。
- 下一刀按计划切入 `PR-12`：`tg_bot/features/hdhive/action_discovery.py` 分层。

## 2026-03-24：热点收缩 2.0 / PR-12 收口结论

### 这刀真正干了什么
- `tg_bot/features/hdhive/action_discovery.py` 已从 `1808 -> 161` 行，降成薄 facade。
- 新增 5 个 exact-name 承接模块：
  - `tg_bot/features/hdhive/discovery_chunks.py`
  - `tg_bot/features/hdhive/discovery_scoring.py`
  - `tg_bot/features/hdhive/discovery_login.py`
  - `tg_bot/features/hdhive/discovery_checkin.py`
  - `tg_bot/features/hdhive/discovery_resource.py`
- 旧 helper / 旧入口函数名全部保留：
  - `_extract_* / _score_* / _probe_*`
  - `discover_login_action_id(...)`
  - `discover_checkin_action_id(...)`
  - `discover_resource_unlock_action_id(...)`
  - `discover_resource_url_action_id(...)`
  - `discover_resource_cipher_action_id(...)`

### 结构结果
- `action_discovery.py` 不再同时吞登录、签到、资源解锁、资源链接、cipher 探测全链路。
- `discovery_chunks.py` 统一承接：
  - `_next` 静态脚本提取
  - build id 提取
  - build manifest 补充
  - strong/weak/fallback candidate 提取
- `discovery_scoring.py` 统一承接：
  - login / checkin / resource unlock / url / encrypt / decrypt 评分
- `discovery_login.py / discovery_checkin.py / discovery_resource.py` 继续各自做 orchestrator，但内部已切成 page fetch、chunk load、candidate scan、verify/pick 等阶段 helper，不是把老胖函数原样平移。

### 定向验证结果
- 新增 `tests/unit/test_hdhive_action_discovery_pr12.py`，先红后绿，锁定：
  - 5 个新模块必须存在
  - `action_discovery.py` 的旧 helper 必须真实委托到 `discovery_chunks / discovery_scoring`
  - 旧 public discovery 入口必须真实委托到 `discovery_login / discovery_checkin / discovery_resource`
- 回归通过：
  - `tests/unit/test_hdhive_action_discovery_pr12.py`
  - `tests/unit/test_layering_pr5.py`
- 结构门禁通过：
  - `ruff check`
  - `ruff format --check`
  - `compileall`
  - `tools.check_modularity --paths tg_bot/features/hdhive/...`
  - `tools.check_layering --baseline ...`

### 当前主线判断
- `PR-12` 已完成。
- 下一刀按计划切入 `PR-13`：`tg_bot/infra/telegram_api.py` transport 分层。

## 2026-03-24：热点收缩 2.0 / PR-13 收口结论

### 这刀真正干了什么
- `tg_bot/infra/telegram_api.py` 已从 `1054 -> 364` 行，降成薄 facade。
- 新增 5 个真实承接模块：
  - `tg_bot/infra/telegram_send_ops.py`
  - `tg_bot/infra/telegram_edit_ops.py`
  - `tg_bot/infra/telegram_media_ops.py`
  - `tg_bot/infra/telegram_retry_ops.py`
  - `tg_bot/infra/telegram_audit_ops.py`
- 旧公开入口全部保留：
  - `tg_send_message(...)`
  - `tg_send_photo_ret(...)`
  - `tg_edit_message(...)`
  - `tg_answer_callback(...)`
  - 以及相关 send/edit/media/retry/audit helper

### 结构结果
- `telegram_api.py` 不再把 send / edit / media upload / retry / audit 全揉在一个文件里。
- 新模块已经真实接线，不是“摆几个文件凑名字”：
  - send 相关逻辑下沉到 `telegram_send_ops.py`
  - edit 相关逻辑下沉到 `telegram_edit_ops.py`
  - media / multipart 相关逻辑下沉到 `telegram_media_ops.py`
  - retry/backoff 相关逻辑下沉到 `telegram_retry_ops.py`
  - audit 相关逻辑下沉到 `telegram_audit_ops.py`
- 为了兼容旧 monkeypatch 测试，新模块内部通过 `from . import telegram_api as core_api` 回调 facade helper，保住了既有 patch 点：
  - `_tg_call_json_ordered`
  - `tg_send_message`

### 定向验证结果
- 新增 `tests/unit/test_telegram_api_pr13.py`，先红后绿，锁定：
  - 5 个新模块必须存在
  - `telegram_api.py` 的旧入口必须真实委托到新模块
  - 旧 monkeypatch 点继续可用，不能因为分层把测试注入口打断
- 回归通过：
  - `tests/unit/test_telegram_api_pr13.py`
  - `tests/unit/test_telegram_api_pr5.py`
- 结构门禁通过：
  - `ruff check`
  - `ruff format --check`
  - `compileall`
  - `tools.check_modularity --paths tg_bot/infra/telegram_api.py ...`
  - `tools.check_layering --baseline ...`

### 当前主线判断
- `PR-13` 已完成。
- 下一刀按计划切入 `PR-14`：`integrations/cd2_client.py` 与 `integrations/cloud115/client.py` 分层。

## 2026-03-24：热点收缩 2.0 / PR-14 收口结论

### 这刀真正干了什么
- `integrations/cd2_client.py` 已从 `1193 -> 423` 行，降成薄 facade。
- `integrations/cloud115/client.py` 已从 `1066 -> 408` 行，降成薄 facade。
- 新增 6 个真实承接模块：
  - `integrations/cd2_transport.py`
  - `integrations/cd2_offline_flow.py`
  - `integrations/cd2_task_flow.py`
  - `integrations/cloud115_transport.py`
  - `integrations/cloud115_fs_flow.py`
  - `integrations/cloud115_file_ops.py`

### 结构结果
- `Cd2Client` 现在明确拆成三层：
  - `cd2_transport.py` 负责 connect / RPC transport
  - `cd2_offline_flow.py` 负责 add-offline 的 cloudapi/grpc fallback、请求构建、结果归一
  - `cd2_task_flow.py` 负责 task 查询、列表匹配、状态归一
- `Cloud115Client` 现在明确拆成三层：
  - `cloud115_transport.py` 负责 timeout 与 SDK request 包装
  - `cloud115_fs_flow.py` 负责 downpath / fs browse / folder parse / cache fallback
  - `cloud115_file_ops.py` 负责 storage/quota 与 move/delete 文件操作
- 旧入口、旧 import path、旧类名、旧公开方法全部保留：
  - `Cd2Client._connect / _call_rpc / add_offline / get_download_task`
  - `Cloud115Client._await_with_timeout / get_downpath / fs_list_folders / list_child_folders / move_files / delete_files / move_file / delete_file`
- 这不是“文件拆出来摆着好看”，旧 facade 现在真的走新模块：
  - `Cd2Client._connect` 真实经过 `cd2_transport.connect_client(...)`
  - `Cd2Client.add_offline(...)` 真实经过 `cd2_offline_flow.add_offline(...)`
  - `Cd2Client.get_download_task(...)` 真实经过 `cd2_task_flow.get_download_task(...)`
  - `Cloud115Client._await_with_timeout(...)` 真实经过 `cloud115_transport.await_with_timeout(...)`
  - `Cloud115Client` 的 downpath/fs/file ops 真实经过 `cloud115_fs_flow / cloud115_file_ops`

### 定向验证结果
- 新增 `tests/unit/test_storage_clients_pr14.py`，先红后绿，锁定：
  - 6 个 exact-name 模块必须存在
  - `Cd2Client` 的 transport/offline/task wrapper 必须真实委托
  - `Cloud115Client` 的 transport/fs/file-ops wrapper 必须真实委托
- 回归通过：
  - `tests/unit/test_storage_clients_pr14.py`
  - `tests/unit/test_cd2_client_task_match.py`
  - `tests/unit/test_cloud115_alignment_pr3.py`
- 结构门禁通过：
  - `ruff check`
  - `ruff format --check`
  - `compileall`
  - `tools.check_modularity --paths integrations/cd2_client.py ... integrations/cloud115_file_ops.py`
  - `tools.check_layering --baseline ...`
- 全仓门禁补跑通过：
  - `ruff check .`
  - `ruff format --check .`
  - `compileall -q .`
  - `tools.check_modularity`
  - `tools.scan_swallowed_exceptions --changed-only --brief`

### 当前主线判断
- `PR-14` 已完成。
- 下一刀按计划切入 `PR-15`：`services/dedup/services/scanner.py` 主流程切片。

## 2026-03-24：热点收缩 2.0 / PR-15 收口结论

### 这刀真正干了什么
- `services/dedup/services/scanner.py` 已从“全流程实现 + 任务控制 + 进度估算 + 数据源扫描 + 分组 + finalize 全塞一坨”改成薄 facade。
- 新增 6 个真实承接模块：
  - `services/dedup/services/scanner_control.py`
  - `services/dedup/services/scanner_progress.py`
  - `services/dedup/services/scanner_collect.py`
  - `services/dedup/services/scanner_grouping.py`
  - `services/dedup/services/scanner_sources.py`
  - `services/dedup/services/scanner_finalize.py`

### 结构结果
- `MediaScanner` 现在明确按职责拆成六段：
  - `scanner_control.py`：任务创建、状态读取、取消、暂停、恢复、last scan time
  - `scanner_progress.py`：预估剩余时间、pause wait
  - `scanner_collect.py`：target collect、增量态比较、扫描完成进度回填
  - `scanner_grouping.py`：SHA1 / media_id 分组、推荐保留版本、标题抽取
  - `scanner_sources.py`：115 / Emby 扫描与 115 item 解析
  - `scanner_finalize.py`：run_scan 主编排、结果读取、清理运行态
- 旧类、旧方法、旧 import path 全部保留：
  - `MediaScanner.start_scan / get_task_status / cancel_task / pause_task / resume_task`
  - `MediaScanner.get_estimated_remaining_time / get_results / get_duplicate_groups / get_last_scan_time`
  - `MediaScanner._run_scan / _collect_files / _group_duplicates / _scan_cloud115 / _scan_emby / _parse_115_item`
- 这次不是“只加空壳文件凑名字”：
  - 新增红测先证明 exact-name 模块缺失时会红
  - 绿测再证明旧 facade 已真实委托到新模块 live path

### 定向验证结果
- 新增 `tests/unit/test_dedup_scanner_pr15.py`，先红后绿，锁定：
  - 6 个 exact-name 模块必须存在
  - `MediaScanner` 的 async / sync wrapper 必须真实委托
- 回归通过：
  - `tests/unit/test_dedup_scanner_pr15.py`
  - `tests/property/test_user_experience.py`
  - `tests/property/test_scanner.py`
  - `tests/unit/test_dedup_export_api.py`
- 结构门禁通过：
  - `ruff check services/dedup/services/scanner.py ... scanner_finalize.py`
  - `ruff format --check services/dedup/services/scanner.py ... scanner_finalize.py`
  - `compileall -q services/dedup/services/scanner.py ... scanner_finalize.py`
  - `tools.check_modularity --paths services/dedup/services/scanner.py ... scanner_finalize.py`
  - `tools.check_layering --baseline ...`
- 全仓门禁补跑通过：
  - `ruff check .`
  - `ruff format --check .`
  - `compileall -q .`
  - `tools.check_modularity`
  - `tools.scan_swallowed_exceptions --changed-only --brief`

### 当前主线判断
- `PR-15` 已完成。
- 下一刀按计划切入 `PR-16`：`application/usecases/share_resolver` 真热点继续拆。

## 2026-03-23：SubNotifyHub 屎山代码修正计划（Skills 优化版）起步发现

### 执行起点
- 当前目录 `/Users/dala/Desktop/项目/0322/SubNotifyHub` 实际是一个链接 worktree。
- `.git` 指向 `/Users/dala/Desktop/项目/SubNotifyHub/.git/worktrees/SubNotifyHub`，说明当前不是直接在主仓库根目录乱改。
- `git worktree list` 返回的路径和当前目录不一致，属于仓库元数据/路径迁移后的历史残留，需要把 Git 输出当“半可信”信息看待。

### Git / 门禁基线现状
- `git status --short` 几乎整仓显示 `??`，`git ls-files` 当前只看到极少量已追踪文件，说明：
  - diff 型检查无法反映真实修改面；
  - `scan_swallowed_exceptions --changed-only`、默认 `check_modularity` 的 changed-files 逻辑不宜作为唯一门禁；
  - 本轮必须优先使用显式 `--paths` 的 strict hotspot 校验。
- 已确认的本地门禁现状：
  - `ruff check .` 通过；
  - `ruff format --check .` 通过；
  - `tools.check_layering --baseline tools/baselines/check_layering.txt` 通过。

### 与本轮执行直接相关的历史资产
- `task_plan.md / findings.md / progress.md` 中已经记录了多轮历史治理：
  - 维护性治理 PR-0 ~ PR-6
  - 三期 exact-name strict-alignment 修补
  - CF 访问链路统一化多期 PR
- 这意味着“Skills 优化版屎山修正计划”不能当白纸项目执行，必须先核验哪些目标已落地、哪些仍有缺口。

### 当前首要风险判断
- 最大风险不是“没做重构”，而是仓库 Git 跟踪状态异常导致很多自动门禁只是在“看起来跑了”。
- 因此本轮第一刀必须是：
  - 把 planning 台账接稳；
  - 核验 PR-0 护栏是否真的能拦住当前热点；
  - 再推进 PR-1 的兼容层内部退场。

### 暂定执行策略
- 先做 `PR-0` 现状核验，不盲目新增护栏。
- 若护栏齐全，则进入 `PR-1`：只迁移内部主干依赖，旧 import path 不删。
- 所有行为修正都坚持 TDD：先补失败测试，再做最小修复。

### 2026-03-23：PR-0 / PR-1 结果补充
- `PR-0` 缺口已确认并补齐：
  - 新增 `docs/GOVERNANCE_LEDGER.md`，把治理台账规则、风险类型、compat 分类、Git 基线异常下的执行策略文档化。
  - 新增 `tests/contract/test_governance_guardrails_contract.py`，锁定三件事：
    - 治理台账文档必须存在且包含关键规则；
    - strict hotspot bundle 必须在 CI / pre-commit / 文档三处同步；
    - `docs/EXCEPTION_HANDLING.md` 必须明确 Git 基线异常时改用 `--paths` / strict hotspot。
- `PR-1` 盘点结果：
  - `tools.migrate_imports --dirs application admin api crawler douban_hotlist integrations notifier services tg_bot` dry-run 返回 `No import changes detected`。
  - `tests/contract/test_no_deprecated_imports.py`
  - `tests/contract/test_import_path_equivalence.py`
  - `tests/contract/test_bootstrap_module_independence.py`
  - `tests/contract/test_config_deprecation_warnings.py`
  - 上述兼容层契约测试全绿，说明当前主干没有新增对已定义 deprecated shim 的依赖。
- 当前剩余结论：
  - `PR-0 / PR-1` 已满足“护栏固化 + 兼容层内部不再继续长歪”的目标。
  - 下一步应该进入子计划 B，优先处理真正还在继续长胖的业务热点，而不是继续在兼容层上空转。

### 2026-03-23：PR-5 share callbacks 进展补充
- `tg_bot/features/share/callbacks.py` 仍是千行级热点，但已经开始沿着计划里的 `parse -> authorize -> route -> respond` 方向拆。
- 本轮新增并真实接线：
  - `tg_bot/features/share/callback_flow.py`
    - `route_pick_callback(...)`
    - `run_share_pick_commit_pipeline(...)`
  - `tg_bot/features/share/callback_response.py`
    - `respond_invalid_callback_data(...)`
    - `render_correction_choices(...)`
- 后续继续追加并真实接线：
  - `tg_bot/features/share/callback_action_flow.py`
    - `run_cancel_action(...)`
    - `run_correction_action(...)`
    - `run_commit_action(...)`
  - `tg_bot/features/share/command_flow.py`
    - `run_map_command(...)`
    - `run_unbind_command(...)`
- 旧入口 `process_pick_callback(...)` 和 `_share_pick_commit_job(...)` 不改签名，但 live path 已经真实经过新 helper，而不是“只 import 一下凑名字”。
- 旧入口 `handle_cancel_action(...)`、`handle_correction_action(...)`、`handle_commit_action(...)`、`handle_cmd_map(...)`、`handle_cmd_unbind(...)` 也都已经变成薄入口，真实委托到新 flow。
- 对应定向测试已补齐并通过：
  - `process_pick_callback` 确实经过 route helper
  - `_share_pick_commit_job` 确实经过 stage runner
  - invalid callback / correction render 确实经过 response helper
  - cancel / correction / commit action 确实经过 action-flow helper
  - `/map` / `/unbind` 确实经过 command-flow helper
- 当前判断：
  - `callbacks.py` 已从 `1124` 行降到 `981` 行，说明不是纸面拆分，热点文件体量开始真实回落。
  - `PR-5` 主体已经基本打通，下一刀可以切到 `PR-6 / PR-7` 的 notifier / tgbot 入口瘦身；但 share callback 仍可继续按需拆更细的 runtime/persist/subscription stage。

### 2026-03-23：PR-7 tgbot usecases 追加收口
- `services/tgbot/usecases.py` 之前已经把 `save_settings(...)` / `config_json(...)` 拆成 helper chain，但 `info_json(...)` 仍在一个入口里同时做：
  - 读取 settings
  - 从 app.state 取 queue_size
  - 调 Telegram `getMe`
  - 组装最终 JSON 响应
- 本轮已继续对齐成两段：
  - `load_tgbot_info_snapshot(...)`
  - `build_tgbot_info_response(...)`
- 结论：
  - `info_json(...)` 现在与 `config_json(...)` 一样，先取 snapshot，再 build response，入口职责更单一。
  - 之前反复被贴出来的 `_success_response()` 默认值 JSON 回报错误问题，当前主干已经由测试锁住，不需要再重复返工。

### 2026-03-23：PR-6 telegram send 上下文补齐
- `notifier/telegram/flow_types.py` 里的 `TelegramSendContext` 之前已经有 `chunks` / `send_mode` 字段，但 `telegram_notifier.py` 实际没有把它们用起来，属于“类型写了，运行态没承载”。
- 本轮已补齐：
  - `build_send_chunks(...)` 现在会把文本分块快照写入 `ctx.chunks`
  - `resolve_send_image(...)` 现在会明确写入 `ctx.send_mode`
    - `noop`
    - `text_only`
    - `text_fallback`
    - `photo_or_fallback`
  - `finalize_send_metrics(...)` 会带上 `send_mode / chunk_count`
- 对齐意义：
  - helper chain 不再只是调用顺序好看，`TelegramSendContext` 现在真的是运行态快照。
  - 外部发送行为不变，只补内聚和可观测性，不碰对外契约。

### 2026-03-23：PR-6 telegram image fetch state 补齐
- `notifier/telegram/telegram_media.py::download_remote_image(...)` 之前虽然会创建 `TelegramImageFetchState`，但很多关键字段没有真实写回：
  - `url_norm`
  - `status_code`
  - `photo_bytes / photo`
  - `skip_reason`
- 本轮已补齐：
  - HTTP client 缺失时会写 `skip_reason="http_client_missing"`
  - fanart 冷却跳过时会写 `skip_reason="fanart_404_cooldown"`
  - 成功拉取时会写 `status_code / content_type / photo_bytes / photo`
  - 网络异常 / 未预期异常也会写入对应 `skip_reason`
- 这意味着 `TelegramImageFetchState` 现在不再只是“创建一下凑名字”，而是真正承接下载阶段运行态。

### 关于反复贴出的 review finding
- `services/tgbot/usecases.py::_success_response()` 当前主干已经不是 review 描述里的旧实现。
- 现状是：
  - `TG_BOT_ALLOWED_USER_IDS` 走 `_current_text_setting_value(...)`
  - `TG_BOT_INBOUND_ENABLED` 走 `_fallback_bool_env_value(..., default=True)`
- 对应回归测试已存在并通过：
  - `tests/unit/test_notifier_pipeline_pr6.py::test_success_response_json_uses_reloaded_effective_defaults`
- 结论：这个 finding 当前属于“历史问题已修复并被测试锁住”，不是本轮新的待修缺口。

### 2026-03-23：子计划 C 收口结论
- `PR-5` 状态：
  - share callback 已完成 `route/respond -> action-flow -> command-flow` 三段瘦身
  - cloud115 callback 已确认由 `callbacks.py` 薄转发到 `callback_flows.py`，且 alignment 测试通过
- `PR-6` 状态：
  - `NotificationWorker` 入队/主循环 helper 链已在主干存在并被测试锁住
  - `MediaHelpBuildState` helper 链已在主干存在并被测试锁住
  - `TelegramSendContext / TelegramImageFetchState` 现在都已在真实运行链路中承接状态，而不是空壳 dataclass
- `PR-7` 状态：
  - `save_settings / config_json / info_json` 都已进入 helper chain
  - `_success_response()` 的 effective 默认值回归也已锁住
- 子计划 C 验收判断：
  - callback 授权/路由/响应
  - notifier worker retry/deadletter 主链
  - mediahelp/telegram send helper chain
  - tgbot HTML/JSON 配置保存与 info/config 响应链
  - 对应 unit/property/strict hotspot/swallowed exceptions
  - 上述项当前均已满足“按计划完成”的要求

### 2026-03-23：子计划 D 收口结论
- `PR-8` 的真实切口已经确认并落地在 `services/dedup/stores/scan_store.py`：
  - 历史 `scan_results` 表的关键查询字段之前还埋在 `summary_json` 里；
  - 具体漏口就是：
    - `get_stats()` 用 `json_extract(summary_json, '$.reclaimable_size')`
    - `get_cleanable_results()` 用 `json_extract(summary_json, '$.duplicate_groups') / '$.reclaimable_size'`
- 当前修复后的结论：
  - `scan_results` 建表直接带显式列：
    - `duplicate_groups`
    - `reclaimable_size`
  - 旧库初始化时会自动补列；
  - 补列后会从 `summary_json` 自动回填历史值；
  - 查询主路径已经改成读显式列，不再继续扫 JSON。
- 这刀为什么值当先砍：
  - 它是典型“关键检索字段还埋 JSON”的现行问题，不是为了优雅瞎重构。
  - 改动边界小，能靠定向测试锁死，不会把 dedup 其它链路一锅端。

`★ Insight ─────────────────────────────────────`
- 数据模型治理最怕“嘴上说升列，查询其实还在扫 JSON”，那不叫治理，那叫多存一份自我安慰。现在 `scan_store` 是把 schema、回填和查询路径一起收口，才算真落地。
- 旧库迁移这事儿别迷信 SQLite 的默认值能自动帮你“升级完成”，默认值只能让表不炸，不能让历史数据 magically 变对。真正稳的是显式回填，而且要有幂等测试守着。
- dead code 台账也一样，没证据就别乱判。之前 findings 里提过 `sehua.py`，结果这回一查源码文件压根不在工作树；这种就该立刻降级成“历史判断作废”，否则治理文档本身就成了噪音制造机。
`─────────────────────────────────────────────────`

- `PR-8` 新增的定向验证已把三件事锁死：
  - 旧库自动补列并回填；
  - schema 迁移幂等；
  - `get_stats / get_cleanable_results` 不再依赖 `json_extract(summary_json, ...)`。
- `PR-9` 的文档与 CI 锁门结论：
  - `docs/GOVERNANCE_LEDGER.md` 已补入：
    - `dead-candidate -> verified-dead -> remove` 三段删除流程
    - dedup 显式列治理规则
    - 当前 dead code / compat 台账
  - `docs/MODULE_STRUCTURE.md` 已补入：
    - dedup `scan_results` 显式列治理约束
    - Phase D 锁门测试入口
  - `docs/CI_LAYERED_STRATEGY.md` 已补入：
    - `tests/unit/test_dedup_scan_store_pr8.py`
    - `tests/contract/test_governance_phase_d_contract.py`
    - “不额外新增平行 CI，只挂现有 unit / contract 流程”的执行规则
- 当前 dead code / compat 盘点结论：
  - `crawler/plugins/_template.py` 应归 `keep`，因为 `crawler/README.md` 还把它当开发模板，不是运行时入口，但也不是死代码。
  - `crawler/plugins/__pycache__/sehua.cpython-312.pyc` 可以记为 `dead-candidate`：
    - 工作树存在孤儿字节码；
    - 对应源码 `crawler/plugins/sehua.py` 不存在；
    - 插件注册表只认 `sehuatang / t66y / x1080x`；
    - 当前由于 Git 基线异常，不在本轮硬删，只记证据链。

## Requirements
- Add a new crawler source: x1080x
- Default to BT 综合区 full list (fid=244, no typeid)
- Prefer archiver detail pages for magnet extraction
- Provide optional typeid section filters
- Integrate with config, planner, meta, and tests

## Research Findings
- Normal detail pages often hide magnets behind VIP/购买附件
- Archiver detail pages expose magnets without VIP
- typeid filters do not bypass VIP gating by themselves
- Empty section should mean full list; only apply typeid when explicitly selected

## Technical Decisions
| Decision | Rationale |
|----------|-----------|
| Use archiver=1 for detail | Consistently reveals magnets |
| Keep fallback to normal detail | Handles cases where archiver is missing content |
| Add source aliases (x1080, 1080x) | Avoid config errors |
| Default section map includes 5479/5206/5207/5208 | Matches common usage while allowing overrides |

## Issues Encountered
| Issue | Resolution |
|-------|------------|
|       |            |

## Resources
- Spec: /Users/dala/Desktop/SubNotifyHub/docs/superpowers/specs/2026-03-15-x1080x-design.md

## Visual/Browser Findings
- Archiver pages showed magnets where normal pages did not

---

## 2026-03-15：CF 访问链路统一化盘点

### 现状总览
- 访问策略分散在 `sehuatang/t66y/x1080x` 三个插件内，存在重复逻辑（challenge 判定、回退链路、日志口径）。
- `browser_profiles` 已具备统一身份档案能力（按 source/domain/ua/proxy/locale/timezone/viewport 生成稳定 profile key）。
- `browser_playwright` 已具备挑战恢复能力（等待挑战清除、一次重建会话重试、cookie 导入导出、pass_check）。

### 已确认的关键契约
- `sehuatang`：`auto` 模式为 `http -> fs -> browser`，并使用 `page_signals` 做 blocker/success 判定。
- `t66y`：仅在 `looks_like_challenge` 命中时从 HTTP 回退到 FlareSolverr。
- `x1080x`：队列感知（browser 队列优先浏览器）、支持 bootstrap 与 seed cookies 导入。
- `run_job`：候选与详情统一走 staging（`crawler.discovered_items`）并支持 detail 重试队列。

### 主要问题
- 各插件自带 fetch 链导致策略散落，新增来源或调整策略时需要多点修改。
- `circuit_breaker` 已实现但未接入任何访问路径，无法统一抑制失败风暴。
- `sehua.py` 仍在仓库但未注册到插件表，属于遗留代码噪音。
- 前端配置文案将 FlareSolverr 放在“投递配置”卡片中，认知上与“采集访问策略”耦合不清。
- `ensure_browser_fetcher_for_ctx` 在 `manager` 切换 source/domain 时仅 `pop(browser_profile)`，未同步关闭旧 `browser_fetcher`，存在跨源切换时的浏览器会话泄漏风险。
- 插件缓存键未包含 `x1080x_seed_cookies`，运行时改 CK 可能无法触发插件实例重建，导致新 CK 不生效直到进程重启或缓存键被其它字段间接变更。

### 可利用资产（无需重造轮子）
- `ensure_browser_fetcher_for_ctx`：可作为统一浏览器会话入口。
- `anti_bot.looks_like_challenge + page_signals`：可作为统一挑战判定底座。
- `run_job` 的 detail 队列回退与 staging 状态：可直接复用作为编排结果落盘。

### PR-1 落地结论（2026-03-15）
- 已修复：当 `browser_profile_manager` 发生 source/domain 切换导致 `current_profile` 清空时，旧 `browser_fetcher` 会在新 fetcher 创建后被显式关闭，避免会话泄漏。
- 已修复：插件缓存键已覆盖 `x1080x_seed_cookies`，运行时更新 seed cookie 会触发 `get_plugins` 重建实例，不再依赖进程重启。
- 测试验证：
  - 新增 source 切换关闭旧 fetcher 用例，修复前红灯、修复后绿灯。
  - 新增插件缓存键 seed cookie 变更用例，修复前红灯、修复后绿灯。

### PR-2 落地结论（2026-03-15）
- 已新增：统一文本访问编排器 `fetch_text_with_challenge_fallback`，收敛“主路径抓取 + challenge/空壳回退”的通用控制流，并输出结构化结果（`fetcher/chain/fallback/challenge_seen/fallback_reason`）。
- 已迁移：`t66y._get_html` 切到编排器执行，行为保持兼容：
  - 主链路正常页直接返回；
  - challenge/空页/异常时回退 FlareSolverr；
  - FlareSolverr 异常时回退到主链路结果（与旧行为一致）。
- 覆盖测试：
  - 编排器规则测试（主链路成功、challenge 回退、fallback 失败回退主链路、主链路异常后恢复）。
  - t66y challenge 场景下确实触发 FlareSolverr 回退。

### PR-3 落地结论（2026-03-15）
- 已新增：`fetch_with_assessed_fallback_chain`，支持多阶段链路在“页面评估不达标”时自动降级，同时统一维护 `chain/fallback/fallback_reason`。
- 已迁移：`sehuatang auto` 的 `http -> fs -> browser` 分支改为调用编排器，保留以下行为不变：
  - 先尝试 HTTP；
  - 页面拦截/关键节点缺失时继续降级；
  - 维持原有告警文案与回退原因聚合逻辑。
- 已修复：browser 模式与 auto 最终 browser 分支会透传 `warmup_retry`，解决 `test_fetch_html_browser_mode_warmup_retries_after_login_wall` 的历史失败。
- 回归结果：`tests/unit/crawler` 全量通过（58 passed）。

### PR-4 落地结论（2026-03-15）
- 已迁移：`x1080x._get_html` 使用 `fetch_text_with_challenge_fallback` 统一处理 `http->fs` challenge 回退。
- 已迁移：`x1080x._fetch_html` 使用 `fetch_with_assessed_fallback_chain` 统一处理 queue-aware 回退顺序：
  - browser 队列：`browser -> http`
  - http 队列：`http -> browser`
- 兼容语义已保留：当第二阶段返回空 HTML 时，继续返回第一阶段的非空结果（避免历史行为回归）。
- 测试覆盖：
  - 新增 `test_x1080x_fetch_chain.py` 覆盖优先级、challenge 回退、空回退兜底。
  - 回归结果：`tests/unit/crawler` 全量通过（63 passed）。

### PR-5 落地结论（2026-03-15）
- 已增强：`circuit_breaker` 增加 `snapshot`、策略读取（ctx/env）和全局 breaker 复用能力。
- 已接入：`access_orchestrator` 在链路执行时统一完成熔断动作：
  - 请求前 `wait_if_open`
  - 请求后按可用性 `record_success/record_failure`
  - 将 `circuit_*` 状态字段透传到 outcome/meta（用于观测）
- 已落地到插件链路：
  - `t66y._get_html`（`http->fs`）
  - `sehuatang._fetch_html(mode=auto)`（`http->fs->browser`）
  - `x1080x._fetch_html`（queue-aware）
- 回归结果：`tests/unit/crawler` 全量通过（65 passed）。

### PR-6 落地结论（2026-03-15）
- 已打通 `crawler_circuit_*` 的全链路配置：ENV/overrides -> `CrawlerConfig` -> runtime ctx -> plugin policy。
- 已完成管理端配置可视化：
  - 配置页可直接设置熔断失败阈值、冷却秒数、抖动秒数。
  - 保存后通过 worker 热更新生效，无需重启服务。
- 已补齐观测链路：
  - 状态接口增加 `circuit.config/stats/hosts`，可看到 open host 数、最大失败计数、最长剩余冷却、Top hosts。
  - 页面状态卡新增 `CF 熔断` 行，便于快速判断当前“是否在冷却风暴”。
- 已验证回归：`tests/unit/crawler` 全量通过（67 passed）。

### PR-7 落地结论（2026-03-15）
- 管理页状态卡里的 `订阅扫描/队列` 已从占位字段改为真实后端聚合数据。
- 状态接口新增 `subs/queue` 结构后，前端可直接显示当前扫描活跃度与采集/投递积压情况，减少“要切到多个 Tab 才能判断系统状态”的操作成本。
- 该改造保持 best-effort 语义：相关表缺失或池未就绪时返回 `ok=false`，页面显示“未就绪”，不会因状态接口报错影响主流程。

---

## 2026-03-22：项目维护性与屎山风险审计

### 体量与热点
- Python 文件约 `1000` 个，代码分布集中在 `tg_bot / core / services / tests / notifier / integrations`。
- 超长文件/热点模块集中在：
  - `services/crawler/usecases.py`
  - `tg_bot/app/dispatcher.py`
  - `application/usecases/share_resolver/usecase.py`
  - `services/pages/view_models.py`
  - `admin/routes_config.py`

### 超长函数（高优先级）
- `application/usecases/share_resolver/usecase.py::_resolve_tmdb_for_share` 约 `1013` 行
- `tg_bot/features/cloud115/offline_submit_usecase.py::handle_cloud115_offline` 约 `884` 行
- `tg_bot/features/hotlist/ui_router.py::handle_hotlist_callback` 约 `752` 行
- `application/usecases/share_resolver/tmdb_lookup.py::build_candidate_sets` 约 `676` 行
- `tg_bot/app/dispatcher.py::_process_update_inner` 约 `651` 行
- `services/pages/view_models.py::build_dashboard_context` 约 `550` 行
- `services/crawler/usecases.py::status` 约 `395` 行

### 分层违规（`check_layering` 实测）
- 共发现 `27` 个 violation。
- 代表性问题：
  - `core/services/hdhive_checkin.py` 直接依赖 `tg_bot.features.*`
  - `integrations/tmdb_gateway.py`、`integrations/tmdb_match/*` 直接依赖 `settings.*`
  - `domain/events.py`、`domain/share115/url.py` 等 `domain` 模块直接依赖 `core.logging`
  - `application/usecases/share_resolver/*` 直接 import `integrations.*`

### 异常吞噬与日志语义问题
- `except Exception` 使用最重的文件包括：
  - `services/crawler/usecases.py`（48 次）
  - `tg_bot/features/share/callbacks.py`（40 次）
  - `web_access/executors/stealth_backends/cloak_backend.py`（38 次）
  - `services/pages/view_models.py`（38 次）
  - `tg_bot/features/hdhive/action_discovery.py`（34 次）
- 多处日志上下文疑似复制粘贴污染，典型表现为错误 site/key 与真实代码块不一致，增加排障成本。

### 具体坏味道样本
- `admin/routes_config.py::save_admin_config`
  - 路由层承担 payload 解析、占位符过滤、HDHive 特殊合并、`.env` 写入、reload、hot apply、rollback、restart hint。
- `services/pages/view_models.py::build_dashboard_context`
  - 同时处理 recent store、Emby、TMDB、Douban、IMDb、Bangumi、fallback 逻辑和最终展示结构。
- `application/usecases/share_resolver/usecase.py::_resolve_tmdb_for_share`
  - 单函数串联缓存、快照、TMDB、115、持久化、日志、流程分支，已超过可安全局部修改的复杂度。

### 当前 guardrails 的现实状态
- `tools/check_layering.py` 有效，能发现真实越层。
- `tools/check_modularity.py` 当前主要盯改动文件，对历史热点约束有限。
- `docs/MODULE_STRUCTURE.md` 等文档存在，但与当前真实依赖图已经出现漂移。

### 维护性治理结论
- 第一优先级不是“继续开发新功能”，而是先止住继续恶化：
  - 将分层检查纳入 CI
  - 限制新增巨型函数
  - 收敛兜底异常
- 第二优先级是拆热点：
  - `share_resolver`
  - `tg_bot dispatcher`
  - `dashboard context`
  - `crawler status/items`
  - `config save`

### 2026-03-22：实施进展补充
- PR-0 已落地：
  - `tools.check_layering` 新增 `--baseline`，并已将当前 `27` 条 violation 固化到 `tools/baselines/check_layering.txt`
  - CI `lint` job 已接入 `check_layering --baseline`、`check_modularity` 和非阻塞 `scan_swallowed_exceptions --summary`
  - `check_modularity` 在 CI 中固定阈值：
    - `MODULARITY_MAX_FUNC_LINES=200`
    - `MODULARITY_MAX_FILE_LINES=1500`
    - `MODULARITY_MAX_COMPLEXITY=12`
  - 团队异常规则已补到 `docs/EXCEPTION_HANDLING.md`：仅边界层允许宽泛 `except Exception`
- PR-6（AI Search 历史）当前确认的根因：
  - `session_id` 埋在 `summary_json` 内，`get_by_session_id` 仅扫描最近 `500` 条，旧记录会被直接漏掉
  - 修复必须同时覆盖：schema 升级、旧数据回填、显式列写入、索引查询、调用方透传
  - 现有新测试已经锁定两个硬行为：
    - 新写入记录支持 `record(..., session_id=...)` 后按 `session_id` 直查
    - 旧库首次打开时可幂等补列并回填，且能命中超过 `500` 条之外的老记录
  - `session_id` 的主要消费方是 `AiSearchUsecase.get_sources()`，底层 store 一旦改成按列查询，外层 sources 拉取接口会自动受益
  - `session_id` 语义只属于 `kind='search'` 历史；`fetch/map` 等分支无需强行填值，保持 `NULL/空` 更符合现有接口语义

### 2026-03-22：PR-1 share_resolver 拆分前置发现
- `_resolve_tmdb_for_share` 虽然超过 `1000` 行，但很多重逻辑已经外置到：
  - `snapshot.fetch_share_evidence`
  - `tmdb_lookup.pre_resolve_from_names_and_caches`
  - `tmdb_lookup.build_candidate_sets`
  - `decide.decide_best_candidate`
  - `persist.finalize`
- 因此 PR-1 的核心不是“重写算法”，而是把 usecase 内部的流程编排和中间状态收敛成稳定 orchestrator。
- 现有 share resolver 测试大量直接 monkeypatch `application.usecases.share_resolver.usecase` 模块上的符号（如 `fetch_share_evidence / build_candidate_sets / finalize`），所以重构后仍需保持这些 module-level 调用边界存在。
- 显式 `TMDB ID` 分支当前直接持久化并返回，不走 `finalize`；后续若按计划统一到 `flow_finalize`，必须额外小心返回 payload 和日志时机不能漂移。
- 当前 usecase 主体已经能明显切成 6 段：

### 2026-03-22：PR-3 dashboard / crawler 拆分结果
- `services/pages/view_models.py::build_dashboard_context` 已降为薄 orchestrator：
  - 通过 `asyncio.gather` 并行收集 `recent/watch/discovery/service` 4 个 loader patch
  - loader 内部各自处理 best-effort / fallback，主函数只负责 merge
- `services/crawler/usecases.py::status` 已完成“查询 helper + response builder”分离：
  - 配置快照、DB 健康、CD2 健康、circuit、subscription、queue 各自独立
  - `status` 入口只保留编排和 `_resp_ok` 组装调用
- `services/crawler/usecases.py::items` 已完成“参数解析 / 查询 / row mapping / response builder”分离：
  - `parse_items_query` 锁住旧参数语义
  - `map_item_row` 收拢 `preview_images -> cover_url/status`
  - `query_items_page` 只负责 SQL 与分页元数据
- PR-3 验证结果：
  - 新增 targeted tests 已通过
  - 既有 crawler 相关回归已通过
  - `tests/unit` 与 `tests/integration` 本地全绿

### 2026-03-22：PR-4 admin config 下沉结果
- `/admin/api/config/get` 与 `/admin/api/config/save` 现已统一委托 `services.admin_config.usecases.AdminConfigUsecase`
- `AdminConfigUsecase` 已成为唯一 canonical config save service：
  - `build_unified_config()` 负责统一配置读取与 HDHive next-run best-effort 注入
  - `save_unified_config()` 负责 payload 遍历、masked secret 过滤、HDHive 合并、persist、reload/apply、rollback、restart hint
- `admin/routes_config.py::save_admin_config` 已降到 `5` 行，route 层只剩 request body + auth + usecase 调用
- 为兼容现有 route-level monkeypatch tests，采用了 hook 注入而不是粗暴搬 helper：
  - route 模块上的 `load_env_file / reload_settings / _apply_runtime_settings / _merge_hdhive_accounts / _iter_payload_fields` 仍然可被测试 patch
  - 业务所有权则已迁到 usecase 内部
- PR-4 验证结果：
  - targeted tests 已覆盖：`build_unified_config`、masked secret ignore、rollback、TypeError fallback、route delegation
  - `tests/unit + tests/integration` 本地全绿
  - `prepare`：`init_db / cleanup_pending / parse_share_url / read cache / receive_code 回填`
  - `evidence+hints`：`fetch_share_evidence / build_hint_pack / cache_conflict_guard / sig validation`
  - `pre_resolve`：`pre_resolve_from_names_and_caches`
  - `candidates`：`build_candidate_sets`
  - `decide`：`decide_best_candidate`
  - `finalize`：统一落盘与结果返回
- `finalize()` 的调用参数已经接近“状态对象展开”，说明用 `ResolveShareState` 承接流程中间态是顺手的，不需要再硬造第二套字段命名。
- 测试对 `usecase.py` 的 monkeypatch 范围比预想更大，至少包括：
  - `fetch_share_evidence`
  - `build_hint_pack`
  - `pre_resolve_from_names_and_caches`
  - `build_candidate_sets`
  - `decide_best_candidate`
  - `finalize`
- 因此新 `flow_*` 模块应该由 `usecase.py` 主动把这些依赖作为参数传进去，避免 helper 直接重新 import concrete symbol，破坏现有测试替身注入点。
- 当前第一轮重构结果：
  - `usecase.py` 主入口已降到 `96` 行，满足 `<120` 目标
  - `flow_prepare.py / flow_explicit.py` 控制在 `150` 行内
  - `flow_candidates.py` 文件仍然很大，但目前主要靠多个内部 helper 分摊复杂度，未突破当前文件长度门禁（`1500`）

### 2026-03-22：PR-2 dispatcher 拆分前置与落地发现
- `_process_update_inner` 现已缩到 `6` 行，真正只做：
  - 判断 callback / message 路径
  - 构造统一 `UpdateContext`
  - 调 `process_callback_update(...)` 或 `process_message_update(...)`
- 已新增模块：
  - `tg_bot/app/dispatch_callback.py`
  - `tg_bot/app/dispatch_message.py`
  - `tg_bot/app/dispatch_audit.py`
  - `tg_bot/app/dispatch_text_enrichment.py`
- 现有行为已用 targeted tests 钉住：
  - callback 与 message 分流
  - `edited_message` 仅放行命令型编辑
  - `text_link` 与 inline keyboard URL 合并顺序保持“先实体、后按钮”
  - inline callback 无 message 时 graceful fail
  - 未授权 callback / message 的回复语义保持不变
- `ruff` 已安装到虚拟环境，当前版本为 `0.15.7`
- 为兼容新版 `ruff`，`tools/check_modularity.py` 已改为使用：
  - `--config lint.mccabe.max-complexity=<N>`
  - 不再依赖已移除的 `--max-complexity` CLI 参数
- 本地 `check_modularity` 仍会在“无有效 git diff 时 fallback 检查旧文件”场景命中仓库现存热点：
  - `notifier/service/dispatch.py::register_plugin_parsers_and_handlers` 复杂度 `21 > 12`
  - 这不是 PR-2 新引入问题，而是当前工作区 diff 判定失效时暴露出的历史债

---

## 2026-03-23：Top 10 Skills 榜单与项目适配度结论

### 项目画像
- 主体是 `Python 3.12 + FastAPI + Pydantic + httpx + pytest` 的大体量仓库，不是前端主导项目。
- 仓库同时包含 `admin / api / crawler / tg_bot / notifier / integrations / web_access / tests / docs / CI`，属于上下文负载很高的多模块工程。
- 当前价值最高的技能方向不是“前端设计类”或“命令壳子类”，而是：
  - 长任务规划
  - 调试与验证
  - 上下文治理
  - 多模块重构与代码审查

### 按项目适配度排序（不是按热度）
1. `Superpowers`
   - 最适合当前项目。
   - 对大仓的 `TDD / systematic debugging / writing-plans / verification-before-completion / code review` 非常对症。
2. `Planning with Files`
   - 适合当前项目的复杂任务和调研任务。
   - 项目规则本身已经明确要求复杂任务启用。
3. `Context Engineering Skills`
   - 很适合这个模块多、上下文长、历史包袱重的仓库。
   - 尤其是 `filesystem-context / multi-agent-patterns / memory-systems / tool-design` 这些主题。
4. `Anthropic Official Skills`
   - 适合作为参考实现和补充方法论。
   - 其中 `skill-creator` 对你后续沉淀项目私有技能最有价值。
5. `Awesome Agent Skills`
   - 更适合作为“索引仓库”，不是整包安装目标。
   - 当你缺专项技能时再去里面挑单点。
6. `MiniMax Skills`
   - 有一定适配度，但不是当前项目的高优先级。
   - 更像通用集合包，增益不如前三项直接。
7. `Composio Skills`
   - 只有在项目明显要扩 SaaS 自动化、多外部工具联动时才更值。
   - 当前项目虽然有 integrations，但重心不是 SaaS workflow 自动化。
8. `SuperClaude Framework`
   - 不太适合当前环境。
   - 它更偏命令框架，和现有 `Codex + AGENTS + skills` 体系容易职责重叠。
9. `Vercel Agent Skills`
   - 不太适合当前项目。
   - 该项目不是 `React / Next.js / Vercel` 主导，收益明显偏低。
10. `Antfu Skills`
   - 对当前项目帮助最小。
   - 更偏个人前端工程实践，不是这个 Python/crawler/tg bot 仓库的主战场。

### 结论
- 真正适合当前项目长期保留的核心组合是：
  - `Superpowers`
  - `Planning with Files`
  - `Context Engineering Skills`
  - `Anthropic Official Skills`（更偏参考/补充）
- 不建议因为热度去追：
  - `SuperClaude Framework`
  - `Vercel Agent Skills`
  - `Antfu Skills`

## 2026-03-24：热点收缩 2.0 / PR-16 收口结论

### 这刀真正干了什么
- `application/usecases/share_resolver` 的真热点已经按计划切成“新承接模块 + 旧入口薄 facade”的结构，没去碰已经薄化的 facade 名字和外部契约。
- 新增 5 个真实承接模块：
  - `application/usecases/share_resolver/pre_resolve_support.py`
  - `application/usecases/share_resolver/flow_candidate_helpers.py`
  - `application/usecases/share_resolver/hints/hints_parts.py`
  - `application/usecases/share_resolver/tmdb_lookup_parts.py`
  - `application/usecases/share_resolver/candidate_merge_parts.py`
- 旧入口已降级为薄委托：
  - `pre_resolve.py`
  - `flow_candidates.py`
  - `hints/hints_core.py`
  - `tmdb_lookup_flow.py`
  - `candidate_merge.py`

### 结构结果
- `ResolveShareState` 没被替换，仍然是跨阶段唯一长期真相源；这刀只是把阶段 helper 拆出去，不是再造一套 state。
- `flow_candidates.py` 现在只剩 `12` 行 facade，`tmdb_lookup_flow.py` 只剩 `39` 行，`hints_core.py` 只剩 `121` 行，说明 facade 已经真的瘦了，不是“名字变了，肉还在”。
- 真正厚的实现文件目前集中在新承接层：
  - `pre_resolve_support.py`: `981`
  - `flow_candidate_helpers.py`: `887`
  - `hints_parts.py`: `903`
  - `tmdb_lookup_parts.py`: `903`
  - `candidate_merge_parts.py`: `707`
- 这符合 PR-16 的目标：不再让旧 public facade 长胖，同时把复杂度明确收口到内部阶段模块。

### 额外修复的真实问题
- `hints_parts._get_tmdb_matcher()` 原先是典型假 fallback：
  - 先调 `tmdb_lookup.tmdb()`
  - 炸了再调 `tmdb_factory`
  - 但 `tmdb_factory` 本身仍是 `ports_access.tmdb()`，在无 bootstrap registry 的测试环境会再次抛 `ConfigurationError`
- 现已改成三段降级：
  - 先走旧 live path
  - 再走注入 factory
  - 最后退到本地轻量 matcher
- 这样既保住线上注入链，也不会让 hint-pack 的 clean-title / TV-hint 逻辑在单测环境裸奔摔死。
- 顺手还修掉一个历史测试缺陷：
  - `tests/property/test_pre_resolve_properties.py` 顶层 hypothesis 测试误带 `self` 形参，导致 pytest 把它当 fixture 去找。

### 定向验证结果
- 新增 `tests/unit/test_share_resolver_hotspots_pr16.py`，先红后绿，锁定：
  - 5 个新模块必须存在
  - `pre_resolve / flow_candidates / hints_core / tmdb_lookup_flow / candidate_merge` 必须真实委托到新模块
- 关键回归已通过：
  - `tests/unit/test_share_resolver_flow_types.py`
  - `tests/unit/test_share_resolver_e2e_external_id_lock.py`
  - `tests/unit/test_force_mt_keeps_locked_candidate.py`
  - `tests/unit/test_external_id_lock_short_circuit.py`
  - `tests/unit/test_pre_resolve_imdb_conflict_tv_vs_movie.py`
  - `tests/unit/test_decision_weak_single_logging_and_flags.py`
  - `tests/unit/test_clean_title_extract_forwarded.py`
  - `tests/unit/test_single_video_evidence_level.py`
  - `tests/unit/test_dts51_season_and_force_mt.py`
  - `tests/unit/test_hint_text_raw_and_tv_hint.py`
  - `tests/property/test_pre_resolve_properties.py`
  - `tests/property/test_candidate_merge_properties.py`
- 结构门禁已通过：
  - `ruff check`
  - `compileall`
  - `tools.check_modularity --paths application/usecases/share_resolver ...`
  - `tools.check_layering --baseline ...`
  - `tools.scan_swallowed_exceptions --changed-only --brief`

### 当前主线判断
- `PR-16` 已完成。
- 下一刀按计划切入 `PR-17`：
  - `douban_hotlist/store.py`
  - `douban_hotlist/resolver.py`
  - `douban_hotlist/parser.py`
  - `notifier/service/enrich_covers.py`
  - `notifier/worker.py`
  - 如有必要，补刀 `integrations/share115/share115_resolve.py` 的残余内部 helper。

## 2026-03-24：热点收缩 2.0 / PR-17 第一段结论

### 已经收掉的热点
- `douban_hotlist/parser.py` 已从 `833 -> 84` 行，彻底降成 facade。
- 新增真实承接模块：
  - `douban_hotlist/parser_subject_ops.py`
  - `douban_hotlist/parser_hotlist_ops.py`
- 旧入口和 compat helper 仍在 `parser.py` 暴露：
  - `extract_imdb_id_from_html`
  - `parse_subject_meta`
  - `parse_subject_aka`
  - `parse_hotlist_page`
  - `parse_hotlist_api_items`
  - `compute_items_hash`
  - 以及 `parser_extract` 仍会走到的 `_extract_hotlist_title_from_html / _parse_hotlist_items_from_next_data / _parse_hotlist_items_from_html / _extract_api_title / _iter_api_raw_items / _map_api_hotlist_item`
- `notifier/worker.py` 已完成第一段薄化：
  - 新增 `notifier/worker_enqueue_flow.py`
  - 新增 `notifier/worker_runtime_flow.py`
  - 旧 `enqueue / _run_loop` 相关入口真实委托到新模块
  - 文件体量 `769 -> 704`

### 这段拆法为什么是对的
- `parser.py` 这次不是“拆几个文件摆着好看”，而是明确切成：
  - subject 页面元信息/IMDb/AKA/季号推断
  - hotlist 列表页/API 项解析与 hash
- `parser_extract.py` 依赖的 compat helper 没断，所以之前三期 exact-name contract 没被打回去。
- `worker.py` 则先把最容易回弹的两段收掉：
  - 入队链
  - 主循环/补偿链
- 这样既保住了现有 monkeypatch tests，又给下一刀继续下沉 `_handle_handler_failure` 周边逻辑留出了清晰挂点。

### 定向验证结果
- 新增 `tests/unit/test_residual_hotspots_pr17.py`，先红后绿，锁定：
  - `parser_subject_ops / parser_hotlist_ops / worker_enqueue_flow / worker_runtime_flow` 必须存在
  - `douban_hotlist.parser` 的旧 public 入口必须真实委托到新模块
  - `NotificationWorker.enqueue / _run_loop` 必须真实委托到新模块
- 回归通过：
  - `tests/unit/test_residual_hotspots_pr17.py`
  - `tests/unit/test_notifier_pipeline_pr6.py`
  - `tests/unit/test_worker_enqueue_result.py`
  - `tests/unit/test_hotlist_pr4.py`
- 结构门禁通过：
  - `ruff check`
  - `compileall`
  - `tools.check_modularity --paths ...`
  - `tools.check_layering --baseline ...`
  - `tools.scan_swallowed_exceptions --changed-only --brief`

### 当前主线判断
- `PR-17` 已完成第一段，真正落地的是：
  - `douban_hotlist/parser.py`
  - `notifier/worker.py`
- 下一刀继续按原顺序推进剩余残余热点：
  - `douban_hotlist/store.py`
  - `douban_hotlist/resolver.py`
  - `notifier/service/enrich_covers.py`
  - 如有必要，补刀 `integrations/share115/share115_resolve.py`

## 2026-03-24：热点收缩 2.0 / PR-17 最终收口结论

### 这刀最终把哪些残余热点真正收掉了
- `douban_hotlist/store.py` 已从 `966 -> 158` 行，降成 facade。
- `douban_hotlist/resolver.py` 已从 `940 -> 317` 行，降成 facade。
- `notifier/service/enrich_covers.py` 已从 `777 -> 276` 行，降成 facade。
- `integrations/share115/share115_resolve.py` 已从 `1011 -> 40` 行，降成 compat facade。

### 新承接模块与兼容点
- hotlist store / resolver 承接层：
  - `store_shared.py`
  - `store_subscription_ops.py`
  - `store_ignore_ops.py`
  - `store_seen_auto_ops.py`
  - `store_snapshot_ops.py`
  - `resolver_context_ops.py`
  - `resolver_tmdb_ops.py`
  - `resolver_subscription_ops.py`
- notifier 封面链承接层：
  - `enrich_covers_shared.py`
  - `enrich_covers_local_ops.py`
  - `enrich_covers_remote_ops.py`
  - `enrich_covers_probe_ops.py`
- share115 兼容层：
  - `share115_resolve_helpers.py` 接住原 helper 群
  - `share115_resolve.py` 保留旧入口与旧 import path
  - `get_kv_store_async` compat patch 点已恢复，旧 monkeypatch 测试不需要迁移

### 这刀为什么算“严格收口”而不是半吊子拆文件
- 旧入口没删，旧 import path 没变，但主逻辑已经不再赖在老文件里。
- `enrich_covers.py` 和 `share115_resolve.py` 的兼容点不是嘴上说保留，而是反向让新 flow 真走旧 patch 点，保证历史测试和历史注入位不失效。
- 这意味着 `PR-17` 不是“把大文件换个文件名继续胖”，而是真把兼容层和实现层剥开了。

### 定向验证结论
- `tests/unit/test_residual_hotspots_pr17.py`
- `tests/unit/test_hotlist_pr4.py`
- `tests/unit/test_hotlist_list_degrade.py`
- `tests/unit/test_notifier_pipeline_pr6.py`
- `tests/unit/test_emby_backdrop_images_probe.py`
- `tests/unit/test_share115_resolve_contract.py`
- `ruff / compileall / check_modularity --paths / check_layering / scan_swallowed_exceptions`

结论：
- `PR-17` 已彻底收口，不再是“第一段进行中”。
- 下一刀可以安全推进 `PR-18 Guardrails 2.0`，把这些新瘦下来的热点正式纳入锁门清单。

## 2026-03-24：热点收缩 2.0 / PR-18 Guardrails 2.0 收口结论

### 为什么这刀必须补
- 前面 `PR-10 ~ PR-17` 已经把一批危险胖点瘦下来了，但 guardrail 还停在上一轮 bundle。
- 如果不把这些新热点同步进 CI / pre-commit / contract / 文档，后面谁都能把 `CrawlerAdminUsecase`、`telegram_api`、`MediaScanner` 这类文件慢慢塞胖回去，CI 还一脸无辜。

### 这刀真正做了什么
- `services/crawler/usecases.py` 再次收口：
  - 新增 `services/crawler/status_query_handlers.py`
  - 新增 `services/crawler/item_query_handlers.py`
  - 旧 helper 导出继续保留，但实现已经改成薄包装
  - 文件体量 `1365 -> 1061`
- strict hotspot bundle 正式扩容：
  - `services/crawler/usecases.py`
  - `crawler/service_loops.py`
  - `tg_bot/features/hdhive/action_discovery.py`
  - `tg_bot/infra/telegram_api.py`
  - `services/dedup/services/scanner.py`
  - `integrations/cd2_client.py`
  - `integrations/cloud115/client.py`
- 锁门面同步更新：
  - `docs/GOVERNANCE_LEDGER.md`
  - `docs/CI_LAYERED_STRATEGY.md`
  - `.pre-commit-config.yaml`
  - `.github/workflows/ci.yml`
- 新增最终契约测试：
  - `tests/contract/test_hotspot_guardrails_phase2_contract.py`

### 这刀解决的真实风险
- `services/crawler/usecases.py` 原本还卡在 `1200` 行 guardrail 之外，`query_queue_status / query_items_page` 复杂度也超限。
- 现在不仅过了 strict hotspot `check_modularity --paths ...`，还把 contract step 也补进 PR gate，避免“文档写了、CI 没跑、守门员睡着了”的假锁门。

### 最终验证结论
- 定向 unit + contract 组合回归已通过：
  - `tests/unit/test_crawler_usecases_pr3.py`
  - `tests/unit/test_crawler_admin_handlers_pr10.py`
  - `tests/unit/crawler/test_run_job_stage_flow_pr11.py`
  - `tests/unit/test_crawler_service_stage_flow_pr11.py`
  - `tests/unit/test_hdhive_action_discovery_pr12.py`
  - `tests/unit/test_telegram_api_pr13.py`
  - `tests/unit/test_storage_clients_pr14.py`
  - `tests/unit/test_dedup_scan_store_pr8.py`
  - `tests/contract/test_plan3_alignment_contract.py`
  - `tests/contract/test_governance_guardrails_contract.py`
  - `tests/contract/test_governance_phase_d_contract.py`
  - `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- 全套门禁已通过：
  - `ruff check .`
  - `ruff format --check .`
  - `compileall -q .`
  - `tools.check_layering --baseline ...`
  - `tools.check_modularity`
  - 扩容后的 strict hotspot `tools.check_modularity --paths ...`
  - `tools.scan_swallowed_exceptions --changed-only --brief`

### 当前主线判断
- `PR-18` 已完成。
- `SubNotifyHub 下一阶段屎山整理优化计划（热点收缩 2.0）` 到此收口完成。
- 后续如果再开新一阶段，重点应该从“继续拆大胖文件”转向“预算治理 + 变更准入控制 + verified-dead 清理”，别又回到无边界拆仓库的老路上。

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-284 ~ PR-289` 复核结论

### 这组刀法真正收掉了什么
- `share_resolver.usecase.py` 这层主编排现在已经只认 canonical owner：
  - `pre_resolve.py`
  - `tmdb_candidate_flow.py`
  - `hints/hints_core.py`
  - `decision_rules.py`
  - `flow_candidate_helpers.py`
  - `snapshot_scan_flow.py`
- 这意味着 `PR-284 ~ PR-287` 的目标已经在当前仓态里落地：
  - 不再通过 `share_resolver.hints` 包根取 `build_hint_pack(...)`
  - 不再通过 `decide.py` 取 `decide_best_candidate(...)`
  - 不再通过 `flow_candidates.py` 取 `resolve_candidate_flow(...)`
  - 不再通过 `snapshot.py` 取 `fetch_share_evidence(...)`

### `PR-288` 与 `PR-289` 的结构结果
- `PR-288`：
  - `snapshot_support.py` 已存在并承接缓存、锁、并行扫描、强弱证据判断与结果 builder
  - `snapshot_scan_flow.py` 已改成直连 `snapshot_support`
  - `snapshot.py` 已退成 compat facade + helper re-export，不再继续冒充 helper owner
- `PR-289`：
  - `hints_support.py` 已承接 hint helper 真身
  - `hints_core.py` 已改成直连 `hints_support`
  - `hints_parts.py` 已恢复为 compat facade，只负责 runtime delegate 到 `hints_support / hints_pack_flow`

### 为什么这组收口算“结构真的掰直了”
- 以前最烦人的点，不是 facade 文件存在，而是内部主链自己也继续认 facade。
- 当前 share_resolver 这条线已经基本回到：
  - `usecase -> canonical flow`
  - `flow -> support/helper 真身`
  - `compat facade` 只给旧导入方与旧 patch 点兜底
- 这说明 `CD-011` 在 share_resolver 这一支上，已经从“拆 façade 造新皮”走到“主链 owner 真正回正”。

### 当前剩余风险与下一刀候选
- `hints_support.py` 仍有 mixed 气味：
  - 一边是 helper 真身
  - 一边还挂着 `build_hint_pack(...)` 这个 compat 入口
  - 如果继续顺 hints 线推进，下一刀最像样的是把 facade 入口和 helper owner 再彻底掰开
- `decision_rules.py` 仍保留对 `decide.py` 的 runtime fallback 回看：
  - 当前这条 fallback 有兼容价值，但结构上仍属于“canonical 认 compat 后门”
  - 是否继续收，要先确认现有 monkeypatch / provider 测试有没有把这层 fallback 锁成外部契约
- `integration.py` 仍是 deprecated 但带真实实现的厚 compat 模块：
  - 它不像 `flow_candidates.py` 这种已经瘦成薄壳
  - 更像一坨历史整合尸体还躺着，占噪音、误导 owner 认知
  - 这玩意儿后续很适合单开一刀做“只保 compat，不再保真身”

### 当前主线判断
- `CD-011` 在 share_resolver 这条近线已经推进到 `PR-289` 口径。
- 当前更大的问题不是代码主线没动，而是文档台账落后于仓态。
- 接下来最值当的方向不是重新开大坑，而是：
  - 继续扫剩余 mixed owner/facade
  - 优先挑 `hints_support.py` 或 `integration.py` 这种边界仍不干净、但切口清楚的对象

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-290` 复核结论

### 这刀收掉的是真后门，不是表面 import
- `PR-285` 已经把 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/usecase.py` 对 `decide.py` 的直接依赖收回 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/decision_rules.py`。
- 但 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/decision_rules.py` 自己的 `_tmdb_matcher()` 之前仍保留：
  - 先尝试 `ports_access.tmdb()`
  - 失败后回看 `decide.tmdb()`
- 这类 fallback 看着像保险，结构上其实还是 canonical owner 认 compat facade 的后门。

### 当前结构已经进一步掰直
- `decision_rules.py` 现已删除对 `decide.py` 的 runtime import。
- `_tmdb_matcher()` 只认 canonical `ports_access.tmdb()`。
- `decide.py` 继续保留给旧导入方和历史 monkeypatch 口兜底，但不再被 `decision_rules.py` 当 provider fallback。

### 为什么这刀值当优先砍
- `usecase.py` 直连 `decision_rules.py` 只是把 facade 从“明面 import”拿掉。
- 如果 `decision_rules.py` 内部还会在 provider 失败时偷偷回 `decide.py`，那 owner 边界本质上还是没收干净。
- `PR-290` 处理掉的是这类“你以为主链直了，其实内部还留了后门”的兼容债。

### 当前剩余候选更新
- `decision_rules.py` 已不再是下一刀候选。
- 目前更值得开的点只剩两类：
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_support.py`
    - helper owner 和 `build_hint_pack(...)` compat 入口仍混住
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py`
    - deprecated 但仍带真实实现，属于厚 compat 模块

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-291` 复核结论

### 这刀收的是 support 模块里的 facade 尾巴
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_core.py` 和 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_parts.py` 之前都已经只是薄壳。
- 但 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_support.py` 还额外挂着 `build_hint_pack(...) -> hints_pack_flow`，等于 support helper owner 自己又带了个 compat 入口。
- 这种结构最烦人的地方就在于名字叫 support，职责却没收干净，后面谁接手谁容易看歪。

### 当前结构已经更干净
- `hints_support.py` 现只保留 helper 真身与 `_build_hint_pack_impl(...)`。
- `build_hint_pack(...)` compat 入口只剩：
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_core.py`
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_parts.py`
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints_pack_flow.py`
- 这就把 hints 链重新压回“facade 在 facade 层，helper 在 support 层”的顺眼结构。

### 为什么这刀不是洁癖，是减少误导
- 如果 `hints_support.py` 继续暴露 `build_hint_pack(...)`，那它就会被误认成“也许可以直接当 public entry 用”的半公开模块。
- 这会让 compat 层和 helper owner 再次混住，跟前面刚掰直的 `hints_parts / hints_core / hints_pack_flow` 边界打架。
- `PR-291` 处理掉的是这种“功能没坏，但结构还在放烟雾弹”的债。

### 当前剩余候选更新
- `hints_support.py` 已不再是下一刀候选。
- 当前最像样、最值当继续开的 compat 垃圾点就是：
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py`
    - deprecated 但仍带真实实现，属于厚 compat 模块

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-292` 复核结论

### 这刀先收掉 integration 里最像“重复 helper”的 3 段本地实现
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py` 虽然整体还是 deprecated 厚模块，但里头最明显的一块重复代码，是：
  - `detect_multi_season_markers(...)`
  - `detect_mixed_content(...)`
  - `detect_part_markers(...)`
- 这 3 段职责在 canonical `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_detection.py` 里早就有真身了。

### 当前结构已经往薄壳方向挪了一步
- `integration.py` 现在把这 3 个 helper 收成 wrapper，直连 `hints_detection`。
- 它仍保留旧接口返回字段：
  - `preferred_season`
  - `is_part_movie / part_number`
  - `is_mixed / has_movie_markers / has_tv_markers`
- 也就是说，对外 compat 口径没变，但本地重复实现已经撤掉了。

### 为什么这刀值得先开
- `integration.py` 整体还很厚，直接整模块压成薄壳容易一脚踩穿太多测试面。
- 先拿最像“重复 helper”的内容检测块开刀，收益高、边界清楚、回归面可控。
- 这属于典型的“先拔小刺，再准备剥大壳”，不是绕路。

### 当前剩余候选更新
- `integration.py` 还没彻底瘦成 facade，但已经少了 3 段本地重复 helper。
- 如果继续顺这条线往下推，最值当的下一刀就是：
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py`
    - `resolve_share_to_tmdb_optimized(...)` 主函数本体仍是厚 compat 真身

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-293` 复核结论

### 这刀把 integration 最大那坨真身从旧壳里拽出来了
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py` 在 `PR292` 之后虽然少了 3 段重复 helper，但最核心那段 `resolve_share_to_tmdb_optimized(...)` 仍然整段蹲在 deprecated facade 里。
- 这玩意儿最膈应人的地方，不是代码长，而是 owner 身份拧巴：
  - 外面看它像 compat 模块
  - 里面主函数却还是 canonical 真身
- 这种结构一旦继续存在，后面谁要补 monkeypatch、查入口、调测试，十有八九又会把壳当 owner。

### 当前结构已经掰成“support 扛真身，facade 只转发”
- 新增 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration_support.py` 承接主函数真身。
- `integration.py` 现在只做两件事：
  - 保留 `detect_multi_season_markers / detect_mixed_content / detect_part_markers` 这 3 个公开 compat wrapper
  - 把 `resolve_share_to_tmdb_optimized(...)` runtime delegate 到 `integration_support`
- 这样内容检测和主函数 owner 就都不再倒着依赖旧 facade，自个儿总算各回各家。

### 为什么这刀值当，而且比“继续抠 3 个 wrapper”更值钱
- `PR292` 收的是明显重复 helper，收益高但还没动 owner。
- `PR293` 收的是更本质的边界问题：
  - facade 不再自己持有主流程真身
  - 热点测试和 future monkeypatch 点都开始认 canonical `integration_support`
- 这就不是擦玻璃了，这是把门牌号给换正了。

### 当前剩余候选更新
- `integration.py` 现在已经不再是“厚 compat 真身”同类病灶。
- 如果后面还想继续顺着 `share_resolver` 清 compat 债，优先级应该回到重新扫全局剩余 facade / support mixed owner，而不是继续死盯 `resolve_share_to_tmdb_optimized(...)` 这块。

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-294` 复核结论

### 这刀收的是 hints 链里一个很滑头的静态绑定口
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints_pack_flow.py` 表面上已经是在复用共享 `_build_hint_pack_impl(...)`，乍一看像没啥问题。
- 但它之前的绑定方式是：
  - `from .hints import hints_core as _hints_core`
  - `_SHARED_HINT_PACK_BUILDER = vars(_hints_core)["_build" "_hint_pack_impl"]`
- 这就不是“调用谁”的问题了，而是“模块导入那一刻绑死到谁”的问题。包根 `share_resolver.hints` 上只要挂了 stale `hints_core` alias，后面主链就会悄摸摸踩旧实现。

### 当前结构已经回到 direct submodule 口径
- `hints_pack_flow.py` 现在改成 runtime 通过 `import_module("application.usecases.share_resolver.hints.hints_core")` 直连 canonical 子模块。
- `_build_hint_pack_payload(...)` 内部走：
  - `_SHARED_HINT_PACK_BUILDER`
  - 或 live `hints.hints_core._build_hint_pack_impl`
- 这样既把 owner 边界掰正了，又保住了现有测试和历史 monkeypatch 口，不是那种“结构干净了，测试全炸了”的莽夫式改法。

### 为什么这刀虽然小，但真该收
- compat 债最烦的从来不是那些明晃晃的厚模块，而是这种“功能复用了共享实现，但绑定时机还停留在老壳上”的阴角。
- 留着它，代码表面看起来都在走 canonical，实际上 import 时机一歪，照样能被 stale alias 截胡。
- 这种坑不大，摔人最膈应，早点填了省心。

### 当前剩余候选更新
- `hints_pack_flow.py` 已不再是 hints 包根 facade 的内部静态绑定点。
- 如果继续顺着 `share_resolver` 清 compat 债，下一步更适合重新扫还有没有类似“runtime 看着像 shared，导入时其实绑老壳”的残留，而不是继续围着 hints 链重复开刀。

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-295` 复核结论

### 这刀收的是 support 模块里一整段死重复主函数
- `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve.py` 本来就已经是 `pre_resolve_from_names_and_caches(...)` 的主入口。
- 结果 `/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve_support.py` 里还额外挂着一份一模一样的同名主函数。
- 这就不是“多一个备用实现”这么简单了，而是：
  - `pre_resolve.py` 像主入口
  - `pre_resolve_support.py` 又偷偷保存一份完整真身
- 结构上特别容易把 support 看成“也许也能直接拿来当主入口”的半公开模块，纯属放烟雾弹。

### 当前结构已经重新回到顺眼边界
- `pre_resolve.py` 继续保留 `pre_resolve_from_names_and_caches(...)` 主入口。
- `pre_resolve_support.py` 现在只剩 helper 真身，不再暴露重复的主函数实现。
- 顺手还清掉了一个因重复删除而失效的 `tmdb` 未使用 import，省得 lint 叨叨。

### 为什么这刀不算洁癖
- 这类 support 模块里的整段死重复，最坑的不是今天会不会出 bug，而是明天谁接手时会被误导。
- 尤其 pre-resolve 这种链路本来就有缓存、外部 ID、媒体类型偏好、seed 注入几层判断，真没必要再把主函数复制一份塞进 support 里添乱。
- 早点砍掉，后面扫 owner 边界时就不会老看到“双份真身谁算数”这种闹心事。

### 当前剩余候选更新
- `pre_resolve_support.py` 已回归纯 helper owner，不再是 mixed owner 候选。
- 继续往后推时，更值得重新全局扫还有没有别的 support / facade 模块残留“整段真身复制一份”的同类债，而不是继续在 pre-resolve 这块打转。

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-296` 复核结论

### 这刀把 integration facade 最后一点“自己干活”的毛边也刮掉了
- `PR293` 虽然已经把 `resolve_share_to_tmdb_optimized(...)` 主函数真身收回 [integration_support.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration_support.py)，
- 但 [integration.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/integration.py) 自己还留着：
  - `detect_multi_season_markers(...)`
  - `detect_mixed_content(...)`
  - `detect_part_markers(...)`
- 这 3 个 helper 虽然只是薄实现，但本质上还是 facade 在自己干活，不算彻底退壳。

### 当前结构已经彻底回到“integration_support 扛真身，integration 只转发”
- `integration_support.py` 现在是 detection helper 和主函数的唯一 canonical owner。
- `integration.py` 4 个公开入口都只通过 `_integration_support_module()` 转发：
  - 3 个 detection helper
  - `resolve_share_to_tmdb_optimized(...)`
- 这回 `integration.py` 终于不是“看着像 facade，手里还攥着点活”，而是真正意义上的 compat 壳。

### 为什么这刀虽然不大，但顺手一定得补
- 兼容债最恶心的地方就在这儿：大块真身都搬走了，最后留几根薄实现边角，看起来问题不大，时间一长又容易被当成 owner。
- 尤其 integration 这条链已经有了 `integration_support`，还让 facade 继续直连 `hints_detection`，就属于边界明明掰过了，又故意留半扇门没关严。
- 把这 3 个 helper 也赶回 canonical owner，整个 integration 链就彻底顺了。

### 当前剩余候选更新
- `integration.py` 已不再是候选，壳子已经收得挺干净。
- 后面继续扫时，更值当盯那些“facade / support 各有一小撮真活”或者“运行时 shared，导入时绑老壳”的残留点。

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-297` 复核结论

### 这刀收的是 pre_resolve_support 里 3 段“死了但还占坑”的 cache helper
- `PR295` 虽然已经把 `pre_resolve_from_names_and_caches(...)` 主函数从 [pre_resolve_support.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve_support.py) 里清掉了，
- 但 support 模块里还残留：
  - `_resolve_from_title_cache(...)`
  - `_resolve_from_weak_cache(...)`
  - `_resolve_from_series_cache(...)`
- 这 3 个 helper 在 [pre_resolve.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/pre_resolve.py) 里本来就有完整 canonical 实现，而且仓内也没人再去直接调 support 那份，纯属“看着像备用，实际是烟雾弹”。

### 当前结构已经彻底回到“pre_resolve 持有 cache helper，support 只保留真 helper”
- `pre_resolve.py` 继续作为 pre-resolve 主入口，并保留这 3 个 cache helper 的唯一 owner 身份。
- `pre_resolve_support.py` 现在不再暴露也不再定义这 3 个函数。
- 顺手还把 support 模块顶部那段过时说明改了，避免代码已经瘦了，文档嘴上还在吹自己管 cache validation。

### 为什么这刀值当，而且比继续深抠 pre_resolve 逻辑更干净
- 这种残留重复 helper 短期不一定炸，但特别容易污染判断：
  - monkeypatch 时不知道该补哪边
  - 搜索 owner 时会误以为 support 也能直接扛 cache validation
  - 后续再迁移时，容易把一份真实现和一份尸体一起拖着走
- 先把这种“尸体实现”清掉，后面再扫 compat 债时，视线会清爽很多，不至于老在 pre-resolve 这坨里踩幻影。

### 当前剩余候选更新
- `pre_resolve_support.py` 这条线现在已经从“混着主入口真身”收到了“纯 helper owner”，基本不值得继续围着打转。
- 下一步更合理的是重新全局扫 `share_resolver` 里还剩哪些 facade / support mixed owner 或 runtime 绑老壳的点，再挑最像 `PR288` 同类病灶的下手。

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-298` 复核结论

### 这刀把 snapshot facade 里最后一段 payload 真身也请出去了
- [snapshot.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/snapshot.py) 之前表面上已经是 facade：
  - `fetch_share_evidence(...)` 走 `snapshot_scan_flow`
- 但它内部还留着 `_fetch_share_evidence_impl(...)` 一整段本地 payload 逻辑，缓存、锁、并行扫描、异常收口全在壳里自己干。
- 这就属于典型的“门牌上写 compat，屋里还住着 owner”，看着不大，实际最容易把后来人绕晕。

### 当前结构已经回到“snapshot_scan_flow 扛 payload，snapshot 只保留 compat 入口”
- `snapshot_scan_flow.py` 继续作为 `_fetch_share_evidence_payload(...)` 的 canonical owner。
- `snapshot.py` 现在连 `_fetch_share_evidence_impl(...)` 都只做 runtime delegate，不再自己保存 payload 真身。
- 这样 public facade 和 canonical flow 的边界总算彻底掰顺了，不会再出现“公开入口薄了，私有补丁口还蹲着旧实现”的半吊子状态。

### 为什么这刀值得补，而且比继续深抠 snapshot_support 更值当
- 真正脏的不是 support helper 多不多，而是 facade 里还藏着一份能独立跑通主逻辑的 payload 真身。
- 留着它，后面谁搜 `_fetch_share_evidence_impl(...)`，很容易又误以为 `snapshot.py` 才是扫描 owner。
- 先把 owner 身份收干净，后续就算再动 support/helper，也是在明牌边界上操作，不会继续踩到 facade 幻影。

### 当前剩余候选更新
- `snapshot.py` 这条线现在也基本收干净了，不值得继续在这儿死磕。
- 后面更合理的是重新全局扫 `share_resolver` 里剩下的 facade / support mixed owner，挑下一个还在“壳里留真活”的点开刀。

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-299` 复核结论

### 这刀收的是 hints_parts 这种“表面是 facade，里头还混着 shared helper owner”的老别扭结构
- [hints_parts.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_parts.py) 之前看着已经不像大胖模块了，
- 但它实际上同时干了两件事：
  - 给历史导入路径当 compat facade
  - 自己再挂一份 shared helper 转发和 `build_hint_pack(...)` 入口
- 最拧巴的地方在于，这些 helper 的 canonical owner 已经被 `PR289 / PR294` 收回 [hints_core.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/hints_core.py)，`hints_parts.py` 再继续半壳半 owner 地杵着，就特别容易把边界看花。

### 当前结构已经收成“保留必要 compat 补丁口，其余 shared helper 跟随 canonical hints_core”
- `hints_parts.py` 现在通过 runtime `import_module(...)` 直连 live `hints.hints_core` 与 `hints.hints_support`。
- shared helper 和 `build_hint_pack(...)` 已统一改成回看 `hints_core`：
  - `_extract_message_state(...)`
  - `_collect_best_evidence(...)`
  - `_resolve_query_title_year(...)`
  - `_collect_evidence_texts(...)`
  - `_derive_episode_metrics(...)`
  - `_determine_force_media_type(...)`
  - `_compute_evidence_level(...)`
  - `_maybe_promote_single_video_evidence(...)`
  - `_extract_subtitle_group_info(...)`
  - `build_hint_pack(...)`
- 但 `_get_tmdb_matcher(...)` 和 `_build_hint_pack_impl(...)` 这两个口子故意没被硬抹掉：
  - 它们继续只回看 live `hints_support`
  - 这样能保住 `ports_access.tmdb` 失败后再试 legacy lookup 的历史 monkeypatch / fallback 语义
- 也就是说，这刀不是一股脑“全 alias 到 core”，而是把真正该留的 compat 补丁口留住，把其余 shared helper owner 身份收回 canonical。

### 为什么这刀比继续硬抠 tmdb_lookup 更值当
- `tmdb_lookup` 那条链已经被现有测试明牌锁成“故意留着的兼容补丁口”，直接硬砍容易误伤。
- 真正更像兼容债的是 `hints_parts.py` 这种 mixed owner/facade：
  - 看着像 compat 文件
  - 里面却还挂着一串 shared helper 入口
- 这种结构最烦的不是今天炸不炸，而是明天谁搜 helper owner 时会被它晃一下，以为 `hints_parts` 也算 canonical。

### 当前剩余候选更新
- `hints_parts.py` 现在已经退成更像样的 compat facade，只保留必要补丁口，不再承担 shared helper owner 角色。
- hints 链这几刀连下来，`hints_core / hints_parts / hints_pack_flow` 的边界已经顺很多了。
- 后面继续扫时，更值得重新全局找别的 facade / support mixed owner，而不是继续在 hints 链上原地刨坑。

## 2026-03-30：兼容债务 / CD-011 share_resolver `PR-300` 复核结论

### 这刀清的是一个纯“影分身”级别的死文件
- 仓里同时存在：
  - [application/usecases/share_resolver/hints.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints.py)
  - [application/usecases/share_resolver/hints/__init__.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/__init__.py)
- 但实测无论是：
  - `import application.usecases.share_resolver.hints`
  - 还是 `from application.usecases.share_resolver import hints`
- Python 最终都只会解析到包目录 `hints/__init__.py`。
- 这就意味着单文件 `hints.py` 根本不是兼容入口，只是一个永远不会被选中的 shadow module，纯属给人制造“是不是还有另一条导出链”的幻觉。

### 当前结构已经回到“只有 package facade，没了同名影分身”
- [application/usecases/share_resolver/hints.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints.py) 已删除。
- 真正生效的 live export 继续只在 [application/usecases/share_resolver/hints/__init__.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/application/usecases/share_resolver/hints/__init__.py)。
- 外层兼容 shim，比如 [tg_bot/features/share/resolver/hints.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/hints.py)，仍然通过 `from application.usecases.share_resolver import hints` 命中 package facade，行为没受影响。

### 为什么这刀虽然小，但真不是洁癖
- 同名单文件和包目录并存，最恶心的不是运行时会炸，而是阅读和搜索时会骗人。
- 你一搜 `share_resolver.hints`，看到两个同名路径，很容易怀疑：
  - 单文件是不是还留着旧兼容逻辑
  - package facade 和 shadow module 谁才是当前真相源
  - 外层 shim 到底命中哪一层
- 这种“不会执行，但专门扰乱判断”的垃圾，比很多真 bug 还膈应。早点清掉，后续扫 compat 债的视线会清爽一大截。

### 当前剩余候选更新
- `share_resolver.hints` 这条线上，包目录与 shadow file 的双路径幻影已经清干净了。
- 如果继续往下推，更值当优先看那些“外层 compat shim 还在转发到内层 compat facade”的双层套壳点，而不是再怀疑 hints 包根还有没有暗门。

## 2026-03-30：兼容债务 / CD-011 share resolver `PR-301` 复核结论

### 这刀收的是外层 share-resolver module shim 还在认包根 alias 的二传手问题
- [tg_bot/features/share/resolver/usecase.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/usecase.py)、[decide.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/decide.py)、[snapshot.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/snapshot.py)、[tmdb_lookup.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/tmdb_lookup.py) 这一串外层 shim 之前虽然已经不是 `import *` 老壳，
- 但 `_impl_module()` 仍然统一写成 `from application.usecases.share_resolver import <submodule>`。
- 这就属于典型的“看着在回 canonical 模块，实际上中间还绕了 package root alias 一手”：
  - 包根属性一旦 stale
  - 外层 shim 也会被一起带偏

### 当前结构已经回到“module shim 直连 live impl submodule”
- 这 11 个 module shim 现在都改成了 `import_module("application.usecases.share_resolver.<submodule>")`。
- 保留的东西没动：
  - 旧 import path
  - `__all__`
  - `__getattr__`
  - `__dir__`
- 改动只收在一层：
  - `_impl_module()` 不再经 `application.usecases.share_resolver` 包根属性二传
  - 直接命中当前 live impl submodule

### 为什么这刀值当，而且比继续死盯内层 hints 链更顺手
- 内层 `share_resolver` 兼容债这几刀已经收得差不多了，再继续往里深抠，收益开始变窄。
- 反过来，这层外部 TG-bot shim 还在经 package root alias 取模块，属于很实打实的“外壳套外壳”：
  - 外层是 `tg_bot.features.share.resolver.*`
  - 里层又先绕 `application.usecases.share_resolver` 包根
- 这种问题平时不一定炸，但一旦有人 monkeypatch 包根属性或者包根导出漂了，外层 shim 也会跟着一起拐弯。
- 现在把它收成 direct submodule import，至少这层二传手是彻底没了。

### 当前剩余候选更新
- `tg_bot/features/share/resolver` 这批 module shim 已经不再依赖 `application.usecases.share_resolver` 包根 alias。
- 如果继续往后推，下一步更像样的目标会是 package-level shim 或更外层还在经 compat facade 取实现的入口，而不是继续在这 11 个 module shim 上磨叽。

## 2026-03-30：兼容债务 / CD-011 share resolver `PR-302` 复核结论

### 这刀把 share-resolver 外层 package shim 最后一根“父包二传手”也拔了
- `PR301` 虽然已经把 [tg_bot/features/share/resolver/usecase.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/usecase.py) 这类 11 个 module shim 都改成直连 live impl submodule，
- 但 package 层的 [tg_bot/features/share/resolver/__init__.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/features/share/resolver/__init__.py) 还写着：
  - `from application.usecases import share_resolver`
- 这就属于另一种同类毛病：
  - 不再经 `application.usecases.share_resolver` 包根 alias 取模块了
  - 但还在经上一级父包 `application.usecases` 的属性二传

### 当前结构已经回到“package shim 也直连 live impl package”
- `tg_bot/features/share/resolver/__init__.py` 现在改成了 `import_module("application.usecases.share_resolver")`。
- package facade 对外行为没动：
  - 旧 import path 还在
  - `__all__ / __getattr__ / __dir__` 还在
- 收掉的只有中间那层父包属性依赖。

### 为什么这刀值得顺手补完
- 如果只收 module shim，不收 package shim，整个外层 compat namespace 还是半拉子状态：
  - 文件级别看着都直了
  - 包级入口却还留着旧二传
- 这种边界最容易让后面的人误判成“package 层应该特殊对待”，然后又给 compat 套壳留后门。
- 现在 package / module 两层一起收干净，`tg_bot.features.share.resolver` 这整层外壳才算真顺眼。

### 当前剩余候选更新
- `tg_bot.features.share.resolver` 这整层 package/module shim 现在都不再依赖父包或包根 alias。
- 如果继续往下推，更适合把视线移到别的 feature namespace，找同类的 package shim / module shim 二传壳，而不是继续在这条 share-resolver 外壳上反复抛光。

## 2026-03-31：兼容债务 / PR-M deprecated import guardrail 动态导入收口结论

### 这刀补的不是业务主干，而是门禁上一个明晃晃的漏风口
- 之前 [test_no_deprecated_imports.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_no_deprecated_imports.py) 只看 `ast.Import / ast.ImportFrom`。
- 这意味着下面这种写法虽然肉眼一看就是在吃旧入口，但 guardrail 会装没看见：
  - `importlib.import_module("notifier.config")`
  - `__import__("settings._legacy_all")`
- 说白了，门禁当时只会抓“正门静态 import”，对“后门直写字符串动态导入”还没上锁。

### 真正要小心的坑，不是扩规则本身，而是别把合法边界测试一锅端了
- 仓里确实还保留着两份专门验证 deprecated shim 的 contract 边界测试：
  - [test_settings_legacy_all_boundary.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_settings_legacy_all_boundary.py)
  - [test_notifier_shim_boundaries.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_notifier_shim_boundaries.py)
- 它们就是要 `importlib.import_module("settings._legacy_all")`、`importlib.import_module("notifier.config")` 这种老入口，来验证 warning、re-export 和边界语义还在。
- 所以这类文件必须走显式豁免；不然 guardrail 一增强，第一时间打死的不是垃圾代码，而是我们自己留着看门的合同测试，那可太逗了。

### 当前门禁口径已经回到一个比较顺手的位置
- [test_no_deprecated_imports.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_no_deprecated_imports.py) 现在统一通过 `_is_excluded_path(...)` 收口路径豁免，避免“全仓扫描一套规则、单文件检查另一套规则”的双标。
- 同一个 guardrail 现在能同时抓：
  - 静态 `import`
  - 静态 `from ... import ...`
  - 直写字符串的 `importlib.import_module("...")`
  - 直写字符串的 `__import__("...")`
- 但它依然没有上升到变量折叠或常量传播级别；像 `old_path = "notifier.config"; importlib.import_module(old_path)` 这种更深的动态消费，仍然交给 [audit_deprecated_shim_surface.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/audit_deprecated_shim_surface.py) 去做仓级审计，这个分层是合理的，不然 contract 测试会慢慢膨胀成半个静态分析器。

## 2026-04-02：垃圾代码治理方案诊断结论

### 当前仓库最真实的脏点，不是“单纯大文件”，而是四类问题叠在一起
- `share_resolver`、`tg_bot`、`crawler`、`forward_bridge` 这些主链路里，大文件、兼容 facade、兜底逻辑和异常抑制是混在一块儿长的。
- 这意味着后续治理不能只按“行数超限”开刀；如果不把 compat、fallback、orchestrator 责任拆开，文件拆小了也只是把屎山切片装盘。
- 代表性证据：
  - `application/usecases/share_resolver/tmdb_lookup_parts.py` 里既有阶段策略，又有 seed candidate 修补、锁定候选构建和多层 `warn_once` 兜底。
  - `tg_bot/features/share/callbacks.py` 顶部存在大段运行时 `import_module(...)` facade 包装，说明模块边界虽然被“动态直连子模块”救活了，但认知成本依旧很高。
  - `services/crawler/usecases.py` 明显同时承担 UI 配置拼装、文件回退、env fallback 和 handler facade 角色。

### 现有治理护栏已经很强，但“文档 / 台账 / 认知模型”出现了漂移
- `tests/contract/test_removed_deprecated_shims.py` 已经把 `settings._legacy_all` 等旧 shim 锁成“必须不可导入”，说明这批 shim 当前已经退场完成。
- 但 `docs/compatibility-debt-ledger.md`、`findings.md` 里仍保留“该 shim 仍存在、下一步继续观察”的叙述；这会让后来的人误判现状，属于典型认知债。
- 所以这仓库接下来的优化，不只是继续改代码，还得补一轮“台账与现实对齐”，不然每次治理前的理解成本都会被旧记录拖慢。
- 本轮复跑 `python3 -m tools.audit_deprecated_shim_surface --json` 后，`actual_imports` 已确认是 `[]`；剩余命中基本都是 `docs / tests / tools` 里的文本引用，进一步说明 deprecated shim 这条线的主风险已从“运行时兼容”切换为“文档与迁移材料漂移”。

### 这仓库最适合的治理策略，不是大重构，而是“继续小 PR，但切口换成风险类型”
- 当前 guardrail、contract test、deprecated import 审计、strict hotspot bundle 已经构成较强的安全网，说明仓库并不适合“推翻现有治理体系再来一套”。
- 更合适的路线是继续按风险类型切片：
  - `兼容退场`：只处理 shim / alias / package facade；
  - `兜底收束`：只收口 warn/suppress/fallback 策略；
  - `热点瘦身`：只做 orchestrator 与阶段模块分层；
  - `认知纠偏`：只修 ledger / findings / progress 与现状不一致的问题。
- 这样每刀都能单独验收，也最符合当前仓库已经形成的 guardrail 文化。

## 2026-04-02：CC Switch Skills 同步链路排查结论

### 真正卡住的点，不在 SSOT，也不在 `enabled_codex`，而在“批量导入后没有 live sync”
- `cc-switch` 官方实现里，`SkillService::sync_to_app()` 会把数据库中对某个 app 启用的 skill 全量同步到 live skills 目录；对 `Codex` 来说目标就是 `~/.codex/skills`。
- 但 `SkillService::import_from_apps()` 只会：
  - 从各 app skills 目录 / `~/.agents/skills` / `~/.cc-switch/skills` 找源；
  - 复制到 SSOT；
  - 保存数据库记录；
  - **不会调用** `sync_to_app()` 或 `sync_current_to_live()`。
- `cc-switch` 启动阶段也没有自动跑 `sync_current_to_live()`；它会做 repo 初始化、旧 skills 迁移、MCP/Prompt 导入，但不会在每次启动时无条件把 skills 从 DB 推到 `Codex` live dir。

### 当前机器上的证据链是闭合的
- `~/.cc-switch/skills` 已经有全量 `35` 个 top-level skill。
- `cc-switch.db.skills` 中 `enabled_codex = 1` 的条目也是 `35` 个。
- 但修复前 `~/.codex/skills` 只有 `.system + planning-with-files + project-delivery` 这 `7` 个入口，明显少于数据库启用数。
- 更关键的是，那批新增 skills 的 `installed_at` 都落在同一秒：`2026-04-02 22:49:28`，非常像一次性批量导入/注册，而不是正常逐个安装；这和 `import_from_apps()` 的“写库不落地”特征完全对上。

### “重开 App 为什么没用” 现在也能说清楚了
- 因为官方启动逻辑并不会自动调用 `sync_current_to_live()` 来补 skills live 目录。
- 所以只重启 `CC Switch` 或 `Codex`，不会自动把那批已经在 DB 里启用的 skills 推送到 `~/.codex/skills`。
- 这也是为什么你前面体感像“明明 DB 里有、目录里有、线程里就是看不见”。

### 已落地的兜底方案
- 新增 `~/.cc-switch/bin/sync_codex_skills.py`
  - 读取 `cc-switch.db.skills`
  - 以 `enabled_codex` 为准筛选
  - 按 `skillSyncMethod`（当前为 `auto`）将 SSOT skill 同步到 `~/.codex/skills`
  - 清理指向 SSOT 的孤儿 symlink，尽量贴近官方 `sync_to_app()` 语义
- 新增 `~/Library/LaunchAgents/com.dala.ccswitch.codex-skills-sync.plist`
  - 监听 `~/.cc-switch/cc-switch.db`
  - 监听 `~/.cc-switch/settings.json`
  - 监听 `~/.cc-switch/skills/`
  - 发生变化时自动重跑同步脚本

### 这个兜底方案的边界
- 它让 `CC Switch` 继续当唯一事实源，但没有粗暴地把 `~/.codex/skills` 整个目录直接软链到 `~/.cc-switch/skills`。
- 这样做保住了“按 app 粒度启用/禁用 skill”的能力；不然未来某个只给 `Claude` 或 `Gemini` 开的 skill，也会被 `Codex` 一锅端进去。
- 当前会话的技能白名单不会热更新；要让 `Codex` 新线程吃到新的 skills，仍然需要新开线程，必要时重开 App。

## 2026-04-03：PR-A0 active ledger 真相校准

- `PR-A0`：`docs/compatibility-debt-ledger.md` 不再把已退场的 deprecated shim 继续记在 active ledger 主表里，`CD-004 / CD-005 / CD-006` 已从 active 视图移除。
- `PR-A0`：这批 shim 的退场事实以后只在 `findings.md / progress.md` 与 archive / evidence 材料里留痕，不再让 active ledger 继续冒充“仍需治理中的活动债务”。

## 2026-04-03：PR-A1 docs consistency contract

- `PR-A1`：active ledger 主表只保留当前仍在治理中的 compat / fallback / alias 风险，不再混入 removed / retired 语义。
- `PR-A1`：`tests/contract/test_docs_compat_ledger_consistency.py` 已锁定 active ledger 不得重新写回 `已删除 / 已退场` 文案，也不得把已退场 shim 路径重新塞回主表。

## 2026-04-03：PR-A2 shared degraded semantics

- `PR-A2`：`DegradedContext / build_degraded_context / best_effort_log` 已统一 shared degraded semantics 口径，降级来源、原因、恢复责任与影响范围都收口到共享 payload / helper / logging 字段。
- `PR-A2`：`best_effort_log` 现在会把 `degraded` payload 展开为 `degraded_source / degraded_reason / degraded_recovered_by / degraded_scope`，避免各业务链路继续手搓不一致的 fallback 字段。

## 2026-04-03：PR-A3 broad-exception baseline rationale

- `PR-A3`：broad-exception guardrail 先把 `services / application/usecases / web_access/executors` 的现存 broad catch 固化成 committed baseline，后续 `PR-A15 / PR-A16` 继续删 crawler / web_access 条目。
- `PR-A3`：`core/exceptions/recovery.py` 与 `core/logging/best_effort.py` 仍是 shared degraded / best-effort boundary，但当前 contract 扫描范围只覆盖 `services / application/usecases / web_access/executors`。
- `PR-A3`：baseline 里的 `services/crawler/usecases.py::query_cd2_health` 与 `web_access/executors/stealth_backends/cloak_backend.py::run` 是明确待清理热点，分别由 `PR-A15 / PR-A16` 删除。

## 2026-04-03：PR-A15 crawler boundary cleanup

- `PR-A15`：`services/crawler/usecases.py::query_cd2_health` 不再裸吞 `Exception`，现在只 suppress `ExternalServiceError / OSError / ValueError` 这类健康探测可预期失败。
- `PR-A15`：broad-exception baseline 已删除 `services/crawler/usecases.py::query_cd2_health`，crawler 这颗待清理热点已经从 allowlist 退场，后面只剩 `PR-A16` 处理 web-access 那条线。

## 2026-04-03：PR-A16 web_access boundary cleanup

- `PR-A16`：`web_access/executors/stealth_backends/cloak_backend.py` 里的 adult gate 与 `run(...)` 不再裸吞 `Exception`，现在只处理 `ExternalServiceError / OSError / TimeoutError / ValueError` 这类可预期运行时故障。
- `PR-A16`：broad-exception baseline 已删除 `web_access/executors/stealth_backends/cloak_backend.py::run`，Solution A 这轮 boundary-only broad catch 热点已经收口闭合。

## 2026-04-03：PR-A11 storage migration registry skeleton

- `PR-A11`：`tg_bot/storage/migrations/__init__.py` 现在正式承接 `share_map / offline / hotlist / failed_updates` 这 4 个 migration 域的 registry 骨架，`schema.py` 不再继续独占“所有迁移 owner 都写我这儿”的单点真相。
- `PR-A11`：这一步先建域边界、后拆具体 SQL，值钱的地方在于把后续 `share_map / offline / hotlist / failed_updates` 的迁移 owner 都钉进同一张表，避免 `schema.py` 越拆越乱、最后又变回散装 refactor。

## 2026-04-03：PR-A12 share-map migrations

- `PR-A12`：`tg_bot/storage/migrations/share_map.py` 已收走 `SHARE_MAP_COLUMN_MIGRATIONS`、`SHARE_TMDB_MAP_V2_*`、`SHARE_CONTENT_HASH_BACKFILL_*` 以及 `_backfill_share_content_hash(...) / _rebuild_share_tmdb_map_if_needed(...)`，`schema.py` 只保留 import + 编排。
- `PR-A12`：`share_map` 这刀真正稳住的不是“模块拆得好看”，而是把 `content_hash` 回填、复合主键重建、最小迁移降级这些历史兼容语义锁回同一个 owner，后面再改 share-map 行为就不用去入口文件里翻垃圾堆。

## 2026-04-03：PR-A12 offline migrations

- `PR-A12`：`tg_bot/storage/migrations/offline.py` 现在接管 `_ensure_legacy_offline_seen_index(...)`、`_migrate_offline_seen_columns(...)`、`_migrate_pending_offline_dup_columns(...)`，`schema.py` 已退回为 import + 调度入口。
- `PR-A12`：这刀保住了 3 个最容易被拆丢的老兼容细节：`offline_seen.ts -> first_ts/last_ts` 的回填、`pending_offline_dup.key -> k` 的兜底迁移，以及 `time.time()` 对空时间戳的补值；看着都不起眼，真丢了线上历史库就容易闹脾气。

## 2026-04-03：PR-A13 hotlist migrations

- `PR-A13`：`tg_bot/storage/migrations/hotlist.py` 已接管 `HOTLIST_AUTO_STATE_BACKFILL` 和 `_migrate_hotlist_auto_state(...)`，`schema.py` 只保留 import + 调度，不再继续兼任 hotlist 回填 owner。
- `PR-A13`：这刀真正保住的是 `douban_hotlist_auto_state -> douban_hotlist_auto_state_v2` 的历史回填语义和原有 `biz.warn_once(...)` 降级口径，后面谁要改自动订阅重试状态迁移，不用再去入口模块里翻 SQL 常量。

## 2026-04-03：PR-A13 failed-update migrations

- `PR-A13`：`tg_bot/storage/migrations/failed_updates.py` 已接管 `_migrate_failed_update_columns(...)`，`schema.py` 不再继续持有 `failed_update.trace` 的补列实现。
- `PR-A13`：这刀虽然小，但它把 `failed_update` 的 warning 文案和 trace 列兜底迁移从入口模块里剥出来了，后面再改失败更新表迁移，不会顺手把 `schema.py` 又养回大胖子。

## 2026-04-03：PR-A13 thin tg storage schema migration entrypoint

- `PR-A13`：`tg_bot/storage/schema.py` 现在只保留核心建表 / 建索引、`pending_choice` 本地列迁移、连接初始化入口，以及 `for migration_group in MIGRATION_REGISTRY.values()` 这层统一编排；`share_map / offline / hotlist / failed_updates` 已不再通过入口模块直连 import。
- `PR-A13`：这一步真正收掉的是“虽然模块拆了，但 `schema.py` 还偷偷半持有 owner”的假瘦身状态；现在迁移真相源已经回到 registry + 子模块，测试也同步改成直接盯 registry 和真实 owner，不再对旧 façade 产生依赖幻觉。

## 2026-04-03：PR-A14 share resolver compat owner cutover

- `PR-A14`：`application/usecases/share_resolver/decide.py` 目前已经稳定收成 thin delegate / monkeypatch 面，`_single_candidate_auto_upgrade(...)`、`_maybe_fill_top_year_and_repick(...)`、`_maybe_rescore_top_candidates(...)` 和 `decide_best_candidate(...)` 都继续委托给 `decision_rules.py`，不再夹带本地规则实现。
- `PR-A14`：`CandidateBuildContext` 等 payload/state owner 继续留在 `flow_types.py`，share-resolver 的真正决策真相源还是 `decision_rules.py + flow_types.py`，`decide.py` 只剩 facade 责任；这次补的是 Solution A 台账，不是再去重复抛光已经到位的代码边界。

## 2026-04-03：PR-A7 / PR-A8 forward bridge split

- `PR-A7 / PR-A8`：`forward_bridge/routes.py` 现在已经退回为 router 装配入口，auth / subscription 路由、后台 jobs、response presenter 都各归各位，不再继续在主 routes 文件里混编。
- `PR-A7 / PR-A8`：这条线最关键的不是“拆了几个文件”，而是把 forward bridge 的路由依赖顺序、后台任务触发和响应包装分开了；后面要改登录、订阅或 presenter，不用再去主 routes 里拧麻花。

## 2026-04-03：PR-A9 / PR-A10 settings runtime split

- `PR-A9 / PR-A10`：`settings/runtime.py` 现在已经收成 facade，binding / reload / rescue / health 四类 owner 分别落在独立模块里，运行时 public 入口保留不变。
- `PR-A9 / PR-A10`：这刀真正值钱的是把“contextvar 绑定、reload bus、best-effort rescue、health state”从一个混编文件里拆散，后面再动 settings runtime，不至于每次都像在接高压电。

## 2026-04-03：PR-A4 dashboard loader split

- `PR-A4`：`services/pages/dashboard_service_loader.py` 已经退成 thin orchestration，Emby recent provider、service health/label helper 和 weekly assembler 都已经拆到独立 owner 模块。
- `PR-A4`：这条线真正收掉的是 dashboard loader 那种“取数、拼 label、聚合 weekly 统计全堆一起”的混编写法；现在后续改 provider 或 assembler，不会再把 loader 整体拖下水。

## 2026-04-03：PR-A5 / PR-A6 dedup scanner source split

- `PR-A5 / PR-A6`：`services/dedup/services/scanner_sources.py` 现在已经收成 source orchestrator / selector 外观，cloud115、emby、progress、enrich、filter 这些 owner 都已经拆到各自模块。
- `PR-A5 / PR-A6`：这刀值钱的点在于 scanner source 主文件不再又扫源、又报进度、又做 enrich/filter；后面想改某个 adapter 或过滤规则，终于不用进一个超长 orchestrator 里刨坑。

## 2026-04-03：deprecated shim 相对导入漏检补修

- `notifier.models` 这批 shim 虽然已在 `2026-04-02` 删除，但仓内真实运行路径里还残留了一串 `from .models ...` / `from ..models ...` 的相对导入；这不是“文档没同步”，而是全量 `pytest -q` 会直接在 collection 阶段炸出 `19` 个 `ModuleNotFoundError`。
- 根因不只在业务代码，还在 guardrail：`tests/contract/test_no_deprecated_imports.py` 之前只会比对字面量模块名，对 `ImportFrom(level>0)` 的相对导入没有做模块还原，所以 `from .models import ...` 这种旧入口残留根本扫不出来。
- 当前已补齐两层修复：
  - `tests/contract/test_no_deprecated_imports.py` 已新增相对导入红灯用例，并把 `ImportFrom(level>0)` 解析回真实模块名后再比对 deprecated 黑名单；
  - `notifier/hooked_notifier.py`、`notifier/utils.py`、`notifier/metadata/*`、`notifier/notifiers/*`、`notifier/templates/*`、`notifier/telegram/telegram_notifier.py` 中残留的 `notifier.models` 相对导入已统一切回 `domain.models`。
- 这次值钱的地方不是“把 import 改对了”，而是把 deprecated shim 退场的门也焊死了：后面谁再往 `notifier` 包里塞 `from .models` / `from ..models` 这种旧入口，contract 会先炸，不会等到全量 `pytest` 收集阶段再翻车。

## 2026-04-03：repo-wide import hygiene follow-up

- 在 `deprecated shim` 补修已经转绿之后，再跑全仓 `ruff check .` 又捞出了另一层仓级静态检查尾巴：`core/logging/best_effort.py`、`services/dedup/api/scan.py`、`services/dedup/services/scanner.py`、`services/dedup/services/scanner_control.py` 这 4 个文件是 import block 排序问题，`services/dedup/services/scanner_sources.py` 还额外留了 1 个未使用的 `scanner_progress` import。
- 这批问题和前一轮 `notifier.models` 漏口不是一回事，值钱的结论是：当前分支当时虽然已经能过全量 `pytest`，但还没真正达到“仓级静态检查全绿”；如果不继续往前收，这条线依旧算不上彻底收口。
- 当前已把这 5 个 repo-wide import hygiene hotspot 用最小修改清干净，没有引入新的业务逻辑；随后复跑 `PYTHONPATH=. .venv/bin/python3.12 -m ruff check .` 与 `PYTHONPATH=. .venv/bin/python3.12 -m pytest -q`，两者都 fresh 通过。
- 这意味着 `codex/solution-a-pr-a0-r2` 现在不只是“定向 contract + 定向 pytest”稳住了，而是连全仓 `ruff` 和全量 `pytest` 也一起收口，仓级交付可信度才算真正站稳。

## 2026-04-05：Crawler run handler follow-ups 联合计划定稿

- `run_plan_once` 和 `test_115` 这两个后续热点虽然都在 `services/crawler/run_handlers.py`，但本质问题不一样：
  - `run_plan_once` 主要是 transport 异常语义糊，当前“计划不存在”和“未知异常”都被糊成 500。
  - `test_115` 主要是输入解析、env fallback、usecase 调用和 cloud115 probe 链路糊成一团，而且还有真实签名失配。
- 这俩点共享同一个写文件，所以 implementer 不能并行；只能并行只读分析和 review。这个约束已经固化进联合计划，不允许“两个子代理一起改一个热点文件”这种野路子。
- plan reviewer 提出的唯一阻塞问题很关键：`services/cloud115/usecases.py` 之外，`admin/routes_config.py:704` 和 `admin/routes_cloud115.py:20` 还在走无参 `cloud115_uc.test_cookie()`。如果计划里只写“把模块级 `test_cookie` 改成强制显式 cookie”，那就是给 implementer 埋公开入口回归雷。
- 当前定稿的兼容策略是：
  - 新增显式 cookie probe helper，专门承接 `Cloud115Usecase.test_cookie(cookie=...)`
  - 保留模块级无参 `test_cookie()` 作为兼容 wrapper，继续服务现有 admin route
  - 新增测试必须同时证明“显式链路不回退 settings cookie”和“无参兼容入口还活着”
- 联合计划已写入：
  - `/Users/dala/Desktop/项目/0322/SubNotifyHub/.worktrees/hotspot-governance-t1t2/docs/superpowers/plans/2026-04-05-crawler-run-handler-followups.md`
  - reviewer 复审结论：`Approved`

## 2026-04-05：Task 1 / `run_plan_once` 异常语义收口结论

- `crawler/runtime.py` 现在正式提供 `PlanNotFoundError`，`run_plan_once` 读取不到计划时不再抛裸 `ValueError`。这一步值钱的地方不在“新建了个异常类”，而在于 handler 终于不用再靠异常文案猜业务语义。
- `services/crawler/run_handlers.py::run_plan_once` 已收成明确三段：
  - `HTTPException` 直通
  - `PlanNotFoundError` -> 404 / `plan_not_found`
  - 其他异常 -> 500 / `plan_run_once_failed`
- code quality review 额外捞出的两个坑也已经补上：
  - 导入 `crawler.runtime` 失败时，不会再因为 `except crawler_runtime.PlanNotFoundError` 的局部变量绑定问题被 `UnboundLocalError` 盖掉
  - 404 回归现在走真实 `crawler.runtime.run_plan_once -> get_plan() -> None` 链路，不再只是测试里手搓异常自娱自乐
- 这一刀明确保留 broad-exception baseline，没有误删：
  - `tools/baselines/broad_exception_paths.txt` 中 `services/crawler/run_handlers.py::run_plan_once` 继续存在
- fresh verification 已由主代理复跑通过，随后提交：
  - `2081f4a` `refactor(crawler): 收口 run_plan_once 异常语义边界`

## 2026-04-05：Task 2 / `test_115` cookie 解析与 probe 边界收口结论

- `services/crawler/run_handlers.py::test_115` 现在终于不再把“输入解析 + env fallback + usecase 调用”糊成一坨，cookie 解析被收口到 `_resolve_test_115_cookie(...)`，主函数只剩：
  - 解析 cookie
  - 缺参返回 `MISSING_COOKIE`
  - 实例化 `Cloud115Usecase`
  - 调 probe 并返回结果
- `services/cloud115/usecases.py` 现在明确分成两条入口：
  - 显式 probe 链：`Cloud115Usecase.test_cookie(cookie=...)` -> 内部显式 helper，只吃传入 cookie，不再回退 settings/env
  - 兼容 wrapper：模块级 `test_cookie()` 继续服务 `admin/routes_config.py` / `admin/routes_cloud115.py` 的无参调用面
- 这一刀真正拆掉的雷，不只是签名失配：
  - `Cloud115Usecase.test_cookie(cookie=...)` 不会再把显式 cookie 丢回 settings fallback
  - `probe/list_downpath` 抛错、client 构造失败、`close()` 失败 warning、`CancelledError` 取消语义，都已经被测试锁住
- broad-exception contract 最终保持通过，且没有修改 baseline；中途踩到的新 helper 守卫问题，最终通过修实现和补测试解决，没有靠台账作弊糊过去。
- fresh verification 已由主代理复跑通过，随后提交：
  - `dde18b4` `fix(crawler): 收口 test_115 cookie 解析与 probe 边界`

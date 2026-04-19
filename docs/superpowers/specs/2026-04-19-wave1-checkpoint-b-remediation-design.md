# Wave 1 Checkpoint B Remediation Design

## 背景

`2026-04-13` 治理编排里的 `Wave 1` 已经完成两条对象级 plan 的实现与对象级 review：

- `Crawler Admin Facade Follow-up`
- `Admin Config Schema Registry`

但在进入 `Checkpoint B` 的整体复核时，当前分支暴露出两类阻断，导致还不能合法进入 `Wave 2`：

1. `Crawler Admin` 线的实际测试改动超出了原对象级 plan 声明的 `File Map`，使得 “Wave 1 收口没有扩大写集” 这一 checkpoint 条件不成立。
2. `Admin Config` 线虽然建立了 `field_registry + codec + usecase` 结构，但 `notifier` 分组里有一批字段仍然绑定到运行时根本不读取的 dead env key，导致统一配置页面对这些字段的读取和保存都失真。

一句人话：`Wave 1` 不是“功能都能跑就算过”，而是既要行为正确，也要治理边界站得住。现在这两条都被打出了缺口，所以需要补一个只服务于 `Checkpoint B` 的 remediation 设计。

## 问题陈述

### 1. Crawler 写集越界

`docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md` 当前声明的 `File Map` 没有包含以下测试文件：

- `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- `tests/unit/test_crawler_admin_chains_pr123.py`
- `tests/unit/test_crawler_admin_handlers_pr10.py`
- `tests/unit/test_crawler_runs_endpoints_pr2.py`

但这些文件已经被当前分支的 `Wave 1` 实际实现修改。无论这些改动是不是合理，它们都已经超出了原任务包边界。按 `subagent-driven-development + Checkpoint B` 的口径，这属于治理流程阻断，而不是可忽略细节。

同时，`tools.run_guardrails --mode local` 目前仍因 `tests/unit/test_crawler_admin_handlers_pr10.py` 体积超出 modularity 阈值而失败，说明这块测试资产即使不做全面瘦身，也至少要做最小收口，不能继续放大已知热点。

### 2. Admin Config notifier 真相源漂移

`services/admin_config/field_registry.py` 里的 `notifier` 分组当前存在一批错误 env key：

- `NOTIFIER_TIMEOUT`
- `NOTIFIER_PARALLEL`
- `NOTIFIER_REQUIRE_ALL`
- `NOTIFIER_RETRY_BACKOFF_MAX`
- `NOTIFIER_RETRY_JITTER`

但运行时 `Settings` 真正定义的是：

- `NOTIFIER_CHANNEL_TIMEOUT_SEC`
- `NOTIFIER_SEND_PARALLEL`
- `NOTIFIER_SEND_REQUIRE_ALL`
- `NOTIFIER_RETRY_BACKOFF_MAX_SEC`
- `NOTIFIER_RETRY_JITTER_RATIO`

而且 `settings/base.py` 已明确配置 `extra="ignore"`，这意味着未知 env key 不会成为运行时生效配置。于是当前统一配置链路形成了错误闭环：

1. GET 读取时，codec 从 `settings` 上拿不到真实字段，回落到假默认值。
2. POST 保存时，又把 dead key 写回 `.env`。
3. 热重载后运行时继续忽略这些 key，页面却误以为保存成功。

更糟的是，现有 `tests/unit/test_unified_config_api.py` 和 `tests/property/test_unified_config_properties.py` 也在用这些并不存在于真实 `Settings` 的假属性构造契约，导致错误行为被一起测绿。

## 目标

这份 remediation design 的目标是：

1. 为 `Wave 1 / Checkpoint B` 提供一个最小、明确、合法的补救边界，而不是把问题硬推进到 `Wave 2`。
2. 修复 `Admin Config` 统一配置入口中 `notifier` 分组与运行时真相源漂移的问题。
3. 让 `Crawler Admin` 这条线的实际测试写集重新落回“有文档授权、可追溯”的范围。
4. 在不提前开启 `Wave 4` 全量测试资产治理的前提下，最小化修复当前 `check_modularity` 的已知阻断。
5. 为后续重新执行 `Checkpoint B` 提供清晰验收口径。

## 非目标

这份 remediation design 不负责：

1. 重写 `Wave 1` 两条对象级 plan 的主体目标。
2. 提前执行 `Wave 2` 的异常治理。
3. 把 `tests/*` 全量瘦身成一个新的测试治理项目。
4. 借机扩展到 `Share Hotpath`、`Notifier Runtime` 或其他波次。
5. 重构 `Admin Config` 的外部 API shape。

## 真相源关系

本设计是以下文档的补充设计，不替代它们：

- `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`
- `docs/superpowers/plans/2026-04-13-governance-remediation-overall-scheme.md`
- `docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md`
- `docs/superpowers/plans/2026-04-13-admin-config-schema-registry-rollout.md`

生效规则如下：

1. `Wave 1` 的总体业务目标仍以上述原始 spec / plan 为准。
2. 本设计只为 `Checkpoint B` 阻断项提供 remediation 边界、写集授权和复验要求。
3. 如果 remediation 实际需要修改超出本设计声明的核心文件，必须先更新对应 rollout plan，再继续实现。

## Remediation 范围

### A. Admin Config 真相源修复

允许触碰：

- `services/admin_config/field_registry.py`
- `services/admin_config/env_codec.py`
- `services/admin_config/usecases.py`
- `admin/routes_config.py`
- `tests/unit/test_unified_config_api.py`
- `tests/property/test_unified_config_properties.py`
- `tests/unit/test_admin_config_usecases_pr4.py`
- 与 `notifier` 配置真相源校验直接相关的最小测试文件

要求：

1. `field_registry` 中的 `notifier` 字段必须对齐运行时真实 `Settings` 字段名。
2. `codec` 与 `usecase` 不得再围绕 dead env key 读写。
3. 测试必须直接验证“registry -> codec -> usecase/save -> runtime settings field name” 这条链路，而不是继续伪造不存在的 `settings` 属性。
4. 不允许借此引入新的 `route helper bag` 或新的配置旁路。

### B. Crawler Checkpoint B 写集与 modularity 修复

允许触碰：

- `docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md`
- `tests/unit/crawler/test_crawler_usecases_config_migration.py`
- `tests/unit/test_crawler_admin_chains_pr123.py`
- `tests/unit/test_crawler_admin_handlers_pr10.py`
- `tests/unit/test_crawler_runs_endpoints_pr2.py`
- 如有必要，可新增同目录下的最小拆分测试文件

要求：

1. 先把当前已经发生的测试改动纳入合法任务包边界，不能继续让实际写集游离在 plan 外。
2. 如果为通过 `check_modularity` 必须拆 `tests/unit/test_crawler_admin_handlers_pr10.py`，只允许按当前 `Crawler Admin` 关注域做最小拆分。
3. 不允许把本次拆分升级成全面测试资产治理；任何超过 `Wave 1 Checkpoint B` 所需的清理都属于越界。
4. 生产代码不应因这条 remediation 被重新扩边；重点是测试边界与门禁恢复。

## 设计原则

### 1. 先补合法边界，再补实现

对于已经被 reviewer 判定为“写集越界”的改动，先修文档边界，再谈代码实现；不能假装原计划天然包含这些文件。

### 2. 运行时真相源高于 UI 契约幻觉

`Admin Config` 的统一配置页面不是独立真相源，`Settings` 才是。字段注册表、codec、save logic 都必须以运行时真实可读可写字段为准。

### 3. 最小修复，不借题发挥

这次 remediation 是为了让 `Checkpoint B` 重新成立，不是为了顺手把未来所有测试热点和 notifier 历史债一把梭。

### 4. 验证必须覆盖真实故障模式

测试不能只验证“返回了值”，而要验证：

- 读取字段名来自真实 `Settings`
- 保存写回的是运行时认可的 env key
- `tools.run_guardrails --mode local` 不再被当前已知问题卡死

## 验收信号

### Checkpoint B 重新通过的最低条件

1. `Crawler Admin` remediation 后，实际改动测试文件都已在对象级 plan 或本 remediation plan 中显式声明。
2. `Admin Config` 中 `notifier` 分组不再使用 dead env key。
3. 针对 `notifier` 真相源漂移的失败测试先红后绿。
4. `tools.check_modularity` 不再因本次 `Crawler Admin` 已知测试热点失败。
5. `tools.run_guardrails --mode local` 重新通过，或者若还有失败，失败点必须是这份设计范围之外的新问题，不能仍是当前两条已知阻断。

## Stop Conditions

出现以下任一情况必须停下并重新评审：

1. 需要修改 `services/crawler/usecases.py`、`services/admin_config/*` 之外的新核心业务 owner，且该修改不直接服务于当前两条阻断。
2. 为了修 `test_crawler_admin_handlers_pr10.py` 而开始大规模拆 `tests/contract` 或其他 `Wave 4` 热点。
3. `Admin Config` 修复需要更改页面 API shape 或引入新的配置兼容层。
4. remediation 过程中又新增未声明写集。

## 结果要求

本设计完成后，下一步必须产出专用 rollout plan，并继续按 `subagent-driven-development` 执行：

1. 先补失败测试与写集声明。
2. 再做最小实现。
3. 复跑针对性测试与 guardrails。
4. 重新做 `Checkpoint B` 的 spec review 与 code quality review。

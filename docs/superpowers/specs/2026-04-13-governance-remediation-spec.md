# Governance Remediation 0413 Spec

## 背景

`2026-04-13` 这轮问题已经不再是单一热点文件的后续清理，而是多个治理域同时出现“现有规则存在、但现状和执行口径没有完全对齐”的回流现象。

当前仓库已经具备一批真实生效的治理资产：

- `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
- `docs/superpowers/specs/2026-04-06-hotspot-governance-next-wave-design.md`
- `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- `docs/GOVERNANCE_LEDGER.md`
- `docs/CI_LAYERED_STRATEGY.md`
- `docs/EXCEPTION_HANDLING.md`
- `tools/check_layering.py`
- `tools/check_modularity.py`
- `tools/check_tree_clean.py`
- `tools/run_guardrails.py`
- `tools/scan_swallowed_exceptions.py`

但这批资产主要解决的是“热点治理主线”和“当前已生效门禁现状”的大方向，并没有把本轮暴露出来的七个修正域一次性收束成统一上位 spec：

1. 工程门禁与本地入口
2. Crawler Admin Facade follow-up
3. Share 主链去代理化
4. Admin Config schema / registry 化
5. Exception policy 治理
6. Notifier runtime 热点继续下沉
7. Test asset 瘦身

一句人话：旧 spec 没错，但它们不是这轮 remediation 的完整上位真相源；如果继续只靠旧 spec + 零散计划推进，后面很容易再次出现“计划写了、门禁有了、真实 owner 还是回流”的老毛病。

## 问题陈述

结合 `2026-04-13` 的仓库核查结果，本轮 remediation 主要问题如下：

1. 本地完整门禁当前不是随手可绿状态，`tools.run_guardrails.py` 至少会被 `check_modularity` 与 `check_tree_clean` 卡住，导致 CI 与本地审查体验不一致。
2. `services/crawler/usecases.py` 继续回流为管理面 God module，既承担 facade，又承载 runtime glue、deps 拼装与兼容层。
3. `tg_bot/features/share/callbacks.py` 仍通过模块级代理和延迟 import 维持兼容层，真实复杂度只是被摊平，没有消失。
4. `admin/routes_config.py` 依然是手工配置映射、codec、敏感字段策略与特例 merge 的混合 owner，schema 没有成为单一真相源。
5. 宽泛异常捕获在关键启动链、配置链、parser 辅助链上分布过广，`fail-fast / degrade-with-log / best-effort` 没有形成统一矩阵。
6. `notifier/worker.py` 与 `notifier/telegram/telegram_notifier.py` 仍保留过多生命周期、transport fallback 与 send pipeline 编排逻辑。
7. 超长 contract / unit 测试文件正在变成新的热点簇，增加理解和修改门槛。

## 目标

这份 spec 的目标是：

1. 把本轮七个 remediation 域纳入单一上位口径，避免只靠对象级 plan 自行解释边界。
2. 明确各治理域的目标态、真实 owner、共享写集和禁止回流规则。
3. 明确这轮 remediation 与现有 `0405 / 0406 / 0408 / ledger / CI / exception docs` 的关系，防止多套真相源并存。
4. 为 `2026-04-13` 这批 implementation plan 提供统一上位依据和波次排序理由。
5. 明确验收标准、停止条件和风险控制，避免在治理过程中重新破坏门禁一致性。

## 非目标

这份 spec 不负责：

1. 直接替代当前已经生效的 `CI / pre-commit / contract / ledger` 现状说明。
2. 直接生成每个文件的可执行施工步骤；那是 implementation plan 的职责。
3. 一次性清空全仓所有大文件、所有 `except Exception`、所有超长测试。
4. 推翻 `0405 / 0406 / 0408` 已定义且仍然有效的热点治理主线。
5. 将多个治理域混成一个实施任务或一个 PR。

## 真相源关系与生效规则

这份 spec 是 `2026-04-13` remediation 的上位补充 spec，用于统一本轮七个治理域的目标态、边界和波次。

与现有真相源的关系如下：

- `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
  - 继续保留，作为热点治理基本边界与热点分级的历史主线。
- `docs/superpowers/specs/2026-04-06-hotspot-governance-next-wave-design.md`
  - 继续保留，作为 next-wave 修正包和共享写集规则的背景来源。
- `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
  - 继续保留，作为热点判定模型、阶段顺序、例外审批与停止条件的主控补充 spec。
  - 但它不单独统辖本轮全部 remediation 域，尤其不是“工程门禁与本地入口”这一相邻治理域的完整上位 spec。
- `docs/GOVERNANCE_LEDGER.md`
  - 继续作为例外批准、锁门状态和治理回写的落地真相源。
- `docs/CI_LAYERED_STRATEGY.md`
  - 继续作为 CI / pre-commit / local guardrail 执行口径的现状说明。
- `docs/EXCEPTION_HANDLING.md`
  - 继续作为异常处理指南，但本轮需补齐关键链路的三档策略矩阵。

生效规则：

1. 若问题属于“当前已经生效的 gate / CI / pre-commit / contract 现状”，仍以仓库当前配置与 active docs 为准。
2. 本 spec 规定的是本轮 remediation 的目标态与依赖规则；只有在对应实现同步进入 `code / docs / contract / ledger` 后，相关条目才变成新的现行口径。
3. 若后续 implementation plan 与本 spec 在共享写集、波次顺序或目标态上冲突，应先回到本 spec review，而不是直接按 plan 强推。

## 全局治理原则

### 1. 先恢复裁判，再治理热点

工程门禁与本地入口是这轮 remediation 的 `Wave 0`，优先级高于任意业务热点治理。没有可信的本地执行入口和 guardrail 口径，就不允许把后续热点收口结果视为稳定。

### 2. 真实 owner 不得重新藏回过渡层

以下结构在本轮中都视为过渡结构，而不是目标边界：

- 模块级代理层
- lazy import wrapper
- 兼容导出 facade
- 手工 mapping + helper bag 集合文件
- 动态 `dict[str, Any]` 依赖拼装层

允许短期兼容保留，但禁止继续吸入新的真实业务编排职责。

### 3. schema / registry / policy 必须成为真相源

凡是配置字段、异常策略、strict hotspot 清单、helper 注册表这类“会被多个入口共享解释”的对象，必须有显式 owner 和单一真相源，不得继续依赖 route 文件或入口文件手工维护。

### 4. 热点治理必须带行为锁

每个治理域都必须先补失败测试或 contract，再做最小实现，再做复跑验证。没有行为锁的“顺手拆分”不算合规治理。

## 共享写集与波次依赖

### 全局共享写集

以下文件视为全局共享写集：

- `docs/GOVERNANCE_LEDGER.md`
- `docs/CI_LAYERED_STRATEGY.md`
- `.github/workflows/ci.yml`
- `.pre-commit-config.yaml`

规则：

1. 同一波次内，只允许一个 implementer 修改这些文件。
2. 对这些文件的改动必须在对象级 task review 通过后，由主代理或主线程串行落地。

### 关键热点共享写集

- `admin/routes_config.py`
  - 同时属于 `Admin Config` 与 `Exception Policy` 的共享热点。
  - 必须先完成 schema / registry 收口，再做异常策略分档。
- `tg_bot/common/parser_share.py`
  - 同时属于 `Exception Policy` 与 `Share Hotpath` 的共享热点。
  - 必须先完成 parser 辅助链异常策略收口，再推进 share 主链 owner 重构。

### 波次顺序

- `Wave 0`：工程门禁与本地入口
- `Wave 1`：Crawler Admin + Admin Config
- `Wave 2`：Exception Policy
- `Wave 3`：Share Hotpath + Notifier Runtime
- `Wave 4`：Test Asset Rationalization

前置 gate 规则：

1. `Share Hotpath` 虽然排在 `Wave 3`，但仍然继承 `0406 / 0408` 已定义的 `Parser gate` 前置条件。
2. 凡是触碰 `callbacks.py`、`parser_share.py`、`decision_rules.py` 这类 parser-dependent 热点的 task，至少必须在 parser corpus / contract / output shape 锁已到位后才能启动。
3. 如果后续 plan 想在 `Parser gate` 未满足前提前启动 share 相关治理，必须走显式 follow-up exception，而不是默认放行。

并行规则：

1. `Wave 0` 不得与任何业务治理并行。
2. `Wave 1` 中 `Crawler Admin` 与 `Admin Config` 可以并行，但 docs / ledger 由主线程串行落账。
3. `Wave 2` 必须晚于 `Admin Config`，不得与 `Share Hotpath` 并行。
4. `Wave 3` 中 `Share Hotpath` 与 `Notifier Runtime` 可以并行，但都不得回写全局共享写集。
5. `Wave 4` 默认最后执行，不与主业务 plan 并行。

## 治理域设计

### 1. 工程门禁与本地入口

#### 现状

- `tools/check_tree_clean.py` 当前把 `.venv`、`__pycache__`、`.pytest_cache`、`.ruff_cache`、`.DS_Store` 等一并视为失败项。
- `tools/run_guardrails.py` 在当前工作树下并非默认可执行通过。
- 系统 `python3` 与仓库目标 Python 版本不一致，本地入口存在环境漂移风险。

#### 目标态

1. `tree_clean` 明确区分：
   - `release-surface`
   - `worktree-hygiene`
2. `run_guardrails` 明确区分：
   - `local`
   - `ci`
   - `full`
3. strict hotspot / guardrail target 列表有单一真相源。
4. 本地开发者有统一、显式的 repo-local Python 3.12 验证入口，用于锁定工具执行姿势，而不是扩张为环境/bootstrap 改造工程。

#### owner 边界

- `tools/check_tree_clean.py`
  - 只负责工作树扫描语义，不负责决定所有调用场景。
- `tools/run_guardrails.py`
  - 只负责编排门禁模式，不内嵌多套热点列表。
- `tools/guardrail_targets.py`
  - 负责 strict target registry。
- `scripts/dev_verify.sh`
  - 负责 repo-local Python 3.12 的默认验证入口姿势。

#### 禁止回流

1. 不允许继续把 “发布面洁净” 和 “工作树卫生” 混成一个失败语义。
2. 不允许 CI、pre-commit、本地脚本分别维护各自的 strict 文件名单。
3. 不允许再通过系统解释器隐式运行 repo-local tooling。

#### 验收信号

- `tools.run_guardrails --mode local` 在推荐本地入口下可直接执行。
- `tests/contract/test_engineering_guardrails_rollout_contract.py` 与对应 unit test 通过。
- `docs/CI_LAYERED_STRATEGY.md` 与工具实现一致。

### 2. Crawler Admin Facade Follow-up

#### 现状

- `services/crawler/usecases.py` 继续承担 facade、runtime glue、deps 拼装、兼容层职责。
- 存在对 `admin_runtime_snapshot` 私有符号的 sibling import。
- handler 依赖仍以无约束字典方式拼装。

#### 目标态

1. `usecases.py` 退化成薄 facade。
2. runtime / response / deps 有独立 owner。
3. 对 `admin_runtime_snapshot` 只消费 public API。
4. handler deps 使用 typed dataclass 或等价显式结构表达。

#### owner 边界

- `services/crawler/usecases.py`
  - 只保留对外 usecase facade。
- `services/crawler/usecase_response.py`
  - 负责 response shaping。
- `services/crawler/usecase_runtime.py`
  - 负责 await / pool / runtime glue。
- `services/crawler/usecase_deps.py`
  - 负责 typed deps assembly。

#### 禁止回流

1. 不允许继续从 sibling module import 下划线私有 helper。
2. 不允许 `usecases.py` 再回流 response helper 和 runtime helper。
3. 不允许新增裸 `dict[str, Any]` 作为 handler deps 总线。

#### 验收信号

- `services/crawler/usecases.py` 明显减重，私有 import 边界测试通过。
- `tests/unit/test_crawler_usecases_pr3.py`、相关 contract 与 modularity 检查通过。

### 3. Share Hotpath Deproxy

#### 现状

- `tg_bot/features/share/callbacks.py` 仍持有 `_xxx_module()` 代理族、`__getattr__` 与兼容转发逻辑。
- `tg_bot/common/parser_share.py` 动态依赖入口过多。
- `application/usecases/share_resolver/decision_rules.py` 同时承载 ports access、规则决策与结果整形。

#### 目标态

1. `callbacks.py` 不再持有模块级代理族。
2. compat 兼容层收敛到专用 owner。
3. `parser_share.py` 只保留 parser owner，不继续散落动态依赖入口。
4. `decision_rules.py` 退化为 facade，policy / result / ports seam 分离。

#### owner 边界

- `tg_bot/features/share/callback_deps.py`
  - 显式依赖注册。
- `tg_bot/features/share/callback_compat.py`
  - 历史 patch seam 与兼容导出边界。
- `tg_bot/common/parser_share.py`
  - 只负责 parser 主线与结构化输出。
- `application/usecases/share_resolver/decision_*`
  - 分别承载 policy / result / ports owner。

#### 禁止回流

1. 不允许新增新的模块级代理层。
2. 不允许把 parser 的异常降级、pattern 入口和 message normalizer 再堆回单文件。
3. 不允许用新的 compat facade 继续承载真实决策 owner。

#### 验收信号

- `callbacks.py` 中 `_xxx_module()` 与 `__getattr__` 族被清退。
- `parser_share` 与 `decision_rules` 的 owner boundary 测试通过。
- 相关 modularity 热点不再反弹。

### 4. Admin Config Schema / Registry

#### 现状

- `admin/routes_config.py` 仍手工维护配置映射、env codec、敏感字段策略、HDHive 特例 merge。
- schema 不是单一真相源，新增字段需要多点补洞。

#### 目标态

1. 配置字段通过 registry / schema 声明。
2. env 编解码、敏感字段策略和列表型字段处理迁入 codec owner。
3. HDHive 多账号特例迁入专用模块。
4. `routes_config.py` 只保留 route + wiring。

#### owner 边界

- `services/admin_config/field_registry.py`
  - 字段注册表真相源。
- `services/admin_config/schema.py`
  - section/schema 组装与 dump。
- `services/admin_config/env_codec.py`
  - env 编解码与 masking 策略。
- `services/admin_config/hdhive_accounts.py`
  - HDHive 多账号特例。
- `admin/routes_config.py`
  - endpoint 与 usecase wiring。

#### 禁止回流

1. 不允许 route 文件继续持有大块配置字段 mapping 常量。
2. 不允许 `_get_str/_get_int/_get_float/_get_bool` 族继续作为 route 层真相源。
3. 不允许敏感字段策略分散在 route、usecase、UI 兼容回退之间各自实现。

#### 验收信号

- registry / schema / codec 的 roundtrip 与 property test 通过。
- `admin/routes_config.py` 不再是配置 owner。

### 5. Exception Policy Governance

#### 现状

- `bootstrap`、`admin/routes_config.py`、`tg_bot/common/parser_share.py` 等关键链路上存在宽泛异常兜底。
- “哪些必须 fail-fast、哪些允许降级” 没有形成统一矩阵。

#### 目标态

1. 文档化三档策略：
   - `fail-fast`
   - `degrade-with-log`
   - `best-effort`
2. 关键启动链路和关键配置链路上的宽泛异常按矩阵收紧。
3. `tools/scan_swallowed_exceptions.py` 继续只负责静默吞异常的探测，不替代 broad-exception 政策。
4. broad catch 的增量控制继续由 baseline + contract 真相源负责，本轮只把关键目录的策略与这套真相源重新对齐。

#### owner 边界

- `docs/EXCEPTION_HANDLING.md`
  - 三档矩阵的人类解释层。
- `tools/scan_swallowed_exceptions.py`
  - swallowed exceptions 的机器真相源，负责静默吞异常探测。
- `tools/baselines/broad_exception_paths.txt` + `tests/contract/test_no_broad_exception_outside_boundaries.py`
  - broad-exception 的机器真相源，负责关键目录 broad catch 增量控制。
- `bootstrap/*`
  - 关键初始化失败语义。
- `admin/routes_config.py` / `tg_bot/common/parser_share.py`
  - 只保留合规档位的降级策略。

#### 禁止回流

1. 不允许关键启动链继续用 broad catch 假装启动成功。
2. 不允许 parser 结构性错误被吞掉后继续装成正常解析。
3. 不允许关键目录新增无文档支撑的裸 `except Exception`。

#### 验收信号

- exception policy contract 通过。
- `scan_swallowed_exceptions.py` 与 swallowed-exception 口径保持一致。
- broad-exception baseline 与 contract 对关键目录的约束与文档矩阵一致。

### 6. Notifier Runtime Hotspot

#### 现状

- `notifier/worker.py` 仍保留较重的生命周期与上下文胶水逻辑。
- `notifier/telegram/telegram_notifier.py` 仍持有 fallback caller 与 send pipeline glue。

#### 目标态

1. `NotificationWorker` 退化为 facade。
2. lifecycle、context、telegram fallback caller、send pipeline 各有独立 owner。
3. transport fallback 不再和主 notifier orchestration 混在一起。

#### owner 边界

- `notifier/worker_lifecycle.py`
  - worker start / stop / cleanup。
- `notifier/worker_context.py`
  - runtime context / envelope 准备。
- `notifier/telegram/telegram_fallback_caller.py`
  - 本地 transport fallback。
- `notifier/telegram/telegram_send_pipeline.py`
  - image candidate / caption entity / chunk glue。

#### 禁止回流

1. 不允许把 lifecycle helper 再塞回 `NotificationWorker`。
2. 不允许把 `_LocalTelegramCaller` 或同类 fallback glue 再回流到主 notifier 文件。
3. 不允许新的 pipeline 阶段继续无边界挂靠在 `telegram_notifier.py`。

#### 验收信号

- worker / notifier owner boundary test 通过。
- 热点 modularity 检查不再由这两个主文件主导。

### 7. Test Asset Rationalization

#### 现状

- 超长 contract / unit 文件已经开始变成理解和修改热点。
- 公共 builder / assertion / fixture 复用不足。

#### 目标态

1. 先补 helper owner，再拆超长测试文件。
2. 拆分过程不改变 collect 结果、不改变 contract 语义。
3. 重复 builder、重复断言和重复伪模块装配迁入 `tests/helpers/*`。

#### owner 边界

- `tests/helpers/*`
  - 公共 builder / assertion / fixture helper。
- 超长 contract / unit 文件
  - 收成按主题拆分的测试文件，不再兼作 helper 容器。

#### 禁止回流

1. 不允许为了“拆文件”改变测试 ID、测试语义或 contract 含义。
2. 不允许 helper 再次散落回超长测试文件内部。
3. 不允许在业务热点尚未稳定前抢跑大规模测试瘦身。

#### 验收信号

- `pytest --collect-only -q` 结果稳定。
- 目标超长测试文件体量下降，helper 被明确消费。

## 验收标准

本轮 remediation 只有同时满足以下条件，才视为完成：

1. `Wave 0` 的工程门禁与本地入口落地，并恢复本地验证可信度。
2. 七个治理域都拥有显式 owner、禁止回流规则和对应行为锁。
3. 共享写集顺序被遵守，没有出现 `routes_config.py`、`parser_share.py` 的交叉误改。
4. `ledger / CI / contract / docs` 与实现口径同步，没有多套真相源并存。
5. 新拆 owner 没有让过渡结构重新回流承载真实编排。

## 风险与停止条件

### 主要风险

1. 为了追求拆分速度，提前并行触碰共享热点文件，导致 merge 冲突和边界回流。
2. 工程门禁修了一半就开始大规模业务治理，导致裁判口径继续漂移。
3. 异常策略收紧过头，把原本允许降级的辅助路径误改成 fail-fast。
4. 测试瘦身过早启动，放大与业务治理的共享写集冲突。

### 停止条件

出现以下任一情况，必须停回 review：

1. `tools.run_guardrails --mode local` 重新退化成默认不可执行。
2. 关键 contract：
   - `tests/contract/test_governance_guardrails_contract.py`
   - `tests/contract/test_hotspot_guardrails_phase2_contract.py`
   - `tests/contract/test_no_broad_exception_outside_boundaries.py`
   出现不明回归。
3. 任一对象级 plan 触碰未声明的核心共享热点。
4. 任何过渡层重新承载真实业务编排职责。

## 与实现计划的映射关系

本 spec 对应以下 `2026-04-13` implementation plan：

- `docs/superpowers/plans/2026-04-13-governance-remediation-overall-scheme.md`
- `docs/superpowers/plans/2026-04-13-engineering-guardrails-and-local-entry-rollout.md`
- `docs/superpowers/plans/2026-04-13-crawler-admin-facade-followup-rollout.md`
- `docs/superpowers/plans/2026-04-13-share-hotpath-deproxy-rollout.md`
- `docs/superpowers/plans/2026-04-13-admin-config-schema-registry-rollout.md`
- `docs/superpowers/plans/2026-04-13-exception-policy-governance-rollout.md`
- `docs/superpowers/plans/2026-04-13-notifier-runtime-hotspot-rollout.md`
- `docs/superpowers/plans/2026-04-13-test-asset-rationalization-rollout.md`

映射规则：

1. 本 spec 负责上位目标态、边界、波次和停止条件。
2. 对象级 plan 负责具体文件、测试、命令和提交粒度。
3. 若对象级 plan 与本 spec 冲突，以本 spec 为准；必要时先修 plan，再实施。

## 结论

`2026-04-13` 这轮 remediation 的本质，不是“再做一轮热点拆分”，而是把门禁、owner、policy、测试资产和执行波次重新对齐成一套可持续的治理口径。

只有先把这份上位 spec 立住，后续 plan 才不是各说各话；只有先恢复门禁可信度，后续热点收口才有资格被称为稳定治理，而不是新一轮临时胶水。

# Dynamic Boundary and Exception Governance Design

## 背景

`2026-04-23` 这一轮核查暴露的问题，已经不是“仓库里有一些 `except Exception` 和 `import_module` 需要顺手清理”，而是三类治理债同时纠缠在一起：

1. 动态导出和懒加载边界过多，真实 owner 被 `_EXPORT_MAP + __getattr__` 隐藏，重构半径和依赖方向都不透明。
2. `warn_once` 与 broad catch 大量存在，但更严重的问题不是数量，而是异常归因错误、降级语义混杂、owner 责任被吞没。
3. 仓库虽然已经有 `hotspot governance`、`exception policy`、`compatibility debt` 等治理资产，但 `docs / CI / contract / pre-commit / 行为锁` 没有形成单一执行闭环，导致“方案很多，现状仍在回流”。

一句人话：现在真正危险的不是某一处具体实现，而是“动态边界 + 宽异常 + 护栏断裂”这套组合拳已经开始系统性影响可读性、可追踪性和重构安全性。

## 问题陈述

结合仓库现状与定向核查，当前问题主要集中在以下三簇。

### 1. `services/dedup` 动态边界已经不是薄兼容层

以下文件目前不是简单的 facade，而是在包层级承载了真实 API 暴露与依赖裁剪职责：

- `services/dedup/__init__.py`
- `services/dedup/services/__init__.py`
- `services/dedup/core/__init__.py`
- `services/dedup/models/__init__.py`
- `services/dedup/utils/__init__.py`

其中最危险的是：

1. `services/dedup/__init__.py`
   - 把 `core / models / stores / services / factory` 统一挂到包根。
   - 上游一旦 `from services.dedup import X`，真实 owner 就被包根闸门截断。
2. `services/dedup/services/__init__.py`
   - 文件头明确声明业务层依赖 `core / stores / integrations`，却仍通过按需导入回避显式 import 链。
   - 这类结构高度疑似在掩盖循环依赖或层次越界。
3. `services/dedup/core/__init__.py`
   - 连 `_detect_*` 这类私有 helper 也被卖进公共导出面，导致内部实现细节泄漏到包级 API。

相比之下，以下文件目前更像薄兼容门面，而不是本轮主战场：

- `integrations/emby/__init__.py`
- `services/forward/__init__.py`
- `services/admin_auth/__init__.py`

### 2. 异常处理的问题在于“归因失真”，而不只是“catch 太宽”

当前 broad catch 并非全都不合理。以下区域属于相对合理的边界 catch：

- `services/settings/usecases.py`
  - 配置保存、回滚、验证失败后有明确 `fail` 语义，并转成上层可理解异常。
- `crawler/db/sqlite.py`
  - SQLite capability / fallback 边界较为明确。
- `integrations/emby/client.py`
  - 外部依赖降级仍保留了日志与异常链。
- `services/runtime/usecases.py` 中 `stop_task`
  - 后台任务停止属于 best-effort 收口，允许保守兜底。

真正的问题集中在以下热点：

1. `services/dedup/emby_gateway.py`
   - 多处运行期异常被统一记成 `__init__` 或 `ignored:__init__`。
   - 这会直接污染排障线索，让日志指向错误 owner。
2. `services/pages/dashboard_service_loader.py`
   - 多段 broad catch 把 provider / settings / health 问题统统压成默认值或“未配置”。
   - 页面看起来还能渲染，但真实失效点被隐藏。
3. `services/runtime/usecases.py`
   - `service_manager`、legacy task、stop event 三类 owner 被 broad catch 混成一锅。
   - 最后往上只剩“应用失败已忽略”，无法追踪真正坏掉的责任点。

### 3. 治理护栏存在，但闭环没接上

仓库已经有以下真实生效的治理资产：

- `tests/contract/test_no_broad_exception_outside_boundaries.py`
- `tests/contract/test_hotspot_guardrails_phase2_contract.py`
- `tests/contract/test_dedup_factory_boundary_contract.py`
- `tests/contract/test_import_path_equivalence.py`
- `tools/guardrail_targets.py`
- `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`
- `docs/superpowers/plans/2026-03-25-compatibility-debt-governance.md`
- `docs/superpowers/plans/2026-04-13-exception-policy-governance-rollout.md`

但当前仍有两个关键缺口：

1. `pre-commit` 同步护栏未被 contract 明确锁住。
   - `phase2 contract` 当前主要校验 `docs / CI / shared registry`，没有把 `pre-commit` 作为同等真相源验证。
2. 行为级锁不足。
   - 现有 contract 多偏静态文本、AST、import 等价性和 baseline 同步。
   - 针对 `P0/P1` hotspot 的行为级锁远远不够，导致“静态上更干净、行为上更危险”的回归难以及时发现。

## 目标

这份 design 的目标是：

1. 明确本轮治理的核心对象不是“全仓所有坏味道”，而是 `动态边界收口 + 异常归因分档 + 护栏闭环` 三个互相依赖的治理域。
2. 定义 `P0 / P1 / P2` 热点簇与波次顺序，避免继续按单点坏味道打补丁。
3. 明确哪些动态导出属于可保留薄兼容层，哪些已经是必须去代理化的真实热点。
4. 明确 broad catch 的三档策略：`fail-fast / degrade-with-log / best-effort`，并区分“合理边界”与“吞 owner 语义”。
5. 把 `docs / CI / pre-commit / contract / 行为锁` 统一进一个治理闭环，防止真相源漂移。
6. 为后续 implementation plan 提供上位口径与共享写集约束。

## 非目标

这份 design 不负责：

1. 一次性清空全仓所有 `import_module`、`__getattr__`、`warn_once`、`except Exception`。
2. 立即删除所有兼容门面。
3. 在正文中展开具体代码 patch 步骤；那属于后续 rollout plan。
4. 把本轮治理扩张成“全仓模块化重写”。
5. 推翻现有 `0408 / 0413` spec 中仍有效的 guardrail 口径。

## 方案比较

### 方案 A：全仓一次性清扫

做法：

- 直接按计数从高到低清所有 `import_module / __getattr__ / except Exception / warn_once`。

优点：

- 表面数字下降最快。

缺点：

- 共享写集极大。
- 当前行为锁不足，极易出现“看起来更整洁，行为却炸穿”的回归。
- 过渡层、真实 owner、外部兼容面会被混在一起处理，风险不可控。

### 方案 B：只补 guardrail，不动热点 owner

做法：

- 继续强化 docs / CI / baseline / contract。
- 暂时不碰 `dedup / runtime / dashboard` 的真实热点。

优点：

- 风险最低。

缺点：

- 只能防止继续变坏，不能消除现有主灶。
- `services/dedup` 的动态代理与异常 owner 污染仍会持续影响后续重构。

### 方案 C：分波次治理，先补行为锁与真相源闭环，再收口真实热点

做法：

- 先恢复裁判，再拆主灶。
- 允许并行，但必须隔离共享写集。

优点：

- 风险和收益平衡最好。
- 与现有治理体系兼容，不需要推倒重来。
- 可以真正消除 `P0` 热点的结构性问题，而不是只降低噪声。

结论：

- 推荐方案 C。

## 真相源关系

本 design 是以下文档的补充上位设计，不替代它们：

- `docs/superpowers/specs/2026-04-08-hotspot-governance-master-spec.md`
- `docs/superpowers/specs/2026-04-13-governance-remediation-spec.md`
- `docs/superpowers/plans/2026-03-25-compatibility-debt-governance.md`
- `docs/superpowers/plans/2026-04-13-exception-policy-governance-rollout.md`
- `docs/GOVERNANCE_LEDGER.md`
- `docs/CI_LAYERED_STRATEGY.md`
- `docs/EXCEPTION_HANDLING.md`

生效规则：

1. 当前已经生效的 `CI / contract / baseline / strict hotspot registry` 口径仍以现有仓库配置为准。
2. 本 design 规定的是本轮治理的目标态、波次顺序、共享写集与停止条件。
3. 只有当后续实现同步进入 `code / docs / contract / pre-commit / ledger` 后，相关条目才成为新的现行口径。
4. 若后续 rollout plan 想改变本 design 定义的 `P0/P1` 顺序、共享写集或 stop condition，必须先回到本 design review，而不是在 plan 里临时扩边。

## 热点等级

### `P0`：必须优先处理的真实热点

- `services/dedup/__init__.py`
- `services/dedup/services/__init__.py`
- `services/dedup/core/__init__.py`
- `services/dedup/emby_gateway.py`
- `services/pages/dashboard_service_loader.py`
- `services/runtime/usecases.py`

判定理由：

1. 位于高频调用链或广泛导出面。
2. 共享写集大，后续很多对象级变更都会碰到。
3. 同时承担真实 owner 语义与过渡职责，最容易藏逻辑。
4. 一旦回归，影响面大且难追踪。

### `P1`：第二波治理对象

- `services/dedup/models/__init__.py`
- `services/dedup/utils/__init__.py`
- `domain/tmdb_match/__init__.py`
- `services/settings/usecases.py`
- `crawler/db/sqlite.py`

判定理由：

- 结构或异常策略仍有治理价值，但不是当前最危险的主灶。
- 更适合在 `P0` 收口后，以 piggyback 或 follow-up 方式处理。

本轮硬口径：

- `P1` 不纳入当前主 implementation plan 的必做范围。
- 只有在某个 `P0` 任务已经显式触碰对应 `P1` 文件，且改动能保持在对象级最小写集内时，才允许作为 piggyback 一并收口。
- 若 `P1` 需要独立扩边、独立验证矩阵或新增共享写集，则必须延期到下一份 follow-up design / plan，不能在本轮计划里顺手打包。

### `P2`：暂不抢跑

- `integrations/emby/__init__.py`
- `services/forward/__init__.py`
- `services/admin_auth/__init__.py`

判定理由：

- 当前文本证据显示它们更像薄兼容门面。
- 如果内部主干依赖先断开，这些门面短期继续保留是可接受的。

## 目标态设计

### 1. 动态边界目标态

#### 真实 owner 原则

以下结构不得再承载真实 owner：

- 包根 `__getattr__` 动态导出
- lazy barrel
- 兼容 facade
- 仅为绕开 import 链而存在的 wrapper

目标态要求：

1. 主干内部依赖必须显式导入 canonical module。
2. 包根只允许保留少量稳定公共 API，不再充当全域转发闸门。
3. 私有 helper 不得通过 `__all__` 或包级 facade 外露。
4. 兼容门面若保留，必须是薄委托，不能继续吸入新逻辑。

#### `dedup` 结构目标态

- `services/dedup/__init__.py`
  - 收缩为有限稳定公共导出面。
  - 禁止再直接暴露 `core/models/stores/services/factory` 的大杂烩出口。
- `services/dedup/services/__init__.py`
  - 内部消费方改走具体模块。
  - 若存在循环依赖，必须显式拆 owner 或下沉依赖，而不是继续靠 lazy import 压住。
- `services/dedup/core/__init__.py`
  - 公共 API 与私有 helper 明确分离。

### 2. 异常治理目标态

#### 三档策略矩阵

1. `fail-fast`
   - 配置真相源损坏、关键启动依赖缺失、结构性输入错误。
   - 要求：抛出明确异常或映射后的领域错误，不允许静默继续。
2. `degrade-with-log`
   - 外部能力探测失败、可选 provider 不可用、页面非核心增强信息缺失。
   - 要求：保留真实 owner、site、异常链和下一步提示，允许降级继续。
3. `best-effort`
   - 停止后台任务、回收资源、可重试收尾动作。
   - 要求：明确声明“失败已忽略”的边界，不能污染主业务语义。

#### 归因原则

1. `warn_once` 的 `key / site / message` 必须对应真实 owner。
2. 不允许把运行期错误统一伪装成初始化错误。
3. 页面 fallback 不允许把 provider 契约问题全压成“未配置”。
4. runtime 编排 catch 必须按 owner 分段，而不是总 catch。

### 3. Guardrail 目标态

当前已有三类护栏：

1. broad-exception baseline 护栏
2. strict hotspot registry 护栏
3. 边界/兼容契约护栏

本轮新增目标：

1. 把 `pre-commit` 同步纳入 contract 校验，形成 `docs / CI / pre-commit / registry` 四向一致。
2. 为 `P0/P1` 热点补行为级锁。
3. 行为锁至少覆盖：
   - `dedup` 公共导出行为
   - `emby_gateway` 异常归因与日志 owner 语义
   - `dashboard` 降级语义
   - `runtime` 的 TG polling owner 语义

## 波次与并行规则

### `Wave 0`：恢复裁判

目标：

- 补 `pre-commit` 同步护栏
- 为本轮会在 `Wave 1` 实际动刀的 `P0` 热点补行为锁

显式允许范围：

- `tests/contract/*`
- `tools/guardrail_targets.py`
- `.pre-commit-config.yaml`
- `docs/CI_LAYERED_STRATEGY.md`
- `docs/GOVERNANCE_LEDGER.md`
- 与上述护栏直接相关的最小行为测试文件

规则：

1. 不修改 `P0` 生产热点实现。
2. 先把验证闭环补齐，再动 owner。
3. `Wave 1` 中将被修改的 `P0` 文件，如果没有对应行为锁或等价 guardrail，不允许进入实现阶段。

### `Wave 1`：并行治理两条主灶

#### 轨道 A：`dedup` 去代理化

范围：

- `services/dedup/__init__.py`
- `services/dedup/services/__init__.py`
- `services/dedup/core/__init__.py`
- 必要时连带触及它们的直接消费方与对应行为测试

#### 轨道 B：异常归因收束

范围：

- `services/dedup/emby_gateway.py`
- `services/pages/dashboard_service_loader.py`
- `services/runtime/usecases.py`
- 与上述文件直接绑定的行为测试

并行条件：

1. 两条轨道不得修改同一文件。
2. 全局共享写集由主线程串行回写。

### `Wave 2`：治理闭环回写

目标：

- 同步 docs / CI / pre-commit / contract / ledger
- 校准 broad-exception baseline 与原因映射

规则：

1. 串行执行。
2. 不得在该波次继续扩张新的业务热点实现。

### `Wave 3`：收尾薄兼容门面

对象：

- `integrations/emby/__init__.py`
- `services/forward/__init__.py`
- `services/admin_auth/__init__.py`

前置：

- 内部主干已不再依赖这些兼容路径。

## 共享写集

以下文件为全局共享写集：

- `docs/GOVERNANCE_LEDGER.md`
- `docs/CI_LAYERED_STRATEGY.md`
- `.github/workflows/ci.yml`
- `.pre-commit-config.yaml`
- `tools/guardrail_targets.py`

规则：

1. 同一波次内只允许一个实现线程修改这些文件。
2. 对这些文件的回写必须在对象级实现通过 review 后，由主线程串行落地。

## 验证策略

### 静态护栏

- broad-exception baseline 对齐
- strict hotspot registry 对齐
- import/boundary contract 对齐

### 行为护栏

至少需要以下三类行为锁：

1. `dedup` 导出面行为锁
   - 锁定 canonical import 与允许保留的 facade 面。
2. `emby_gateway` 异常归因锁
   - 锁定 `warn_once` 的 owner、site、message 与异常链归属，防止运行期错误继续伪装成初始化错误。
3. `dashboard` 降级语义锁
   - 锁定 provider 失败、配置缺失、健康检查异常的差异化表现。
4. `runtime` owner 语义锁
   - 锁定 TG polling 在 `service_manager / legacy task / stop event` 三类 owner 下的行为与日志语义。

### 验收信号

1. `P0` 热点的行为锁先红后绿。
2. `pre-commit` 同步护栏纳入 contract 后，`docs / CI / pre-commit / registry` 不再漂移。
3. `dedup` 包根和子包级动态导出面显著收缩，真实 owner 可追踪。
4. `emby_gateway / dashboard_service_loader / runtime/usecases` 的异常归因不再伪装 owner。

## Stop Conditions

出现以下任一情况必须停下并重新评审：

1. 为了修 `dedup` 动态导出而开始大规模改写无关模块。
2. `Wave 0` 尚未建立行为锁，就直接进入 `P0` 结构改造。
3. 两条并行轨道开始争用共享写集。
4. 为了减少计数而牺牲现有外部兼容契约，却没有对应迁移说明与行为锁。
5. rollout plan 试图把 `P2` 门面清理提前成 `P0` 主任务。

## 结果要求

本 design 通过 review 后，下一步必须产出 implementation plan，且 plan 必须满足：

1. 先做 `Wave 0`，不得跳过。
2. `Wave 1` 两条轨道的任务边界和写集必须显式拆开。
3. 每个任务都必须带失败测试、最小实现、定向验证和回写范围。
4. 计划执行必须遵守 `subagent-driven-development` 的对象级实现与 review 流程。

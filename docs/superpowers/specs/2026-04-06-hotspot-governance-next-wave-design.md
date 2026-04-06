# Hotspot Governance 0406 Next-Wave Design

## 背景

`2026-04-05` 的热点治理设计文档已经定义了主执行波次的治理目标、热点簇分组、阶段顺序与第一批 rollout 的上位口径，但 `2026-04-06` 新增的两类文档不再只是同一份 plan 的日期顺延：

1. 一份跨波次的总治理路线图，用来管理当前主波次、下一轮扩展项与升格规则。
2. 一份 next-wave 的 `NQ-01` 到 `NQ-10` 合并执行计划，用来承接主波次之外、但已经具备独立施工价值的治理项。

如果继续让这两份 `0406` 文档只“默认继承” `0405 spec`，流程上会出现两个问题：

1. `spec -> plan` 的映射关系不再明确，容易把“新增治理层级”误当成“旧计划的轻微修订”。
2. `overall roadmap` 与 `next-wave rollout` 的文档角色不同，但没有上位设计显式定义，后续容易再次把 roadmap 当 implementation plan 使用。

因此需要单独补一份 `0406` 级别的上位 spec，专门收口新增的文档层级、边界与映射关系。

## 目标

1. 为 `2026-04-06` 新增的热点治理文档结构提供独立上位设计依据。
2. 明确 `0405 spec`、主执行波次、总治理路线图与 next-wave rollout 之间的职责边界。
3. 把 `NQ-01` 到 `NQ-10` 纳入可追溯的 next-wave 治理口径，而不是继续停留在口头 backlog。
4. 让后续围绕 `0406` 新计划的修订、执行和 review 都有唯一真相源可依。

## 非目标

1. 不改写 `2026-04-05` 已经批准的主波次技术拆分内容。
2. 不把 `NQ-01` 到 `NQ-10` 直接并回当前主执行波次。
3. 不在本 spec 中直接展开每个 `NQ-*` 的逐步施工命令；这些内容属于实现计划。
4. 不因为补 spec 就重新定义所有热点优先级，只处理 `0406` 新增层级所需的文档治理问题。

## 与 0405 Spec 的关系

保留以下分工：

- `docs/superpowers/specs/2026-04-05-hotspot-governance-design.md`
  - 继续作为当前主执行波次的上位设计文档
  - 负责主热点簇、阶段顺序、主 rollout 的总体治理原则
- 本文档
  - 只负责 `2026-04-06` 新增的文档拓扑和 next-wave 治理结构
  - 负责解释为什么需要新增 roadmap 层与 next-wave plan 层

冲突处理规则：

1. 如果问题属于 `PR-G1` 到 `PR-G15` 主执行波次的技术边界、热点分组或阶段顺序，以 `0405 spec` 为准。
2. 如果问题属于 `0406` 新增文档的角色边界、引用关系、next-wave 入口管理或 `NQ-*` 升格规则，以本文档为准。
3. 若 `0405 spec` 与 `0406 plan` 在“当前主波次是否继续扩围”上冲突，以“主波次不回塞 next-wave 项”为准。

## 文档拓扑设计

### 1. 主执行计划

- 路径：`docs/superpowers/plans/2026-04-06-hotspot-governance-rollout.md`
- 角色：当前主波次 implementation plan
- 范围：`PR-G1` 到 `PR-G15`
- 要求：
  - 保持 task-by-task 的执行粒度
  - 继续作为主线施工入口
  - 不吸入 `NQ-*` 的下一轮候选项

### 2. 总治理路线图

- 路径：`docs/superpowers/plans/2026-04-06-hotspot-governance-overall-roadmap.md`
- 角色：roadmap annex / queue 管理文档
- 范围：
  - 当前主波次快照
  - next-wave expansion queue
  - `NQ-*` 升格规则
- 要求：
  - 负责排队、优先级和边界说明
  - 不替代 implementation plan
  - 不承载逐步施工命令

### 3. Next-Wave 合并执行计划

- 路径：`docs/superpowers/plans/2026-04-06-next-wave-nq-01-to-nq-10-rollout.md`
- 角色：next-wave consolidated implementation plan
- 范围：
  - `NQ-01` 到 `NQ-10`
  - 每个 `NQ-*` 保持独立 `Goal / Architecture / File Map / Task / Run / Commit`
- 要求：
  - 作为 next-wave 的唯一施工入口
  - 允许按段独立启动、独立验证、独立提交
  - 不与主执行计划共享写集时强行并波

## 为什么保留“一份 roadmap + 一份 next-wave rollout”

这不是为了把文档搞多，而是为了把两种本来就不同的职责拆开：

1. `overall roadmap` 解决的是“排队与升格规则”问题。
2. `next-wave rollout` 解决的是“被批准后的施工骨架”问题。

如果两者混成一份文档，会同时出现两种坏味道：

1. 队列条目会被误读为已经批准执行。
2. 施工骨架会因为长期 backlog 追加而失去单一入口和可追踪性。

## Next-Wave 准入原则

`NQ-*` 项只有在满足以下条件时，才进入 `0406` next-wave rollout：

1. 已经能明确 live-path 症状、失败语义或性能浪费，而不是只凭“文件很大”。
2. 已经能给出最小文件边界、建议测试锁和建议治理形态。
3. 已经能定义最小验收出口，例如影子实现清退、payload 契约显式化、degraded-path 锁定等。
4. 与当前主执行波次没有不可接受的高冲突写集，或可以明确延后到主波次收尾后执行。

不满足以上条件的候选项，仍然留在 roadmap 层排队，不直接进入 consolidated rollout。

## `NQ-01` 到 `NQ-10` 的文档定位

本轮 next-wave 项分为四类：

1. `影子实现 / 入口收口`
   - `NQ-01`
   - `NQ-02`
2. `基础设施模板 / 公共治理`
   - `NQ-03`
   - `NQ-10`
3. `真实交互工作流测试锁`
   - `NQ-04`
   - `NQ-05`
   - `NQ-08`
4. `share_resolver / 后台任务` 的深水区治理
   - `NQ-06`
   - `NQ-07`
   - `NQ-09`

采用合并计划而非 10 份散文件的原因：

1. 当前它们都属于 next-wave，同一层级管理比散文件更易维护。
2. 每个 `NQ-*` 仍保留独立 task 骨架和独立 commit 建议，没有失去执行颗粒度。
3. 若其中某一项后续膨胀到明显超出当前段落承载能力，再二次拆单即可。

## 风险

### 主要风险

1. 继续把 roadmap 当 implementation plan 使用，导致排队文档承担施工职责。
2. next-wave rollout 因为是合并文档，被误解成“所有 `NQ-*` 必须同一轮一起做”。
3. `0405 spec` 与 `0406 spec` 的职责边界不清，后续修 plan 时又回到口头继承。
4. 新 spec 写出来但 plan 不回填引用，导致流程表面合规、实际不可追溯。

### 控制策略

1. 在两份 `0406` plan 顶部显式标记 `Spec Source` 和 `Document Role`。
2. 继续保留 `0405 spec` 作为主波次上位设计，不在本文档里重复主波次拆分细节。
3. `overall roadmap` 只维护队列与规则，不增加逐步命令。
4. `next-wave rollout` 只维护已批准的 `NQ-*` 施工骨架，不回收 backlog 噪声。

## 成功标准

1. `0406` 新增的两份计划文档都有明确的 spec 来源。
2. 团队能够区分：
   - 哪份是主执行 plan
   - 哪份是 roadmap annex
   - 哪份是 next-wave consolidated rollout
3. 后续新增 `NQ-*` 项时，先判断是否进入 roadmap，还是已具备进入 rollout 的条件。
4. 不再出现“这份 `0406` 文档到底算不算有 spec 背书”的争议。

## 后续步骤

1. 用户审阅本 spec。
2. 若本 spec 需要调整，先修 spec，再修 plan。
3. 以本 spec 为依据使用以下 `0406` 文档：
   - `docs/superpowers/plans/2026-04-06-hotspot-governance-overall-roadmap.md`
   - `docs/superpowers/plans/2026-04-06-next-wave-nq-01-to-nq-10-rollout.md`
4. 若这两份 `0406` plan 与本文档冲突，以本文档定义的文档角色和映射关系为准。

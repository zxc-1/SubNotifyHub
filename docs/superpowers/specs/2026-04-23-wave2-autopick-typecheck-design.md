# Wave 2 Autopick And Typecheck Design

> 状态说明（2026-04-23）：本文档是 `Governance Reliability Wave 2` 的 `Spec C`，负责定义 `TMDB autopick` 热点治理与 `targeted typecheck rollout`。
> 本 spec 关注热点行为边界、静态约束策略和渐进式治理顺序，不直接等价于实现步骤。

## 背景

当前仓库在“热点决策逻辑”和“类型严格度”上有两个明显问题：

1. `domain/tmdb_match/autopick.py` 中的 `_should_block_share_flow_candidate()` 已经成为阈值真值表塞进 if 链的典型热点。
2. 局部类型问题已经足够多，但现状还没有目录级 rollout 策略，容易在“全仓 strict”与“继续摆烂”之间来回横跳。

现状上：

- `autopick` 结构测试已经要求 `should_auto_pick` 通过命名 helper 串联。
- `autopick` 相关单测和 property tests 已经锁住了一部分行为。
- `pyrightconfig.json` 当前仍处于 `typeCheckingMode=standard`，并关闭或降级了多项高价值诊断。
- CI / Main Full / Nightly 已经存在 `pyright` gate，而本地 `pyproject.toml` 里也有 `mypy` 配置，说明仓库不是“没有类型工具”，而是缺统一 scope 和渐进升级策略。
- `tg_bot/app` 的类型问题数量明显少于 `share_resolver` 与 `integrations`，适合作为第一阶段目标。

一句人话：`autopick` 现在像一坨长条件链，类型治理现在像一锅没分层的剩菜。

## 目标

本 spec 的目标是：

1. 将 `autopick` 的阻断规则显式命名，而不是继续埋在长串 if 中。
2. 保持现有阈值真值表和外层 façade 契约稳定，不做行为漂移式“优化”。
3. 定义 targeted typecheck rollout 的分阶段准入顺序。
4. 优先解决低成本高收益的目录，而不是上来就全仓 strict。
5. 把类型治理的重点放在 shape、不安全 coercion、动态 adapter 漂移，而不是追求漂亮的零告警海报。
6. 为 `pyright` 与 `mypy` 定义同一份 targeted strict scope，避免 CI、本地脚本、编辑器配置各走各的。

## 非目标

本 spec 不负责：

1. 改 `autopick` 的阈值策略。
2. 把 application 层 autopick 和 domain 层 autopick 直接合并。
3. 一次性把全仓拉进 strict mode。
4. 仅为了 typecheck 漂亮而改业务语义。
5. 把所有 `Any` 在一轮内彻底消灭。
6. 强行让 `pyright` 与 `mypy` 的所有诊断项完全等价。

## 推荐方案

### A. `autopick` 走“命名 gate 列表 + façade 保持不变”

推荐保留：

- `should_auto_pick`
- `_should_block_share_flow_candidate`

这两个 façade 名字和总体调用结构。

内部改造目标是把 block 逻辑显式化成命名 gate，例如：

- `count_mismatch_guard`
- `query_year_guard`
- `consensus_guard`
- `main_hint_guard`
- `media_type_guard`
- `ambiguity_guard`

设计原则：

1. 每条 gate 只负责一个稳定理由。
2. gate 名必须对应可观测、可定位的规则语义。
3. 外层 orchestrator 仍负责：
   - 组装 profile
   - 组装 share flow signals
   - 执行 gate
   - 保持现有 `fast_path / base_rules / tie_break` 顺序
4. 不得因为拆分结构而顺手改阈值。

### B. targeted typecheck 走“共享 strict scope + 三阶段目录准入”

推荐先引入一份共享 `TYPECHECK_STRICT_TARGETS` registry，供以下入口共同消费：

- `pyright` CI gate
- 本地 targeted typecheck 脚本
- `mypy` 的目录级补充校验
- scope 一致性 contract / guardrail

推荐原则：

1. `pyright` 继续作为现有 CI 的主入口，不另起一套脱节的 gating 体系。
2. `mypy` 用于补足目录级静态约束和错误分类统计，但不要求第一阶段就进入 blocking PR gate。
3. `pyrightconfig.json` 不直接手写 rollout 目录清单，目录范围应从共享 registry 生成或同步校验。
4. 同一阶段内，CI、本地脚本、contract 看到的 strict 目录必须一致。

### 共享 scope 落点

为与 Spec A 的治理面保持一致，`TYPECHECK_STRICT_TARGETS` 的 machine-readable 落点应位于 `tools/typecheck_targets.py` 一类并列模块，而不是继续散在：

- `pyrightconfig.json`
- workflow 内联命令
- 文档列表
- 零散测试常量

`pyrightconfig.json` 保留为配置入口，但不再承担“手写维护 rollout 目录清单”的职责。

推荐阶段如下：

#### 阶段 1：`tg_bot/app`

原因：

- 当前问题数量最少
- 修复收益高
- 适合作为治理模板

#### 阶段 2：`application/usecases/share_resolver`

重点问题：

- 数据 shape 不稳定
- `int()` / `float()` 粗暴 coercion
- payload / state 容器的 `Any | dict | None` 漂移

#### 阶段 3：`integrations`

不按整个目录一锅端，而是按簇推进：

- `tmdb_match`
- `cloud115`
- `cd2`
- `share115`

这样能把高风险动态适配器分开治理，不至于一次性把所有外部集成打翻。

## 备选方案

### 方案 B1：`autopick` 只拆 3 个私有 helper

优点：

- 改动最小

缺点：

- 规则粒度仍然偏粗
- 后续观测与回归定位收益有限

### 方案 B2：直接借鉴 application 侧 gate 组织方式

application 侧已经有更显式的 gate 化组织，但它的职责是增强决策与 trace 产物，不等于 domain 层的兼容判定。

优点：

- 组织方式成熟

缺点：

- 容易把两个层次的职责混掉
- 风险比收益大

结论：

可以借鉴命名和组织风格，但不推荐直接并层。

### 方案 B3：全仓 strict

优点：

- 口号最响

缺点：

- 完全不现实
- 会把工程节奏直接拖死

结论：

不采用。

## `autopick` 设计边界

### 必须保持不变

1. 阈值真值表
2. 外层 façade 名称
3. `should_auto_pick` 的总体行为顺序
4. 现有年份保护、evidence gating 等行为锁

### 允许调整的内容

1. 规则拆分结构
2. 每条 gate 的命名
3. 可观测 trace 名
4. 内部组织方式

### 禁止动作

1. 借治理复杂度之名改业务策略
2. 把 application 层增强逻辑合并进 domain 核心判定
3. 删掉现有 property tests 或放松断言

## Typecheck 设计边界

### 目标问题类型

1. 容器 shape 不稳定
2. 不安全 coercion
3. 动态 adapter / runtime config 的签名漂移
4. 历史 `ignore` 漂移

### 工具角色分工

- `pyright`
  - 角色：现有 CI / 编辑器主入口
  - 重点：目录准入、开发时反馈、主线 gate 可见性
- `mypy`
  - 角色：补充目录级统计与更细粒度的 targeted 校验
  - 重点：治理过程中的错误分桶、迁移前后对比、局部严格度验证

结论不是“二选一”，而是“共享 scope，分工消费”。

### 不是当前目标的问题

1. 所有 stylistic typing 噪音
2. 全仓 every-single-warning 归零
3. 与当前业务无关的边角目录

## Gate 与 CI 策略

### 阶段 1

- `tg_bot/app` 先进入 targeted strict
- `pyright` 先对该目录开启更严格诊断或 targeted gate
- `mypy` 同步输出目录级错误统计
- 初期可以是 non-blocking nightly 或单独脚本

### 阶段 2

- `application/usecases/share_resolver`
- 在阶段 1 稳定后接入共享 strict scope

### 阶段 3

- `integrations` 分簇推进
- 每完成一个簇，再决定是否扩大范围

### 阶段晋级闸口

每一阶段进入下一阶段前，至少满足以下条件：

1. 当前阶段 scope 已冻结到共享 `TYPECHECK_STRICT_TARGETS`，且 CI / 本地 / contract 一致。
2. 当前阶段已有可重复执行的 targeted 命令，输出格式稳定。
3. 当前阶段的存量告警已经完成分类，能区分真实缺陷、历史债和误报。
4. 连续多轮 non-blocking 运行未出现“为消告警而破坏业务语义”的修复倾向。
5. 已形成阶段 baseline snapshot，只允许净减少，不允许带着新增历史债晋级。

### 回退闸口

出现以下任一情况时，阶段必须停止扩张，必要时回退到 non-blocking：

1. 误报或噪音过多，导致当前阶段无法稳定判断真实风险。
2. 修复工作开始频繁碰业务语义，出现“为了过 typecheck 改业务行为”的趋势。
3. targeted 命令耗时、flake 或环境依赖显著失控。
4. 同一阶段 scope 在 `pyright`、`mypy`、本地脚本之间出现分叉。

### 原则

1. 不把大规模历史债直接塞进 PR Gate。
2. 先建立目录级准入与观测，再谈提升到 blocking。
3. `pyright`、`mypy`、本地脚本、contract 必须指向同一份 targeted scope 定义。
4. 是否从 non-blocking 提升到 blocking，必须以阶段晋级闸口为准，而不是“感觉差不多了”。

## 风险

### `autopick`

1. 行为回归
2. 规则命名不稳定导致观测口径漂移
3. 结构拆分后 façade 契约被误伤

### typecheck

1. 目录范围一下拉太大，导致治理节奏失控
2. 为了消告警改坏业务 shape
3. `integrations` 动态适配器一锅端，导致回归定位困难

## 验证策略

### `autopick`

必须保留并强化：

1. 结构测试
2. 年份保护测试
3. property tests
4. 新增 gate 命名稳定性测试

### typecheck

必须保留：

1. 目录级 targeted 命令
2. 当前阶段的错误分类统计
3. `pyright` / `mypy` / 本地脚本 scope 一致性检查
4. 目录准入 contract
5. 阶段 baseline snapshot 只减不增的检查

## 完成定义

只有同时满足以下条件，Spec C 才算完成：

1. `autopick` 的 block 逻辑已经显式命名且可 trace。
2. 阈值真值表没有被偷改。
3. targeted typecheck 有明确的三阶段准入顺序。
4. `tg_bot/app`、`share_resolver`、`integrations` 的治理顺序和目标问题类型已经定义清楚。
5. `pyright` 与 `mypy` 的共享 strict scope 已被定义。
6. CI 与本地入口的 scope 一致性有明确约束。
7. 阶段晋级 / 回退 / baseline freeze 闸口已经写清楚。

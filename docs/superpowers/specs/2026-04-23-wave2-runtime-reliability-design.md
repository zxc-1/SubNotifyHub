# Wave 2 Runtime Reliability Design

> 状态说明（2026-04-23）：本文档是 `Governance Reliability Wave 2` 的 `Spec B`，负责定义“真实 integration tests 扩容”和“异常语义三分法”这两条运行时可靠性主线。
> 本 spec 关注的是运行时边界、验证矩阵和策略契约，不直接等价于实现计划。

## 背景

当前仓库已经有 `tests/integration/`，但其中相当一部分测试更接近“mock 很重的大号 unit test”，并没有真正锁住跨 owner 的运行时链路。

同时，异常策略矩阵已经在 `docs/EXCEPTION_HANDLING.md` 中被明确写出，但运行时代码层面仍缺少统一、可执行的策略契约。

现状表现为：

1. integration 测试数量少于 unit / contract / property，且真实入口链覆盖不足。
2. 很多 integration 直接 monkeypatch 私有 helper，导致无法体现真实 orchestration 边界。
3. 异常语义目前主要体现在文档和局部日志风格里，缺少统一策略字段。
4. HTTP / DB / safe-context / bootstrap 边界已有一些显式 envelope，但“错误分类”和“处理策略”仍混在一起理解。

一句人话：现在既没有足够真的 integration，也没有足够统一的 runtime semantics。

## 目标

本 spec 的目标是：

1. 明确定义“什么叫真实 integration test”。
2. 设计 5 组优先 integration 链路，覆盖当前最关键的运行时路径。
3. 将异常策略从纯文档矩阵升级为统一可执行契约。
4. 将 `category` 与 `handling_semantics` 解耦：
   - `category` 服务于 status / metrics / envelope
   - `handling_semantics` 服务于 `fail-fast / degrade-with-log / best-effort`
5. 统一关键边界日志字段与验证口径。
6. 把“预期降级异常 / 兼容层兜底异常 / 真故障异常”写成可断言的 triage 契约。

## 非目标

本 spec 不负责：

1. 一次性把现有所有 broad catch 清零。
2. 上真实外部服务做 e2e。
3. 重写所有异常类层级。
4. 把所有 integration 立即接入 PR Gate。
5. 把所有现有 integration 全部判死刑后重写。
6. 把 runtime policy registry 塞回 `guardrail_targets.py` 或文档字面串里硬抄。

## 真实 Integration 的定义

本 spec 明确，真实 integration 必须满足以下条件：

1. 从 public entry 或真实 orchestrator 启动。
2. 至少跨越 2 个 owner 边界。
3. 可以 fake 外部 I/O port，但不能 fake 私有协调 helper。
4. 要能证明“模块都对，但连起来也对”。

### Owner 边界口径

为避免后续把“跨 2 个 owner 边界”吵成玄学，本 spec 先把 owner taxonomy 定死：

1. `entry / router`
   - 例如 TG handler、HTTP entry、bridge router
2. `workflow / orchestrator`
   - 例如 share workflow、crawler 主循环、worker runtime
3. `domain policy`
   - 例如匹配策略、选择策略、纯判定逻辑
4. `adapter / infrastructure`
   - 例如外部 API client、plugin registry、消息发送器、queue adapter
5. `state / persistence`
   - 例如 repository、SQLite state、job store、deadletter store

“至少跨越 2 个 owner 边界” 的判定方式是：测试启动点与断言路径里，至少真实经过上述 taxonomy 中两个不同 owner 组的协作，不允许只在同一 owner 组内部打转。

### 允许 fake 的内容

- Telegram / TMDB / 115 / CD2 / HTTP 外部客户端
- 临时 SQLite / 临时目录 / 临时 app state
- 时间、backoff、sleep 等测试时钟

### 禁止 fake 的内容

- `_run_share_resolution`
- `_search_items`
- `schedule_detail_jobs`
- 其他直接决定 orchestrator 流程的私有 helper

换句话说，能 fake 端口，不能 fake 流程。

## 推荐方案

### A. Integration 扩容采用 5 组真实链路

#### 1. `share-entry`

覆盖边界：

- TG 分享入口分发
- singleflight 合并
- processing message 复用
- 无 `TMDB_API_KEY` 或 fallback 分支

目标：

- 锁住 `handlers_share -> workflow -> fallback emit` 的真实链路

#### 2. `crawler-main-loop`

覆盖边界：

- pick job
- run loop
- stage trace
- mark_done / mark_failed
- retry / backoff

目标：

- 锁住主循环与 pipeline 之间的真实协作

#### 3. `notifier-worker`

覆盖边界：

- dedup
- retry requeue
- queue full
- deadletter

目标：

- 锁住 worker runtime 而不是只锁 owner 边界

#### 4. `plugin-bootstrap`

覆盖边界：

- required / optional plugin
- strict / non-strict 行为
- registry 回滚
- app/router 装配

目标：

- 锁住 `create_app` 与 plugin registry 的运行时关系

#### 5. `forward-bridge`

覆盖边界：

- bridge router 装配
- lifecycle / pending state
- 订阅查询 / 刷新边界

目标：

- 锁住 forward bridge 的运行时入口，而不是只测局部 handler

### B. 异常语义采用“分类 / 处理策略”双层模型

推荐引入统一的 `handling_semantics`：

- `fail-fast`
- `degrade-with-log`
- `best-effort`

同时保留现有 `category`：

- `validation`
- `network`
- `database`
- `configuration`
- 其他业务分类

设计原则：

1. `category` 决定 envelope、status、metrics 和错误归类。
2. `handling_semantics` 决定当前边界该终止、降级还是跳过。
3. 边界层统一输出结构化字段：
   - `error_code`
   - `handling_semantics`
   - `failure_stage`
   - `trace_id`

### C. 异常 triage 明确采用三分法

为贴合当前仓库真实治理目标，本 spec 要求在 `category` 与 `handling_semantics` 之上，再明确三类 runtime triage：

1. `预期降级异常`
2. `兼容层兜底异常`
3. `真故障异常`

推荐约束如下：

- `预期降级异常`
  - 适用场景：外部能力缺失、非关键 enrich 失败、可回退路径明确
  - 默认策略：`degrade-with-log`
  - 要求：必须产出稳定 `error_code`，并明确 fallback target
- `兼容层兜底异常`
  - 适用场景：老 payload / 第三方脏数据 / 兼容适配层防御
  - 默认策略：`best-effort` 或受控 `degrade-with-log`
  - 要求：只能出现在 boundary adapter，不得向核心 orchestrator 扩散
- `真故障异常`
  - 适用场景：启动失败、配置保存失败、认证授权失败、状态写入失败
  - 默认策略：`fail-fast`
  - 要求：不得吞掉，不得伪装成功，不得偷渡成“仅告警”

换句话说，三分法回答“这是哪类锅”，`handling_semantics` 回答“这锅当前怎么处理”，两层信息缺一不可。

### Runtime Policy Registry 落点

若 implementation 需要引入 machine-readable runtime policy registry，落点必须与 Spec A 对齐，采用 `tools/runtime_policy_targets.py` 一类并列模块。

它负责承载：

1. `error_category`
2. `error_class`
3. `handling_semantics`
4. 允许 broad catch 的 boundary 清单

它不负责 changed-file detect，也不回流到 `tools/guardrail_targets.py`。

## 备选方案

### 方案 B1：保守 integration 分组三合一

保守方案可以先只拆成 3 组：

- `entry-smoke`
- `runtime-smoke`
- `bridge-startup-smoke`

优点：

- 交付快
- 初期认知成本低

缺点：

- 问题定位粒度粗
- 后面还得拆第二轮

### 方案 B2：异常语义维持现有异常类，仅强化文档与日志规范

优点：

- 改动小

缺点：

- 策略仍然主要靠人脑理解
- 无法形成稳定、可断言的 runtime contract

结论：

integration 保守分组可以作为 rollout 过渡；异常语义只做文档升级不推荐作为终态。

## 错误处理边界

### 允许保留 broad catch 的位置

- transport 层
- safe-context 层
- catch-all HTTP envelope 层

前提：

1. 记录结构化日志
2. 重抛或包装成统一 envelope
3. 不冒充成功

### 严禁降级扩散的链路

- 启动链路
- 配置保存
- 认证 / 权限判定

这些链路只能是 `fail-fast`，不能因为“体验友好”就放水。

### 日志与错误码契约

所有进入 runtime triage 的边界日志，至少要统一以下字段：

- `error_code`
- `error_category`
- `error_class`
- `handling_semantics`
- `failure_stage`
- `trace_id`

其中：

- `error_category` 对应 `validation / network / database / configuration / ...`
- `error_class` 对应 `预期降级异常 / 兼容层兜底异常 / 真故障异常`
- `handling_semantics` 对应 `fail-fast / degrade-with-log / best-effort`

禁止继续用长段模板文案替代结构化字段；“建议查看 traceback”只能作为补充，不得代替机器可聚合信号。

## CI 接入节奏

### 第一阶段

- 先把 `share-entry` 与 `notifier-worker` 接进 targeted integration
- 仍保留其余链路在 Main Full / Nightly

### 第二阶段

- `crawler-main-loop`
- `plugin-bootstrap`
- `forward-bridge`

先跑 Main Full / Nightly，稳定后再考虑提升门禁级别。

### 回滚规则

- 若新增 integration 组连续出现 flake、耗时异常或共享状态污染，则先降级回 Main Full / Nightly
- 不允许通过削弱断言来“修复 flake”

## 风险

### Integration 相关

1. 把 private helper monkeypatch 测试继续冒充 integration
2. async / backoff / 进程级状态导致 flaky
3. 真实链路测试耗时过大，直接拖慢 PR Gate

### 异常语义相关

1. 只把三分法写进文档，不落机器契约
2. 把 `best-effort` 偷渡到启动 / 认证 / 配置保存
3. 继续堆砌大段“建议查看 traceback”的模板文案，日志还是一锅粥

## 验证策略

必须覆盖：

1. 真 integration 边界定义的 contract
2. 每个 integration 分组至少一条 happy path
3. 至少一条失败路径或降级路径
4. `handling_semantics` registry / contract
5. `error_class` 三分法映射 contract
6. 关键边界的结构化日志字段断言

## 完成定义

只有同时满足以下条件，Spec B 才算完成：

1. “真实 integration”的定义已经被写成可执行测试边界。
2. 新增 integration 组能覆盖 5 条关键运行时链路。
3. `handling_semantics` 不是只存在于文档里的概念。
4. `fail-fast / degrade-with-log / best-effort` 的适用边界已经明确。
5. “预期降级异常 / 兼容层兜底异常 / 真故障异常” 已经能被统一断言。
6. CI 接入与回滚策略已经写清楚，不靠临场拍脑袋。

# Crawler Run Handler Follow-Ups Design

## 背景

在 `validate_cron` 收口之后，`services/crawler/run_handlers.py` 里还剩两个明显热点：

1. `run_plan_once`
2. `test_115`

它们都不算长，但问题都很典型：

- `run_plan_once` 把 transport 层异常语义糊成了统一 500。
- `test_115` 把输入解析、环境变量 fallback、外部探测编排和返回契约揉在一起，而且下游还有签名失配风险。

两个点共享同一个写文件 `services/crawler/run_handlers.py`，因此实现必须串行，不能并行落补丁。

## 目标

1. 收紧 `run_plan_once` 的异常语义边界，让“计划不存在”和“未知错误”不再混成同一类 500。
2. 收口 `test_115` 的输入解析和探测编排边界，消掉 cloud115 probe 链路的签名失配风险。
3. 为这两刀分别补齐 handler 级测试、usecase delegation 测试，以及 `test_115` 真实调用链的回归测试。
4. 明确本轮 `run_plan_once` 的 baseline 口径，避免实现阶段出现“保留 broad catch 却误删 baseline”的歧义。

## 非目标

- 不顺手治理 `run_once`、`test_cd2`、`cleanup` 等其他 handler。
- 不重写 `crawler.runtime` 或 `services.cloud115.usecases` 的整体结构。
- 不统一所有 crawler handler 的返回 envelope。
- 不并行实现这两刀。

## 备选方案

### 方案 A：串行两刀，分别收口各自边界（推荐）

- 第一刀：`run_plan_once`
  - 在 `crawler.runtime` 明确“计划不存在”异常语义。
  - 在 `run_handlers.run_plan_once` 做显式异常映射：`HTTPException` 直通、计划不存在映射为 404、未知错误仍映射为 500。
  - 本轮保留兜底 500 fallback，因此不更新该函数 broad-exception baseline。
- 第二刀：`test_115`
  - 在 `run_handlers` 中抽一个只负责 cookie 解析/fallback 的 helper。
  - 修掉 cloud115 probe 调用链的签名失配。
  - 补齐 direct handler test、delegation test，以及真实 probe 调用链的回归测试。

优点：
- 每刀都足够窄，失败时容易回滚。
- 符合同文件共享写集的串行约束。
- 两刀都能实打实推动“职责混杂 + 边界不清 + broad except”治理。

缺点：
- `test_115` 会触及 `services/cloud115/usecases.py`，不再是只改一个文件。

### 方案 B：极限本地化修补

- `run_plan_once` 在 handler 里靠 `ValueError("plan not found: ...")` 文案判断 404。
- `test_115` 只抽 cookie helper，不修下游签名失配。

优点：
- 写集最小。

缺点：
- 一个耦合异常文案，一个放着运行时雷不拆，属于短期补丁，不是干净治理。

### 方案 C：统一抽 service / adapter

- 为 `run_plan_once`、`test_115` 都新增独立 service/helper 模块。

优点：
- 结构最整齐。

缺点：
- 明显超出窄刀治理范围，会把同文件热点清理做成重构项目。

## 选型

采用方案 A。

原因：用户明确要求“两刀都做”，但两个点共享 `run_handlers.py` 写集，不适合并行实现。方案 A 允许我们在一份联合 spec/plan 下串行推进：先清 `run_plan_once` 的异常边界，再清 `test_115` 的输入/探测边界，既能保持节奏一致，也不会把战线拉长。

## 设计

### 1. `run_plan_once`：先收 transport 异常语义

`run_plan_once` 当前主要问题不是职责太多，而是异常边界太糊。

设计要求：

- `crawler.runtime` 提供显式的“计划不存在”语义异常，避免 handler 靠异常文案猜测业务含义。
- `run_handlers.run_plan_once` 只做边界映射：
  - `HTTPException` 直接透传
  - 计划不存在 -> 404
  - 其他未知异常 -> 500（保留当前 fallback 500 detail 语义）
- 函数内部对 runtime 的导入应避免和 handler 同名遮蔽，提升可读性。
- 本轮明确不移除 `run_plan_once` 的 broad-exception baseline；目标是先把“计划不存在”和“未知错误”分开，而不是在这一刀里同时重写所有 500 fallback 语义。

### 2. `test_115`：再收输入解析与 probe 编排边界

`test_115` 当前的问题是“输入解析 + env fallback + usecase 调用”糊在一起，而且 cloud115 probe 链路存在签名失配风险。

设计要求：

- 在 `run_handlers.py` 中抽私有 helper，例如 `_resolve_test_115_cookie(...)`，只负责：
  - 显式 `cookie` 清洗
  - `CLOUD115_COOKIE` fallback
  - 空值归一化
- `test_115` 主函数只保留：
  - 解析输入
  - 缺参返回 `MISSING_COOKIE`
  - 调 probe
  - 返回 probe 结果
- 修掉 `services.cloud115.usecases` 里的 probe 调用签名失配，避免运行时 `TypeError`。
- cloud115 probe 接口必须接收“已解析 cookie”作为唯一输入；一旦进入这条链路，内部不再重复读取环境变量或 settings。
- 这一刀不要求统一 crawler 的 envelope 语义，只要求边界清晰、调用稳定。

### 3. 执行顺序

串行顺序固定为：

1. `run_plan_once`
2. `test_115`

原因：

- `run_plan_once` 仍挂在 broad-exception baseline 里，先处理能先减少显性技术债。
- `test_115` 涉及跨模块签名修复，放第二刀更适合在已有测试和评审节奏下推进。

## 测试设计

### 1. `run_plan_once`

至少覆盖：

- 成功执行一次计划
- 计划不存在时返回 404/对应错误语义
- 未知异常仍走 500 映射
- `CrawlerAdminUsecase.run_plan_once()` delegation 锁定

### 2. `test_115`

至少覆盖：

- 显式 `cookie` 优先于环境变量
- 环境变量 fallback
- 缺参返回 `MISSING_COOKIE`
- probe 结果原样透传
- `CrawlerAdminUsecase.test_115()` delegation 锁定
- `Cloud115Usecase.test_cookie(cookie=...)` 或等价真实调用链的 service-level regression test，直接锁住当前签名失配风险不再回归

## 影响范围

### 预计修改文件

- `services/crawler/run_handlers.py`
- `services/crawler/usecases.py`（默认不动）
- `crawler/runtime.py`
- `services/cloud115/usecases.py`
- `tests/unit/test_crawler_run_handlers_run_plan_once.py`（新增）
- `tests/unit/test_crawler_run_handlers_115.py`（新增）
- `tests/unit/test_crawler_admin_handlers_pr10.py`

### 不应修改

- `crawler/scheduler/cron.py`
- 其他 crawler handler
- 路由层和前端代码

## 验收标准

1. `run_plan_once` 不再把“计划不存在”和“未知错误”混成同一类 500。
2. `test_115` 的 cookie 解析/fallback 与 probe 编排边界明确分开。
3. cloud115 probe 链路不再存在当前这条显式签名失配风险，且有 service-level regression test 锁定。
4. `run_plan_once` 本轮 baseline 口径明确：保留 broad-exception baseline，不在本 spec 对它做删基线动作。
5. 两刀都补齐 direct handler test + delegation test。
6. 所有变更按共享写集串行实现，不出现同文件并行写冲突。

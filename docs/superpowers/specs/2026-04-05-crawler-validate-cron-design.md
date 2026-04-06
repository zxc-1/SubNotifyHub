# Crawler Validate Cron Refactor Design

## 背景

`services/crawler/run_handlers.py::validate_cron` 当前只有 19 行，但同时承担了 4 类责任：

1. 解析并校验 cron 表达式。
2. 推导未来 5 次运行时间。
3. 决定预览失败时是否吞掉异常并返回空列表。
4. 组装 handler 层的 `resp_ok` / `resp_err` 响应。

这种“小而粘”的函数不会靠文件变大才显形，问题在于规则计算、异常边界和 HTTP 适配揉在一起。后续任何人想改“预览数量”“异常策略”“校验行为”，都只能继续在 handler 里堆分支和 broad catch。

## 目标

1. 把 `validate_cron` 收成“边界层 handler + 纯规则 helper”的结构。
2. 去掉当前 handler 内的裸 `except Exception`，只保留显式、可解释的容错边界。
3. 为 cron 校验失败、预览成功、预览异常降级 3 条主路径补齐单元测试。
4. 保持 `CrawlerAdminUsecase.validate_cron()` 的对外契约不变，避免影响路由和前端。

## 非目标

- 不修改 `crawler.scheduler.cron` 的解析语义。
- 不调整接口返回格式，仍返回 `INVALID_CRON` 和 `next_runs`。
- 不顺手治理 `run_once`、`test_115`、`test_cd2` 等其他 handler。
- 不把 cron 预览抽成独立 service 文件，这一刀只做最小边界收口。

## 备选方案

### 方案 A：在 `run_handlers.py` 内做局部拆分（推荐）

- 把校验和预览拆成 2 到 3 个私有 helper。
- `validate_cron` 只负责：调用 helper、把领域结果映射成 `resp_ok` / `resp_err`。
- 预览失败时仅捕获 `ValueError`，按当前语义降级为空列表。

优点：
- 改动范围最小，能跟现有 `cleanup`、`test_cd2` 这类“先在 handler 内收 helper”的节奏保持一致。
- 能直接消掉 baseline 里的一个 broad exception。
- 单测容易落，不需要额外引入新模块。

缺点：
- helper 仍留在 `run_handlers.py`，不是彻底的模块级拆分。

### 方案 B：新增 `cron_preview_service.py`

- 把 cron 校验与预览统一挪到新文件。
- `run_handlers` 只保留入参、响应和 handler 适配。

优点：
- 责任边界最清晰。

缺点：
- 对当前 19 行热点来说拆分成本偏高。
- 需要新增更多 glue code 和测试装配，容易把一刀窄改做成多文件扩散。

### 方案 C：只补测试，不改结构

- 保持函数原样，只为现状补测试。

优点：
- 变更最少。

缺点：
- “职责混杂 + broad except” 两个治理目标都没真正推进。
- 只是在给现状加护栏，不是在减债。

## 选型

采用方案 A。

原因：这刀的核心价值不是“把 cron 做成新子系统”，而是把一个边界层热点从混杂状态收成可测试、可解释的局部结构。方案 A 可以在不扩大战线的前提下，同时解决职责混杂和 broad except 问题，性价比最高。

## 设计

### 1. Handler 责任边界

`validate_cron` 只保留 3 个动作：

1. 调用“校验 helper”判断表达式是否合法。
2. 调用“预览 helper”获取未来运行时间列表。
3. 把结果映射为 `resp_err("INVALID_CRON", ...)` 或 `resp_ok({"next_runs": ...})`。

handler 不再自己持有时间推进循环和异常吞掉逻辑。

### 2. 纯 helper 拆分

在 `services/crawler/run_handlers.py` 内新增私有 helper，职责建议如下：

- `_validate_cron_expr_message(expr)`：
  - 输入 cron 表达式。
  - 返回 `None` 表示合法，返回错误消息表示非法。
  - 仅包装 `crawler.scheduler.cron.validate_cron_expr`，不接触 HTTP 响应。

- `_preview_next_runs(expr, *, count=5, now_fn=datetime.now)`：
  - 从当前时间（去掉秒和微秒）开始，推导未来 `count` 次运行时间。
  - 返回 ISO 字符串列表。
  - 内部只捕获“预览阶段允许降级”的显式异常，默认用 `ValueError`。

这样以后如果要改预览数量、注入固定时间、单独测试循环行为，都可以只动 helper。

### 3. 异常边界

当前 `except Exception` 的真实语义是“cron 已经校验通过，但预览过程中如果出错，不影响接口返回，只给空列表”。这类边界不应该用 broad except 糊过去。

本次设计要求：

- 预览阶段只捕获 `ValueError`。
- 被捕获时返回空 `next_runs`，保持当前接口兼容。
- 如果出现不属于预期规则错误的异常，让它直接冒泡，这样测试能尽快暴露真正的代码问题，而不是被错误地吞成“空预览”。

## 测试设计

### 1. Handler 单测

新增 `tests/unit/test_crawler_run_handlers_validate_cron.py`，至少覆盖：

1. 非法 cron：返回 `resp_err("INVALID_CRON", ...)`。
2. 合法 cron 且可正常预览：返回 5 个 ISO 时间。
3. 合法 cron 但预览 helper 抛 `ValueError`：返回空 `next_runs`。

测试应尽量复用现有 `run_handlers` 风格，优先 monkeypatch helper，而不是直接 mock 大块实现。

### 2. Usecase delegation 单测

在 `tests/unit/test_crawler_admin_handlers_pr10.py` 新增一条 `validate_cron` delegation 测试，确保：

- `CrawlerAdminUsecase.validate_cron()` 继续委托给 `services.crawler.run_handlers.validate_cron`。
- `expr` 和 `resp_ok` / `resp_err` 等依赖按当前模式透传。

### 3. Guardrail 同步

如果 `run_handlers.validate_cron` 不再含 broad except，则同步更新：

- `tools/baselines/broad_exception_paths.txt`
- `tests/contract/test_no_broad_exception_outside_boundaries.py` 的扫描契约验证只需通过，不需要改逻辑

## 影响范围

### 修改文件

- `services/crawler/run_handlers.py`
- `tests/unit/test_crawler_run_handlers_validate_cron.py`（新增）
- `tests/unit/test_crawler_admin_handlers_pr10.py`
- `tools/baselines/broad_exception_paths.txt`（仅当 broad except 被消掉时）

### 不应修改

- `crawler/scheduler/cron.py`
- `services/crawler/usecases.py` 的现有 public API 结构
- 路由层和前端调用代码

## 验收标准

1. `validate_cron` 自身只保留边界层编排，不再直接写时间推进循环。
2. `run_handlers.validate_cron` 不再包含裸 `except Exception`。
3. 新增 handler 单测覆盖非法表达式、成功预览、预览降级 3 条路径。
4. `CrawlerAdminUsecase.validate_cron()` delegation 行为被测试锁定。
5. 若 baseline 被更新，则 broad-exception contract fresh 通过。

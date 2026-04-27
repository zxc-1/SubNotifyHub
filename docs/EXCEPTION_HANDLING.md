# 异常处理指南

本文档描述项目中统一的异常处理机制，包括异常类别、处理工具、恢复策略和最佳实践。

## 目录

- [运行时可靠性口径（Wave 2）](#运行时可靠性口径wave-2)
- [策略矩阵（0413 治理补记）](#策略矩阵0413-治理补记)
- [异常类别](#异常类别)
- [处理工具](#处理工具)
- [恢复策略](#恢复策略)
- [专用处理器](#专用处理器)
- [异常指标](#异常指标)
- [最佳实践](#最佳实践)
- [迁移指南](#迁移指南)

## 运行时可靠性口径（Wave 2）

`2026-04-23` 起，运行时异常治理不再只靠文档描述，统一以 `tools/runtime_policy_targets.py` 作为 machine-readable truth source。它负责声明异常三分法、处理语义、owner taxonomy 和 integration lane 路由；文档负责解释“为什么这么分”，但不替代代码里的 registry。

另外，`core/exceptions/policy.py` 现在承担“异常 error_code -> runtime policy 明细”的代码级 registry façade：它复用上面的全局矩阵，同时把当前 live HTTP / DB boundary 已经使用的 `error_code` 收口成可查询的 registry row，供 contract、日志字段对齐和后续 API envelope 复用。别再到处手抄 `error_class / handling_semantics / failure_stage` 了，那玩意儿抄着抄着就飘。

`2026-04-25` 这轮收尾后，registry 不再只覆盖 HTTP / DB boundary 和 taxonomy 行，以下 5 条关键链路的真实失败出口也已经接入统一 runtime policy 真相源：

- `cfg.plugin.required_failed`
  必需 plugin import / router include / bootstrap fail-fast 出口
- `share.entry.runtime_failed`
  TG 分享入口公开链路里的未捕获运行时失败
- `crawler.job.runtime_failed`
  crawler `run_once` 主循环里 job 执行失败并进入 retry/backoff
- `worker.notify.delivery_failed`
  notifier worker 最终 deadletter / max retry exceeded 出口
- `forward.bridge.subscribe_task_failed`
  forward bridge 订阅后台任务调度失败的 HTTP 回执边界

一句话记住：现在这些链路的真实出口已经会直接消费 `core/exceptions/policy.py`，不再只是 contract 里写个名字、生产里继续打裸 `error=str(e)`。

### 异常三分法与三档策略

这轮治理把“这是什么锅”和“这锅怎么处理”拆成两层：

- `error_class` 回答锅的类型：
  - `预期降级异常`：外部能力缺失、非关键 enrich 失败、已知 fallback 明确存在。
  - `兼容层兜底异常`：旧 payload、第三方脏数据、兼容适配层兜底。
  - `真故障异常`：启动失败、配置写入失败、状态持久化失败、认证授权失败。
- `handling_semantics` 回答处理方式：
  - `fail-fast`
  - `degrade-with-log`
  - `best-effort`

默认关系如下：

| `error_class` | 默认 `handling_semantics` | 说明 |
| --- | --- | --- |
| `预期降级异常` | `degrade-with-log` | 允许继续服务，但必须带结构化日志并显式记录 fallback。 |
| `兼容层兜底异常` | `best-effort` 或受控 `degrade-with-log` | 只能停留在 adapter / boundary 层，不能扩散回核心 orchestrator。 |
| `真故障异常` | `fail-fast` | 必须显式失败，不能吞掉、伪装成功或只打个日志装无事发生。 |

别整混了：三分法是“锅的归因”，三档策略是“锅的处理动作”，这俩不是一回事。

### 运行时分类与 fail-fast boundary

当前 registry 固定支持以下高层 `error_category`：

- `validation`
- `network`
- `database`
- `configuration`
- `http_api`
- `integration`
- `state`

以下 boundary 默认必须 `fail-fast`，不允许偷渡成 `best-effort`：

- `bootstrap`
- `configuration_write`
- `authentication`
- `http_api`
- `db_write`
- `plugin_bootstrap`

一句人话：启动、配置保存、鉴权、HTTP / DB 关键出口、required plugin 装配，这些地方炸了就得认，别拿“体验友好”当借口硬续命。

### broad catch taxonomy 与 path baseline 的边界

`ALLOWED_BROAD_CATCH_BOUNDARIES` 现在只表达“哪些高层 boundary 类型可以保留最后一道宽泛兜底”：

- `transport`
- `safe_context`
- `http_catch_all`

它只是 taxonomy，不是路径 allowlist，更不是免死金牌。path-level 的唯一裁决仍然在：

- `tools/baselines/broad_exception_paths.txt`
- `tests/contract/test_no_broad_exception_outside_boundaries.py`

所以别犯虎，把“这个边界类型允许 broad catch”理解成“这个目录里随便写 `except Exception` 都行”。前者是治理分类，后者是直接摆烂。

### 真 integration lane 归属

Wave 2 先把 5 条真实 integration 链路按 lane 分层：

| integration group | lane | 说明 |
| --- | --- | --- |
| `share-entry` | `pr_gate_smoke` | TG 分享入口的 targeted smoke，先卡住 public entry。 |
| `notifier-worker` | `pr_gate_smoke` | worker retry / requeue / deadletter 的 targeted smoke。 |
| `crawler-main-loop` | `main_full` | 主循环真实编排链，先不混进 PR gate。 |
| `plugin-bootstrap` | `main_full` | app / plugin registry 运行时组装链。 |
| `forward-bridge` | `main_full` | router / pending state / subscription boundary 链路。 |

`emit-integration-targets <lane>` CLI 负责从 registry 输出显式测试文件列表，供 CI 消费。`nightly_full` 作为全量 lane，会汇总这 5 组真实 integration target。

### 真 integration 的 owner taxonomy

真实 integration 至少要跨 2 个 owner group，不允许只在一个模块里自娱自乐。当前 owner taxonomy 固定为：

- `entry / router`
- `workflow / orchestrator`
- `domain policy`
- `adapter / infrastructure`
- `state / persistence`

判断标准也别玄学化：如果测试从 public entry 启动，真实经过不同 owner group 的协作，并且没有 monkeypatch 私有 orchestrator helper，这才算真 integration。能 fake 外部 I/O port，不能 fake 内部流程骨头。

## 策略矩阵（0413 治理补记）

`2026-04-13` 这轮治理不再接受“看心情 broad catch”。关键链路统一落到三档策略：

- `fail-fast`：关键对象初始化、关键配置保存、认证与权限判定失败时，必须显式失败，不能假装继续跑。
- `degrade-with-log`：允许降级，但必须带结构化日志，并且调用方能明确知道当前走了降级路径。
- `best-effort`：纯辅助能力可以在记录日志后跳过，但不能吞掉结构性错误继续冒充成功。

| 场景 | 默认策略 | 约束 |
| --- | --- | --- |
| 启动链路 | `fail-fast` | `bootstrap/*` 中关键对象装配、凭据初始化、依赖 wiring 失败时必须终止启动。 |
| 配置保存 | `fail-fast` | 配置写入、严格 reload、运行时应用校验失败时必须回滚并显式报错。 |
| 认证 | `fail-fast` | 默认密码、权限校验、管理员身份判定失败不能静默放过。 |
| 缓存 | `degrade-with-log` | cache miss、短期回源失败可以降级，但必须记录可检索日志并保留失败上下文。 |
| UI 辅助 | `best-effort` | 状态探测、只读展示、提示性信息允许跳过，但不能伪造“成功”。 |
| parser 纯辅助路径 | `degrade-with-log` | 文本清洗、轻量模式探测可降级；结构性解析错误不得吞掉后继续装没事。 |
| runtime/settings | `fail-fast/degrade-with-log/best-effort` | settings snapshot load=fail-fast；runtime hot apply=degrade-with-log；rollback reload=best-effort。 |
| TG 入口消息分发 | `degrade-with-log / best-effort / fail-fast 分档` | 用户拒绝、helper live import、UI 回刷、payload dispatch 要分档处理，不能一锅端吞掉。 |
| URL 解析入口 | `degrade-with-log` | telegra/share parser helper 失败可以降级，但必须记录可归因日志并保留 parser 结构性错误边界。 |
| 分享链接解析兼容 | `degrade-with-log` | 兼容提取码、URL 规范化、页面分享解析失败可以回退，但不得静默伪造解析成功。 |
| Share resolver pre-resolve | `degrade-with-log / fail-fast 分档` | cache miss、外部查询失败可以降级；实现 bug、结构性输入破坏不得被缓存路径宽泛吞掉。 |
| TG 分享回调 | `best-effort / degrade-with-log / fail-fast 分档` | UI ack/cleanup 是 best-effort，外部扫描/TMDB 详情是 degrade-with-log，提交主链和后台任务失败必须显式失败。 |
| Dashboard 聚合 | `best-effort / degrade-with-log 分档` | 单项展示数据坏了可以跳过，外部数据源失败必须标记 partial/degraded_components。 |
| Dashboard health | `degrade-with-log` | 探活失败返回可解释状态，后台状态写入/调度失败走 owner/reason/degraded context。 |
| SQLite adapter | `fail-fast / best-effort / cleanup-rethrow 分档` | 能力缺失必须抛 SQLiteUnavailable；WAL/regexp/row 兼容是 best-effort；transaction rollback/connection close 后必须 re-raise。 |

策略快照（供 contract 锁定）：

```text
启动链路=fail-fast
配置保存=fail-fast
认证=fail-fast
缓存=degrade-with-log
UI 辅助=best-effort
parser 纯辅助路径=degrade-with-log
runtime/settings=fail-fast/degrade-with-log/best-effort
settings snapshot load=fail-fast
runtime hot apply=degrade-with-log
rollback reload=best-effort
TG 入口消息分发=degrade-with-log / best-effort / fail-fast 分档
URL 解析入口=degrade-with-log
分享链接解析兼容=degrade-with-log
Share resolver pre-resolve=degrade-with-log / fail-fast 分档
TG 分享回调=best-effort / degrade-with-log / fail-fast 分档
Dashboard 聚合=best-effort / degrade-with-log 分档
Dashboard health=degrade-with-log
SQLite adapter=fail-fast / best-effort / cleanup-rethrow 分档
```

### 裸 `except Exception` 边界

以下关键路径不允许新增裸 `except Exception`，必须先按上面的策略矩阵说明为什么还能成立：

- `bootstrap/`：关键启动链路默认只接受 `fail-fast`，不能用最后一道宽泛兜底把启动失败吃掉。
- `admin/routes_config.py`：配置保存与配置探测要明确区分 `fail-fast`、`degrade-with-log` 和 `best-effort`，禁止再新增无差别裸 catch。
- `tg_bot/common/parser_share.py`：parser 纯辅助路径最多允许 `degrade-with-log`，不允许新增吞结构性错误的裸 `except Exception`。
- `plan-r4a-runtime-settings-exception-policy`：`services/runtime/usecases.py` 与 `services/settings/usecases.py` 由 R4A 串行分档；runtime/settings=fail-fast/degrade-with-log/best-effort，其中 settings snapshot load=fail-fast、runtime hot apply=degrade-with-log、rollback reload=best-effort；回写 baseline / contract / docs 时必须串行执行，不得扩边到 `admin/routes_config.py` 或 `services/admin_config/*`。
- `plan-r4b-tg-entry-exception-policy`：`tg_bot/app/dispatch_message.py`、`tg_bot/app/parse_urls.py`、`tg_bot/common/parser_share.py` 由 R4B 串行分档；Task 1 已锁定 dispatch_message.py 与 parse_urls.py 原始 broad-exception baseline gap，Task 3 已将 parse_urls.py 纳入 broad-exception baseline 扫描面；回写 baseline / contract / docs 时必须串行执行。
- `plan-r4c-share-resolver-callback-exception-policy`：`application/usecases/share_resolver/pre_resolve.py` 与 `tg_bot/features/share/callbacks.py` 由 R4C 串行分档；pre_resolve.py 已完成 R3 owner contract 并保留原 baseline 扫描面，Task 1 已锁定 callbacks.py 原始 broad-exception baseline gap，并将 callbacks.py 纳入 broad-exception baseline 扫描面；回写 baseline / contract / docs 时必须串行执行。
- `plan-r4d-dashboard-sqlite-exception-policy`：`services/dashboard/usecases.py`、`core/services/dashboard_health.py` 与 `crawler/db/sqlite.py` 由 R4D 串行分档；dashboard_health.py 已完成 R3 owner contract，Task 1 已锁定 dashboard_health.py 与 crawler/db/sqlite.py 原始 broad-exception baseline gap，并将 dashboard_health.py 与 crawler/db/sqlite.py 纳入 broad-exception baseline 扫描面；回写 baseline / contract / docs 时必须串行执行。

## 异常类别

所有应用异常继承自 `AppException` 基类，位于 `core/exceptions.py`：

```python
from core.exceptions import (
    AppException,       # 基类
    NetworkError,       # 网络相关错误
    DatabaseError,      # 数据库相关错误
    ValidationError,    # 数据验证错误
    ConfigurationError, # 配置错误
    ExternalServiceError, # 外部服务错误
)
```

### 异常映射

第三方异常会自动映射到内部异常类别：

```python
from core.exception_mapping import map_exception

try:
    # 可能抛出 httpx.TimeoutException
    response = await client.get(url)
except Exception as e:
    app_exc = map_exception(e)  # 返回 NetworkError
```

## 处理工具

### @safe_call 装饰器

用于包装函数，自动捕获和处理异常：

```python
from core.safe_call import safe_call

# 基本用法
@safe_call(default=None)
def fetch_data():
    return risky_operation()

# 指定捕获的异常类型
@safe_call(catch=(ValueError, KeyError), default={})
def parse_config(data):
    return json.loads(data)

# 自定义错误回调
def on_error(exc):
    send_alert(str(exc))

@safe_call(on_error=on_error, default=[])
async def fetch_items():
    return await api.get_items()
```

**参数说明：**
- `catch`: 要捕获的异常类型元组，默认 `(Exception,)`
- `default`: 异常时的返回值
- `on_error`: 异常时的回调函数
- `log_level`: 日志级别，默认 `"error"`
- `include_traceback`: 是否包含堆栈跟踪，默认 `True`

### safe_context 上下文管理器

用于包装代码块：

```python
from core.safe_context import safe_context, async_safe_context

# 同步用法
result = []
with safe_context(catch=(ValueError,), context_name="parse_items"):
    result = parse_items(data)

# 异步用法
async with async_safe_context(catch=(httpx.HTTPError,), context_name="fetch"):
    data = await client.get(url)
```

## 恢复策略

### 重试策略

```python
from core.recovery import RetryStrategy, with_retry

# 使用装饰器
@with_retry(max_retries=3, backoff_base=1.0)
async def fetch_with_retry():
    return await unreliable_api()

# 手动使用
strategy = RetryStrategy(max_retries=3, backoff_base=1.0, backoff_max=30.0)
delay = strategy.get_delay(attempt=2)  # 计算第 2 次重试的延迟
```

### 熔断器

```python
from core.recovery import CircuitBreaker

breaker = CircuitBreaker(failure_threshold=5, recovery_timeout=30.0)

async def call_external_service():
    if not breaker.can_execute():
        raise ExternalServiceError("Circuit breaker is open")
    
    try:
        result = await external_api()
        breaker.record_success()
        return result
    except Exception as e:
        breaker.record_failure()
        raise
```

## 专用处理器

### 数据库异常处理

```python
from core.db_exception_handler import (
    handle_db_exception,
    should_retry_db_error,
    with_db_retry,
)

# 检查是否应该重试
if should_retry_db_error(exc):
    # 连接错误，可以重试
    pass

# 使用装饰器自动重试
@with_db_retry(max_retries=3)
def execute_query(conn, sql):
    return conn.execute(sql)
```

### HTTP 异常处理

```python
from core.http_exception_handler import (
    handle_http_exception,
    should_retry_http_error,
    with_http_retry,
)

# 检查是否应该重试
if should_retry_http_error(exc):
    # 超时或 5xx 错误，可以重试
    pass

# 使用装饰器自动重试
@with_http_retry(max_retries=3)
async def fetch_api_data(client, url):
    return await client.get(url)
```

## 异常指标

### 记录异常

```python
from core.exception_metrics import record_exception

try:
    risky_operation()
except Exception as e:
    record_exception(category="network", module=__name__)
    raise
```

### 查询指标

```python
from core.exception_metrics import get_exception_counts, get_exception_summary

# 获取计数
counts = get_exception_counts()
# 返回: {"network": {"module.name": 5}, "database": {"other.module": 2}}

# 获取摘要
summary = get_exception_summary()
# 返回包含阈值检查的详细信息
```

### API 端点

- `GET /api/metrics/exceptions` - 获取异常摘要
- `GET /api/metrics/exceptions/counts` - 获取详细计数

## 最佳实践

### 1. 捕获具体异常

```python
# ❌ 不推荐
try:
    data = fetch_data()
except Exception:
    pass

# ✅ 推荐
try:
    data = fetch_data()
except (httpx.TimeoutException, httpx.ConnectError) as e:
    logger.warning("Network error", error=str(e))
    data = default_data
```

### 2. 保留异常上下文

```python
# ❌ 不推荐
except ValueError:
    raise RuntimeError("Failed")

# ✅ 推荐
except ValueError as e:
    raise RuntimeError("Failed to parse") from e
```

### 3. 使用结构化日志

```python
# ❌ 不推荐
logger.error(f"Error: {e}")

# ✅ 推荐
logger.error("Operation failed", error=str(e), context={"id": item_id})
```

### 4. 区分可恢复和不可恢复错误

```python
# 可恢复：网络超时、临时服务不可用
# 不可恢复：配置错误、数据完整性错误

if should_retry_http_error(exc):
    # 重试
    pass
else:
    # 记录并传播
    raise
```

## 迁移指南

### 从 `except Exception: pass` 迁移

```python
# 旧代码
try:
    result = risky_operation()
except Exception:
    pass

# 新代码 - 方式 1：使用 safe_call
@safe_call(catch=(SpecificError,), default=None)
def safe_operation():
    return risky_operation()

# 新代码 - 方式 2：使用 safe_context
with safe_context(catch=(SpecificError,), context_name="operation"):
    result = risky_operation()
```

### 从 `except Exception: logger.exception` 迁移

```python
# 旧代码
try:
    result = risky_operation()
except Exception:
    logger.exception("Failed")
    result = None

# 新代码
@safe_call(
    catch=(SpecificError,),
    default=None,
    log_level="error",
    include_traceback=True
)
def safe_operation():
    return risky_operation()
```

### 扫描工具

使用扫描工具查找需要迁移的代码：

```bash
PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions
```

只检查当前改动文件时，推荐使用：

```bash
PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions --changed-only --brief
```

如果出现 `git status` 大面积 `??`、`git ls-files` 明显异常、或者 linked worktree 元数据错位等`Git 基线异常`，就不要迷信 `--changed-only` 了。这时应该切到显式路径模式，并优先覆盖 strict hotspot：

```bash
PYTHONPATH=. .venv/bin/python -m tools.scan_swallowed_exceptions --brief --paths \
  tg_bot/features/cloud115 \
  douban_hotlist \
  application/usecases/share_resolver \
  integrations/share115 \
  notifier \
  services/tgbot \
  crawler \
  admin
```

经验规则：

- `--changed-only` 适合 Git 基线正常、只想阻止新增静默异常的日常提交。
- 遇到 Git 基线异常时，必须把 strict hotspot 与显式 `--paths` 扫描当主门禁，别让“假 diff”把真实问题藏起来。

如果本地已启用 `pre-commit`，提交前会自动对当前暂存的 Python 文件执行一遍
`tools.scan_swallowed_exceptions --paths <staged python files> --brief`，
专门阻止新增的 `except Exception: pass` / `except: pass` 一类静默异常模式。

### 本地环境异常与 repo-local fallback

- `.venv` 缺失属于 `本地环境异常`；这里只能显式失败并提示先执行 bootstrap，不允许临时降级到任意系统 Python。
- 如果 `.venv` 已存在但某个 hook 二进制暂时不可用，可以继续使用 `PYTHONPATH=. .venv/bin/python -m ...` 临时直调对应护栏命令排查。
- 这种 `python -m` 直调只算 fallback，不得扩散成新的长期入口；现行 repo-local 入口仍以 `.venv/bin/...` 和 `.venv/bin/pre-commit ...` 为准。

输出示例：
```
=== 静默异常扫描报告 ===
扫描时间: 2024-01-15 10:30:00

[HIGH] core/cache.py:45
  except Exception:
      pass

[MEDIUM] integrations/api.py:123
  except Exception:
      logger.exception("API call failed")
```

### 团队规则（PR-0 起生效）

- 只有边界层允许使用 `except Exception` 作为最后一道兜底。
- 边界层限定为：`admin`、`api`、`tg_bot` 入口层、`notifier` worker、`bootstrap`。
- `domain`、orchestrator、query helper、纯计算模块必须捕获明确异常类型，不允许用宽泛兜底掩盖真实失败原因。
- 对历史代码先做“可见化 + 基线治理”，新增代码不允许继续扩散静默异常模式。

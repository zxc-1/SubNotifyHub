# 异常处理指南

本文档描述项目中统一的异常处理机制，包括异常类别、处理工具、恢复策略和最佳实践。

## 目录

- [策略矩阵（0413 治理补记）](#策略矩阵0413-治理补记)
- [异常类别](#异常类别)
- [处理工具](#处理工具)
- [恢复策略](#恢复策略)
- [专用处理器](#专用处理器)
- [异常指标](#异常指标)
- [最佳实践](#最佳实践)
- [迁移指南](#迁移指南)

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

策略快照（供 contract 锁定）：

```text
启动链路=fail-fast
配置保存=fail-fast
认证=fail-fast
缓存=degrade-with-log
UI 辅助=best-effort
parser 纯辅助路径=degrade-with-log
```

### 裸 `except Exception` 边界

以下关键路径不允许新增裸 `except Exception`，必须先按上面的策略矩阵说明为什么还能成立：

- `bootstrap/`：关键启动链路默认只接受 `fail-fast`，不能用最后一道宽泛兜底把启动失败吃掉。
- `admin/routes_config.py`：配置保存与配置探测要明确区分 `fail-fast`、`degrade-with-log` 和 `best-effort`，禁止再新增无差别裸 catch。
- `tg_bot/common/parser_share.py`：parser 纯辅助路径最多允许 `degrade-with-log`，不允许新增吞结构性错误的裸 `except Exception`。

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

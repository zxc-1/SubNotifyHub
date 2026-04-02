# Deprecated Shim 迁移对照（2026-03-31）

## 1. 这份对照表是干什么的

- 这不是“马上删 shim”的公告。
- 这份文档只做一件事：
  - 把 `CD-004 / CD-005 / CD-006` 这批 deprecated shim 的旧入口、canonical 目标和当前仓内真实消费状态写成明牌。
- 当前结论已经很明确：
  - 仓库内 `runtime / tools / scripts` 对这些旧入口的真实导入基本已清空
  - 剩余真实导入只存在于专门验证 shim 的 contract 测试
  - 迁移重点已经从“内部断旧路”转向“给仓库外调用方一张清楚的迁移说明”

## 2. 当前真实消费状态

基于 `tools.audit_deprecated_shim_surface --json` 的 2026-03-31 结果：

- `settings._legacy_all`
  - 仓库内真实导入：仅 tests `1` 处
  - `runtime / tools / scripts`：`0`
- `core.logging_setup / core.bizlogger_adapter / core.env_store`
  - 仓库内真实导入：`0`
- `notifier.config / notifier.models / notifier.services / notifier.security`
  - 仓库内真实导入：仅 tests `5` 处
  - `runtime / tools / scripts`：`0`

换句话说，仓内主干已经基本不吃这批旧入口了，外部脚本和下游调用方才是后续迁移说明的重点。

补充：同日对本机工作区做了两轮额外盘点：

- `/Users/dala/Desktop/项目`（排除当前仓库与本地备份）中的代码 / 脚本 / 配置文件未发现这批 shim 命中
- `/Users/dala/Desktop`（排除当前仓库与本地备份）中的代码 / 脚本 / 配置文件未发现这批 shim 命中

这说明当前至少在本机桌面工作区里，没看到明显的仓外消费痕迹；但部署机目录、私有仓、别的机器仍要继续确认。

## 3. 迁移对照表

| 兼容债 ID | 旧入口 | 旧写法示例 | canonical 目标 | 建议替换 |
| --- | --- | --- | --- | --- |
| `CD-004` | `settings._legacy_all` | `from settings._legacy_all import Settings` | `settings.all` + `settings.runtime` | 类型 /视图类从 `settings.all` 拿；运行时函数从 `settings.runtime` 拿 |
| `CD-005` | `core.logging_setup` | `from core.logging_setup import init_logging` | `core.logging` 或 `core.logging.logging_setup` | `from core.logging import init_logging`；若必须模块导入则用 `import core.logging.logging_setup` |
| `CD-005` | `core.bizlogger_adapter` | `from core.bizlogger_adapter import get_biz_logger_adapter` | `core.logging` 或 `core.logging.bizlogger_adapter` | `from core.logging import get_biz_logger_adapter`；若必须模块导入则用 `import core.logging.bizlogger_adapter` |
| `CD-005` | `core.env_store` | `from core.env_store import update_env_file` | `core.storage` 或 `core.storage.env_store` | `from core.storage import update_env_file`；若必须模块导入则用 `import core.storage.env_store` |
| `CD-006` | `notifier.config` | `from notifier.config import Settings, get_settings` | `settings.all` + `settings.runtime` | `Settings` 从 `settings.all` 导入；`get_settings / reload_settings / set_settings` 从 `settings.runtime` 导入 |
| `CD-006` | `notifier.models` | `from notifier.models import NotificationContent` | `domain.models` | 直接改成 `from domain.models import ...` |
| `CD-006` | `notifier.services` | `from notifier.services import process_emby_item` | `notifier.service.process` | 直接改成 `from notifier.service.process import process_emby_item` |
| `CD-006` | `notifier.security` | `from notifier.security import hash_password` | `core.admin_auth` | 直接改成 `from core.admin_auth import ...` |

## 4. 常见迁移场景

### 场景 A：旧的 `from ... import ...`

```python
# 旧
from core.env_store import update_env_file
from notifier.models import NotificationContent

# 新
from core.storage import update_env_file
from domain.models import NotificationContent
```

### 场景 B：旧的整模块导入

```python
# 旧
import core.logging_setup
import core.bizlogger_adapter

# 新
import core.logging.logging_setup
import core.logging.bizlogger_adapter
```

### 场景 C：`settings._legacy_all` 混合导入

```python
# 旧
from settings._legacy_all import Settings, get_settings, reload_settings

# 新
from settings.all import Settings
from settings.runtime import get_settings, reload_settings
```

### 场景 D：动态导入

```python
# 旧
import importlib
module = importlib.import_module("notifier.config")

# 新
settings_runtime = importlib.import_module("settings.runtime")
```

当前仓内 contract guardrail 已经会抓这种“直写字符串”的动态旧导入，所以外部脚本最好也别再继续沿用这套写法。

## 5. 当前保留策略

- 这些 shim 现在仍保留，不是这轮就硬删。
- 当前策略是：
  - 旧入口继续保留
  - 会发出 `DeprecationWarning`
  - 会记录 `deprecated_shim_import_hit`
  - 内部主干禁止重新回流

## 6. 后续删除门槛

- `2026-03-31` 起，仓内 retire gate 已由 [tests/contract/test_deprecated_shim_retire_gate.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_deprecated_shim_retire_gate.py) 自动化：
  - 它直接消费 [tools/audit_deprecated_shim_surface.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tools/audit_deprecated_shim_surface.py) 的 `collect_surface(...)`
  - 锁定 `runtime / tools / scripts` 的 `actual_imports` 必须继续为 `0`
  - 锁定 tests 侧只允许 [tests/contract/test_notifier_shim_boundaries.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_notifier_shim_boundaries.py) 的 `5` 处动态 import 和 [tests/contract/test_settings_legacy_all_boundary.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tests/contract/test_settings_legacy_all_boundary.py) 的 `1` 处动态 import
- 也就是说，后续谁要是在业务主干、工具脚本，甚至别的测试里重新真吃旧 shim，这道 contract 会直接报警，而不是等发布前靠人肉搜索。

只有同时满足下面这些条件，才适合讨论“从 keep 转 remove-later”：

1. 仓库内 `runtime / tools / scripts` 的真实导入持续为 `0`，且 retire gate contract 持续通过
2. `deprecated_shim_import_hit` 连续观察窗口内为 `0`
3. 外部脚本 / 插件 / 下游调用方完成迁移确认
4. 发布说明已经给出明确迁移对照

## 7. 建议怎么用这份表

1. PR 说明里直接链接这份文档。
2. 发布说明里只摘“旧入口 -> 新入口”那张表，不要把一堆治理背景全塞进去。
3. 如果后续真要删 shim，就基于这份表逐项核 retire gate，不要再重新靠搜索脑补。
4. 真要往 `remove-later / remove` 推进时，执行清单直接看 [2026-03-31-deprecated-shim-retire-rollout.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/plans/2026-03-31-deprecated-shim-retire-rollout.md)。

## 8. 三件套怎么配合用

- 迁移对照：
  - 当前这份文档回答“旧入口该改去哪”
- 执行台账：
  - [2026-03-31-deprecated-shim-external-consumer-tracker.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-external-consumer-tracker.md)
  - 回答“谁认领了、现在迁到哪一步、证据怎么写”
- 观测操作：
  - [2026-03-31-deprecated-shim-observability-runbook.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-deprecated-shim-observability-runbook.md)
  - 回答“日志怎么查、命中后怎么回填、什么时候才能预审”
- 沟通模板：
  - [2026-03-31-pr-a-copy-pack.md](/Users/dala/Desktop/项目/0322/SubNotifyHub/docs/superpowers/specs/2026-03-31-pr-a-copy-pack.md)
  - 回答“催认领、催 review、催迁移怎么发”

如果只看这张迁移表，不看 tracker / runbook，最后大概率还是会停在“知道要改，但没人跟”。这仨得一起用。

## 9. 外部仓库 / 脚本盘点命令模板

如果 owner 需要去外部仓库、部署脚本目录或插件目录里搜旧入口，优先直接抄下面这些 `rg`。

如果要一次性扫多个工作区，也可以直接用：

```bash
python -m tools.sweep_external_deprecated_shims \
  /path/to/workspace-a \
  /path/to/workspace-b \
  --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub \
  --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__ \
  --json
```

这条命令会同时给出：

- Python 真实导入命中
- 纯文本提及
- 每个 shim 的汇总计数
- 零命中时的基线结论

如果想直接拿可粘贴进 tracker 的 markdown，而不是自己把 JSON 再翻译一遍，可以改成：

```bash
python -m tools.sweep_external_deprecated_shims \
  /path/to/workspace-a \
  /path/to/workspace-b \
  --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub \
  --exclude-path /Users/dala/Desktop/项目/0322/SubNotifyHub.__local_backup__ \
  --as-of 2026-03-31 \
  --tracker-markdown
```

这条命令会直接吐出：

- `4.3` 首轮盘点记录模板三行
- `5.1` 首周 review 记录模板一行
- 零命中或命中样本对应的下一步动作

### 9.1 `CD-004`：`settings._legacy_all`

```bash
rg -n 'from settings\._legacy_all import|import settings\._legacy_all|importlib\.import_module\("settings\._legacy_all"\)|__import__\("settings\._legacy_all"\)' /path/to/external-repo
```

### 9.2 `CD-005`：`core.logging_setup / core.bizlogger_adapter / core.env_store`

```bash
rg -n 'from core\.logging_setup import|import core\.logging_setup|importlib\.import_module\("core\.logging_setup"\)|__import__\("core\.logging_setup"\)' /path/to/external-repo
rg -n 'from core\.bizlogger_adapter import|import core\.bizlogger_adapter|importlib\.import_module\("core\.bizlogger_adapter"\)|__import__\("core\.bizlogger_adapter"\)' /path/to/external-repo
rg -n 'from core\.env_store import|import core\.env_store|importlib\.import_module\("core\.env_store"\)|__import__\("core\.env_store"\)' /path/to/external-repo
```

### 9.3 `CD-006`：`notifier.*`

```bash
rg -n 'from notifier\.config import|import notifier\.config|importlib\.import_module\("notifier\.config"\)|__import__\("notifier\.config"\)' /path/to/external-repo
rg -n 'from notifier\.models import|import notifier\.models|importlib\.import_module\("notifier\.models"\)|__import__\("notifier\.models"\)' /path/to/external-repo
rg -n 'from notifier\.services import|import notifier\.services|importlib\.import_module\("notifier\.services"\)|__import__\("notifier\.services"\)' /path/to/external-repo
rg -n 'from notifier\.security import|import notifier\.security|importlib\.import_module\("notifier\.security"\)|__import__\("notifier\.security"\)' /path/to/external-repo
```

### 9.4 搜完怎么记

- 找到了命中：
  - 把命中路径、导入写法和负责人写回 tracker
- 没找到命中：
  - 也别留空，按 tracker 的字段约定写 ``未发现（截至 YYYY-MM-DD）``
- 如果外部仓库太大：
  - 先搜 `scripts/`、`jobs/`、`deploy/`、`cron/`、`plugins/` 这类目录
  - 再搜全仓，别一上来就把整个 monorepo 翻个底朝天

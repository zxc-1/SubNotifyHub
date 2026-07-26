# Rapid 失败任务删除与媒体识别置信设计

## 背景

Rapid 任务列表目前只能重试或取消，失败的独立任务无法从管理界面清理。同时，媒体装饰链路会将视频 basename 直接交给 TMDB 文件名猜测；像 `83 4K.mkv`、`84 4K.mkv` 这类信息极少的文件名可能被解析成纯数字片名，再错误高分命中 TMDB 同名条目。

本次修复包含两个独立但共同影响 Rapid 任务管理界面的行为：

1. 允许管理员删除本地独立失败任务及其尝试历史。
2. 阻止低信息纯数字文件名自动匹配 TMDB，并回退显示原文件名。

## 方案选择

### 失败任务删除

- **采用：只删除本地独立失败任务。** 删除任务记录和对应尝试历史，不调用 115、OpenList、夸克或其他 provider API。这与用户的“清理失败记录”目标一致，也不会意外删除网盘文件。
- 未采用“同时删除网盘中转文件”：失败任务不一定拥有源文件，跨 provider 删除也无法给出稳定的所有权证明。
- 未采用“任意终态都可删除”：成功、取消和批量子任务仍参与历史与批次统计，不在本次范围内改变这些数据契约。

### 媒体识别

- **采用：Rapid 展示层增加保守短路。** 文件名解析后若标题为纯数字，且没有明确年份、季集标记或外部 ID，不请求 TMDB，直接返回 `kind=file, matched=false, title=null`。
- 未采用“提高全局 TMDB 分数阈值”：会影响其他搜索、分享解析和订阅链路，超出问题的影响面。
- 未采用“所有数字片名都禁止”：`1917.2019.mkv` 这类带明确年份的数字片名仍有足够信息，应保留匹配能力。

## 后端设计

### 存储契约

Rapid store 新增异步 `delete_task(task_id)` 能力：

- 内存 store 同时移除 `_tasks[task_id]` 和 `_attempts[task_id]`。
- SQLite store 在同一个数据库事务中删除 `kind='task', key=task_id` 和 `kind='attempt:{task_id}'` 的全部行，然后同步内存索引。
- 任务不存在时保持明确的 not-found 语义，不做假成功。
- 存储删除只处理任务和尝试历史，不触发临时资源清理、远端文件删除或批次计数重算。

### 业务规则

`NetdiskRapidTaskService.delete_task(task_id)` 是删除权限的唯一判定点：

1. 任务不存在：返回 `TASK_NOT_FOUND`。
2. `status != failed`：返回 `TASK_DELETE_NOT_ALLOWED`。
3. `batch_id` 或 `parent_task_id` 非空：返回 `TASK_DELETE_NOT_ALLOWED`，防止破坏批次项引用和统计。
4. 通过校验后调用 store 删除，返回被删除的 `task_id`。

Facade 只转发业务调用，不重复状态判定。

### 管理 API

新增：

```text
DELETE /api/netdisk-rapid/tasks/{task_id}
```

- 成功：HTTP `200`，envelope data 为 `{ "task_id": "...", "deleted": true }`。
- 任务不存在：HTTP `404`，`TASK_NOT_FOUND`。
- 非失败状态或关联批次：HTTP `400`，`TASK_DELETE_NOT_ALLOWED`。
- 路由在 facade 已存在时不重复检查 Rapid 开关，并继续使用现有管理员认证。标准启动流程在 Rapid 禁用时不创建 runtime，因此禁用态不承诺可删除历史记录。

## 媒体识别设计

`services/netdisk_rapid/media_enrichment.py` 在 `guess_tmdb_from_filename()` 之前对 basename 做局部信息量判定：

- 去掉视频扩展名和常见画质标记后，仅剩纯数字标题时视为低信息名称。
- basename 中有独立的四位年份标记时不短路；年份按现有解析语义限定在合理影视年份范围。
- basename 中有 `Sxx`、`SxxExx`、`Exx` 等季集标记时不短路。
- basename 中有 `tmdb`/`imdb`/`tvdb` 外部 ID 标记时不短路。
- 短路结果使用 `_UNMATCHED_FILE`，因此前端只显示完整原文件名，不显示虚构标题、年份或海报。
- 新规则仅影响 Rapid 媒体装饰，不修改全局 TMDB matcher。

具体验收样例：

| 文件名 | 期望 |
| --- | --- |
| `83 4K.mkv` | 未匹配，不调用 TMDB，显示 `83 4K.mkv` |
| `84.2160p.mkv` | 未匹配，不调用 TMDB，显示 `84.2160p.mkv` |
| `1917.2019.mkv` | 保留 TMDB 匹配 |
| `3.Body.Problem.S01E01.mkv` | 保留 TMDB 匹配 |
| `tmdb-872585.mkv` | 保留外部 ID 匹配 |

修复发布后，进程内已缓存的旧误匹配会因服务重启清空；不增加持久化媒体缓存迁移。

## 前端交互

### 任务卡片

- 只有 `status=failed` 且 `batch_id/parent_task_id` 都为空时显示垃圾桶图标按钮。
- 图标按钮提供 `title`/`aria-label`，不使用长文字按钮挤压卡片。
- 点击删除必须阻止卡片的“打开详情”点击事件，并使用二次确认明确说明“只删除本地失败记录，不会删除网盘文件”。
- 删除请求期间按钮禁用，防止重复请求。

### 详情抽屉

- 同一判定条件下显示删除图标按钮，与卡片共用 store 删除动作。
- 删除成功后关闭抽屉，不再继续请求该任务的尝试历史。
- 删除失败时保留任务和抽屉，展示后端错误，不伪造已删除状态。

### Store 状态收敛

`deleteTask(taskId)` 成功后一次性：

1. 从 `list.items` 移除任务并重算当前筛选结果。
2. 删除 `media[taskId]` 及媒体请求去重标记。
3. 如果抽屉正在显示该任务，清空抽屉数据并关闭。
4. 根据剩余任务状态维持或停止实时更新。

## 错误处理与并发

- 服务端在实际删除前重新读取任务并校验状态，前端的按钮显示不作为权限保证。
- 运行中、待确认、成功、取消或批量关联任务均被拒绝。
- 两个客户端同时删除时，先成功的请求删除记录，后一个请求收到 `TASK_NOT_FOUND`。
- 删除不会取消 worker；只有已终止的 `failed` 任务可到达删除分支。

## 测试策略

### 后端

- store unit：内存 store 删除任务与尝试历史；SQLite store 重建实例后两类记录仍不存在。
- task service unit：允许独立 `failed`，拒绝非 `failed`，拒绝含 `batch_id` 或 `parent_task_id` 的任务，不存在返回稳定错误码。
- route contract：覆盖 HTTP `200/400/404`、facade 调用及 envelope 形状。
- media unit：覆盖 `83 4K.mkv`、`84.2160p.mkv` 短路且 TMDB mock 零调用；覆盖 `1917.2019.mkv`、季集和外部 ID 仍进入现有匹配链路。

### 前端

- API unit：`tasks.delete(taskId)` 发送 `DELETE` 并解包结果。
- store unit：成功后移除列表、media 和 drawer；API 失败时不改本地状态。
- component unit 或静态合同：按钮只对独立失败任务可见，并且点击不打开详情。
- TypeScript typecheck 和定向 Vitest 必须通过。

## 非目标

- 不删除 115、OpenList、夸克或其他 provider 中的任何文件、目录或任务。
- 不删除成功、取消、跳过、待确认或运行中任务。
- 不删除批次、批量项或批量子任务。
- 不修改全局 TMDB 解析和评分策略。
- 不为历史错误匹配增加数据库迁移。

## 验收标准

1. 管理员可从失败卡片或详情抽屉删除独立失败任务。
2. 删除前明确告知只清理本地记录；删除后任务和全部尝试历史不再存在。
3. 任何网盘文件和远端任务均不被删除或取消。
4. 非失败任务和批量关联任务的删除请求被服务端拒绝。
5. `83 4K.mkv` 和 `84.2160p.mkv` 不请求 TMDB，界面仅显示原文件名。
6. `1917.2019.mkv` 等带明确识别信号的数字片名仍保留媒体匹配能力。

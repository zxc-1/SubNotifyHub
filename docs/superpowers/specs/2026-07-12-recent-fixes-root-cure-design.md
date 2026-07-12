# 近期修复提交根治与实测设计

## 背景

`95fe2267` 版本提交之后连续合入了 8 个去重与爬虫导入相关提交：

- `0e680c6f` Emby 路径去重与扫描启动并发控制。
- `918f0d5d` 去重页面返回后恢复进度轮询。
- `b6e673b2` Emby 分页 limit 测试合同更新。
- `c6e123fb` 导入 committing 阶段分批真百分比。
- `e2d70303` 全局导入进度浮窗与 rehydrate。
- `527d66d3` 名义为去重修复，但实际回退了部分 crawler 导入实现。
- `8ed09484` 导入 SQL O(N²) 与事件循环阻塞修复。
- `65d7e6e0` Emby 剧集假重复组的多层修复。

当前真实运行实例已记录 `/admin/crawler/api/import/jobs/active` 两次 `500`。静态追踪确认 `services/crawler/usecases.py` 调用了被 `527d66d3` 删除的 `import_service.get_active_import_job()`。

## 目标

1. 对上述 8 个提交逐一核对“声称行为→当前代码→自动测试→真实运行”。
2. 修复被误回退的导入 active-job 合同，不允许再出现“路由存在但服务方法缺失”。
3. 让导入 rehydrate 真正由全局常驻组件启动，满足任意后台路由刷新后恢复活跃任务。
4. 用 RED→GREEN 自动测试和 MCP 真实 HTTP 请求验证根治结果。

## 非目标

- 不恢复 `c6e123fb` 已证明会导致 O(N²) 的 committing 分批写入。
- 不改变导入数据库 schema、导入业务字段或产品数据。
- 不扩展去重支持到当前证据之外的新命名规则。
- 不在当前正在运行的用户数据库上执行 apply 写入。

## 方案

### 1. Active-job 后端合同

在 `services/crawler/import_service.py` 恢复：

```python
async def get_active_import_job(runtime) -> ImportJob | None:
    if runtime is None:
        return None
    return runtime.jobs.get_active()
```

该函数是 usecase 与 runtime job store 之间的薄适配层：

- runtime 未就绪时返回无活跃任务，与原设计兼容。
- runtime 存在时直接使用 `runtime.jobs.get_active()`，不复制 job 状态筛选逻辑。
- 路由端到端测试覆盖 runtime 缺失、无 active job、有 active job 三种结果。

### 2. 全局 rehydrate 所有权

`ImportDock.vue` 是 `App.vue` 中的全局常驻组件，因此由它在 `onMounted` 时调用 `store.refreshActiveImport()`。

`refreshActiveImport()` 继续保持幂等门禁：

- store 已处于 import busy 时不请求 active 端点。
- 已存在轮询 timer 时不重复启动。
- 无 active job 不改变当前状态。
- 有 active job 时按 `kind` 恢复 preview/apply 状态与轮询。

从 `WallPage.vue` 移除重复的页面级调用，避免全局组件和页面同时发起 active 请求。

### 3. Committing 进度口径

保持 `8ed09484` 后的当前行为：

- reading/staging 的同步工作放入 `asyncio.to_thread`。
- committing 使用单次索引化批量 SQL，不恢复分批全表重扫。
- committing 无可靠逐行进度时使用 `total_rows=None` 的不确定动画，不伪造真百分比。

审计结果必须明确标记 `c6e123fb` 的原声称已被后续证据推翻，不将其计为当前已交付能力。

### 4. 逐提交验证矩阵

| 提交 | 验收点 |
| --- | --- |
| `0e680c6f` | 并发双击只创建一个任务；Emby 同路径稳定折叠。 |
| `918f0d5d` | 页面重进后活跃扫描能恢复轮询，不启动重复 timer。 |
| `b6e673b2` | Emby 分页 limit 与当前 1000 合同一致。 |
| `c6e123fb` | 标记为已回退；不恢复有性能问题的真百分比实现。 |
| `e2d70303` | 全局 dock 常驻；任意后台路由刷新能 rehydrate。 |
| `527d66d3` | 找出并修复误删合同；审计记录其与提交标题不一致。 |
| `8ed09484` | SQL plan 使用索引；双 identity 通道正确；长同步阶段不阻塞 loop。 |
| `65d7e6e0` | `SxxExx` loose key、年份分组、tmdb coalesce 都不合并不同集。 |

### 5. MCP 真实验证

启动一个使用临时数据目录和独立端口的 SubNotifyHub 实例，避免触碰当前产品状态。使用 MCP Node 工具完成：

1. 真实 HTTP 健康检查。
2. 使用临时实例的已知管理员账号登录，仅保留本次临时会话 cookie。
3. 请求 `/admin/crawler/api/import/jobs/active`，验证 HTTP 200 和稳定 envelope。
4. 上传最小只读 preview 样本，验证 job 轮询契约；不调用 apply。

如浏览器 MCP 继续无可用 binding，则 MCP HTTP 实测与前端组件测试分别作为后端运行证据和 UI 行为证据，不宣称已完成可视化浏览器实测。

## 测试策略

### RED 1：后端 active job

新增路由/usecase 回归测试，当前代码必须因缺失 `get_active_import_job` 而失败，不用 monkeypatch 补齐被测方法。

### RED 2：全局 dock rehydrate

挂载 `ImportDock` 并断言 `imports.active()` 被调用一次。当前组件没有 mounted 恢复逻辑，测试必须以“期待 1 次，实际 0 次”失败。

### GREEN

只恢复薄后端方法、在 `ImportDock` 挂载时调用已有 store 方法，并删除 `WallPage` 重复调用。不重写 job store、不新增轮询状态。

### 回归范围

- 新增的 active-job 后端测试。
- crawler store / ImportDock / WallPage 定向 Vitest。
- 8 个提交已有的去重、分页、并发、导入 SQL 与线程测试。
- 受影响 Python 文件 `ruff check`。
- 前端 `vue-tsc` + Vite build。
- `git diff --check`、清理 transient 并确认工作区。

## 错误处理

- active-job runtime 未就绪视为无活跃任务，不产生 500。
- active-job store 的非预期异常不吞掉，继续进入统一 HTTP 异常边界。
- 前端 active 请求失败不改写已有导入状态，保留 console 警告；不伪造“无活跃任务”。
- MCP 临时实例失败时保留日志摘要，然后删除临时数据和进程。

## 验收标准

1. 新后端测试已经历缺失方法导致的 RED，修复后 GREEN。
2. 新 ImportDock 测试已经历 active API 未调用的 RED，修复后 GREEN。
3. `/import/jobs/active` 不再因方法缺失返回 500。
4. 任意后台路由刷新时，全局 dock 会尝试 rehydrate；已在轮询时不重复请求。
5. 导入 committing 保持索引化批量 SQL 和不确定进度，不恢复 O(N²) 实现。
6. 8 个提交都有最终审计结论与相应验证证据。
7. MCP 临时实例返回健康 200、active-job 200，preview job 能完成轮询。
8. 没有修改用户现有数据，没有遗留临时进程、数据或测试缓存。

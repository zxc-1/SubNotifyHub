# 原生媒体后端审计修复计划与复验记录

恢复 2026-11-29 审计中 11 个失败场景，沿用 [原生媒体后端实施计划](2026-11-28-native-media-backend.md) 的 SQLite、任务回执和公开 API。每项先运行能复现原行为的回归，再修生产路径并复跑。

| 项 | 实现位置 | 交付条件 |
|---|---|---|
| 1 | `application/usecases/media_workflows/subscription_pipeline.py`、`services/media_workflows/subscriptions/inventory.py` | 删除已收录的 E01 后重新补缺。上游不可判定时保留待核验状态。 |
| 2 | `application/usecases/media_workflows/subscription_pipeline.py` | 已有 E01 的季包只交付缺失的 E03，重启时核对已派发操作。 |
| 3 | `application/usecases/media_workflows/transfer_jobs.py`、`integrations/media_workflows/rapid_transfer.py` | 在 Rapid 预留之前和预留后中断，同一请求恢复为一笔真实任务；不重复外部写入。 |
| 4 | `integrations/media_workflows/telegram_adapter.py`、`services/media_workflows/search/normalizer.py` | 按 Telegram UTF-16 实体位置将每条磁力归还原作品，保留文本链接和访问码。 |
| 5 | `douban_hotlist/subscription_executor.py`、`douban_hotlist/pending_store.py` | 首次提交成功而回填失败，默认目录改变后仍重放原许可。 |
| 6 | `services/media_workflows/library/legacy_adoption.py` | 接管后的受管 STRM 修复后可回滚，手改或外部同字节文件保持冲突。 |
| 7 | `integrations/media_workflows/site_web_search.py` | 明确无搜索结果的页面继续下一关键词；无法识别或访问受限的页面保留原错误。 |
| 8 | `services/media_workflows/library/legacy_import.py`、`application/usecases/media_workflows/subscriptions.py` | 新导入与历史已导入的空白别名均可恢复运行。 |
| 9 | `services/media_workflows/library/parser.py` | Apollo 13 与 1917 能按正确标题和发行年查询 TMDB；明确季集、日期集和无季证据的绝对集号维持原处理。 |
| 10 | `services/media_workflows/runtime.py` | 保留原 STRM 能力入口并分别报告原样与整理模式；缺账号或输出根时向客户端返回实际限制。 |
| 11 | `integrations/media_workflows/pansou.py`、`domain/media_workflows/search.py`、`admin/routes_media_search.py` | 合并相同磁力后，候选仍能分别读出频道和插件来源；旧搜索记录可读。 |

## 验证

- 在独立临时数据库和受控网盘、搜索、Telegram 接口上复现以上场景。对比任务数、云写次数、文件内容、候选来源及 API 的最终状态。
- 运行媒体单元、集成、接口合同及相邻回归。重新导出 OpenAPI 和示例，对照工作树的实际注册路由。
- 合入 `codex/native-media-backend` 工作树前比对文件基线，保留同一时期的其他改动。在合入后的文件上再验证。

## 2026-11-29 复验结果

11 项反例均已在隔离数据上复现并修复。运行使用挂载的管理 API、后台任务、SQLite 持久回执和临时 STRM 输出目录。115、私密 Telegram、TMDB 与网页响应由受控输入提供。

| 审计项 | 从功能入口观察到的结果 | 可复跑的用例 |
|---|---|---|
| 1 | 第二轮订阅会核实网盘文件。确认删除或移出目标根后补缺；在根内移动后继续复用。如果父目录归属始终无法确认，任务等待重试且未触发接收。 | [订阅库存](../../../tests/integration/media_workflows/test_subscription_pipeline.py) |
| 2 | 目标已有 E01 时，季包只搬运 E03。库存已提交、父任务检查点尚未保存时打断并重启，已交付文件只移动一次；真正没有合格缺集输出时仍记录失败。 | [季包交付与重启](../../../tests/integration/media_workflows/test_magnet_subscription.py) |
| 3 | 媒体侧已派发、Rapid 尚未建单或只处于预留状态时，重开两库能完成同一任务。正常恢复各产生一次模拟云写；在凭据核验期间从 API 取消后，两条恢复路径均为零云写。已上送的任务按原键查询最终回执。 | [跨库恢复和取消](../../../tests/integration/media_workflows/test_rapid_subscription.py) · [外部任务回执](../../../tests/integration/media_workflows/test_rapid_bridge_recovery.py) |
| 4 | 使用带 emoji 和两个文本链接的真实 Telethon 消息类型。正式候选页接受目标影片、拒绝另一部影片；同帖加入官网链接后仍是这两条候选，两条均保留原消息 ID。 | [私密消息、标题与链接](../../../tests/integration/media_workflows/test_search_source_aggregation.py) |
| 5 | 原生提交成功但热榜回填失败，改默认目录或让默认目录不可用再重试，两次场景均只保留一份订阅和一个 `subscription.run`。 | [热榜许可重试](../../../tests/integration/media_workflows/test_native_hotlist.py) |
| 6 | 接管、原生修复、重启、回滚后恢复旧 STRM 的原始字节。人工修改、由外部程序用同字节文件替换、以及中途改变受管内容后再修回，均触发 `PLAN_STALE`。 | [接管与回滚](../../../tests/integration/media_workflows/test_cutover.py) |
| 7 | 点115 和 re0 的正式预览遇到明确无结果的首词后各查询第二词，两站均为两次请求、两页、一条接受候选，候选记录的是命中词。 | [网页搜索](../../../tests/unit/media_workflows/test_site_web_search.py) · [管理入口](../../../tests/integration/media_workflows/test_public_site_sources.py) |
| 8 | 新导入的空白别名和修复前持久化的空白别名，均可通过订阅恢复端点；重复恢复返回原结果。 | [旧订阅导入与恢复](../../../tests/integration/media_workflows/test_cutover.py) |
| 9 | 扫描和分析接口把 Moon、Apollo 13、1917 按 2009、1995、2019 年送到模拟 TMDB，三部均自动匹配。编码和声道数字不影响识别；缺少季信息的绝对集号仍需复核。 | [扫描与分析](../../../tests/integration/media_workflows/test_system_api.py) · [文件名解析](../../../tests/unit/media_workflows/test_media_parser.py) |
| 10 | `/api/media/capabilities` 按绑定、允许输出根和已确认分析返回 `raw` 与 `organized` 状态。确认分析后整理模式可用；修改分析使确认失效后，整理模式重新提示复核。 | [实际能力接口](../../../tests/integration/media_workflows/test_system_api.py) |
| 11 | 同一磁力在候选页合并为一条，`upstream_source` 保留 `tg:channelA` 和 `plugin:independent` 两处出处。旧格式出处在领域对象和 API 响应模型中均可读取。 | [来源聚合与候选页](../../../tests/integration/media_workflows/test_search_source_aggregation.py) |

### 工作树和合同验证

- macOS 在实际工作树执行 T17，971 项通过，2 项 Linux POSIX ACL 按平台跳过。Linux/arm64 在现有发行镜像中只读挂载逐文件校验的最终源码，关闭网络，以 UID/GID 1000 执行同一命令，972 项通过，1 项 macOS ACL 按平台跳过。两端各收集 973 项。macOS 另有第三方 `iterdir` 的 8 条既有 `SyntaxWarning`。[T17 命令与验收范围](../../evidence/native-media-backend-acceptance.md)
- 目标工作树的 Rapid 单元、假服务器及 115 合同共 1,529 项通过；热榜待办、旧入口及约束合同 70 项通过。回归组有重叠。全仓 Ruff 检查、2,907 个文件的格式检查及 `git diff --check` 均通过。
- 在目标工作树重新导出的 OpenAPI 和示例与交付文件逐字节一致。[OpenAPI](../../contracts/native-media-backend-v1.openapi.json) · [接口示例](../../contracts/native-media-backend-v1.examples.json)
- 本轮验证覆盖本地实现和恢复行为。真实 115 二轮补集与跨盘交付、指定私密 Telegram 会话、站点账号和现网 Emby 原库接管与回滚仍需现场验收。[已有实机证据及待验项目](../../evidence/native-media-backend-acceptance.md)

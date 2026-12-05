# 当前发行后端与工作树全流程复核

对象：本机 MediaHelp 1.7.8.57 与 `/Users/dala/.codex/worktrees/fdcc/SubNotifyHub`。承接已授权的后端补齐；排除前端、OpenList/FN、企业微信、OpenList STRM 和已移除的 NullBr。仅使用临时库/隔离发行副本验证，不部署、不写生产或真实发送。

## 验收步骤

- [ ] 从当前发行包导出实际 API、输入模型、函数入口和配置能力清单；恢复 Python 只作定位辅助。
- [ ] 订阅管理/默认/TMDB 目录、STRM/队列/TG 指令、目录/分享分别只读并行核查；主线检查配置中心、跨模块接线及其余实际后端能力。
- [ ] 每个疑似遗漏追踪入口→存储→消费者→副作用→失败恢复，关键原版语义在断网编译函数中复现；区分未实现、已实现、有意差异和证据不足。
- [ ] 对确认缺口补最小行为失败测试，再实施根因修复并取得 GREEN；共享代码串行写入。
- [ ] 定向与影响范围回归、全仓 lint/format、合同检查和缓存清理；记录真实剩余项，不用通过数代表完整覆盖。

本计划复用已有设计及迁移授权。新增生产依赖/默认部署变化不隐式实施；既有未提交改动不覆盖、不回滚。

## 后端剩余能力实施分工

设计依据 `../specs/2026-12-04-backend-remaining-capabilities-design.md`；沿用已授权执行计划，不做提交或部署。

- [ ] 订阅：`subscription_pipeline.py`、`subscription_lifecycle.py`、`transfer_jobs.py` 与库存存储；先验证未播集/低质候选不消耗有效额度、预存库存升级、改名质量证据、清理后恢复正式名称及失败时保留旧版。定向命令为项目默认 pytest 前缀加 `tests/integration/media_workflows/test_subscription_upgrade_safety.py`。
- [x] 目录及分享：字幕手改保护、确认回执投影、Bot 字幕、115 页完整性、多集覆盖；测试分别落在原模块测试及 `test_share_pagination.py`、`test_multiepisode_quality_replacement.py`，均先 RED 再 GREEN。
- [x] 任务恢复：维护任务互斥重试、auto-save 接收后 STRM 恢复及组 profile 所有权，相关任务测试 RED→GREEN。
- [ ] STRM 转换：新增 `services/media_workflows/strm/conversion.py`、`application/usecases/media_workflows/strm_conversion.py`、`admin/routes_media_strm_conversion.py`；单元验收 URL 示例映射，集成验收临时目录实际改写、重启、取消、摘要冲突及历史；主代理接 runtime 和路由注册。
- [ ] 115 生活事件：新增 `services/media_workflows/life_monitor.py`、`integrations/media_workflows/life_events.py`、`admin/routes_media_life_monitor.py` 及专门临时库测试；正向迁移单独存账号游标和待处理事件，测试多账号/同账号多映射、同文件防抖、重启不丢、禁用不轮询、确认消失后才清理。
- [ ] TG 正则：新规则模型及 `tg_message_parser.py` 消费入口；配置与公开/私有搜索共享快照；测试保存后新任务立刻生效、未配置网盘保留默认、畸形表达式报错、提取码和实体位置不回归。
- [ ] 热榜：新全局配置/任务入口复用当前豆瓣和 TMDB 获取；测试上限、黑名单、Emby 跳过、幂等创建与汇总历史，再接调度。
- [ ] TG 监听与批量操作：复用现有会话，在独立模块保存监听器及消息处理状态；fake Telegram 验证规则/目标/顺序/重启/限流/未知发送，分别接搜索、批量转发和 Bot 本地动作；默认关闭。
- [ ] 主代理依次整合共享配置、迁移清单、runtime、路由与合同；全媒体及相邻回归、Ruff、format、diff、clean；生成新覆盖矩阵和证据清单，不复用旧通过数作当前结论。

# 订阅恢复与交付修复计划

用户已授权本会话继续定位、修复和验证。沿用当前工作树，按测试失败证据逐项实施。

## 候选重选

- [x] 在 test_subscription_delivery_recovery.py 复现两次尝试之间 E01 丢失，重试只取 E02 的问题。
- [x] 新 attempt 复用完整 discovery 和仍覆盖当前缺集的候选。新增缺集时重新选择，旧版候选根据已有季集证据核对覆盖范围。
- [x] 新旧检查点分别验证库存新增缺集、库存未变、发现只读取一次。转存提交同时保存父任务分配和子任务依赖，相邻中断与解锁用例通过。

## 审核引用

- [x] 复现库存纠正引用阻塞新文件整理。
- [x] JobStore.resume_in 根据当前库存依赖识别引用用途，将库存纠正记入 inventory_analysis_ref，检查正在等待的分析 ID。人工确认后版本变化会再次待审。
- [x] 已有 E01 原位保留，新取得 E02 整理成功。organized STRM 配置固定的分析覆盖不足时待审，显式确认覆盖新文件的版本后可继续生成。

## 库存待审恢复

- [x] 复现添加可验证替代文件后仍永久待审。
- [x] 恢复事务记录库存审核版本，库扫描及流水线检查点使用对应版本。自动分析仍校验父任务、扫描和配置版本。
- [x] 以复扫结束时的库存作为后续整理基线，依据本任务的已确认回执识别待审前的交付并生成最终通知。
- [x] 待审 finalize 以 waiting 保存，终态以 confirmed 保存。记录本次 attempt 已发生的 STRM 变更，终态只建一次更新通知。
- [x] 验证重复恢复、旧版 confirmed 待审检查点、重开、已整理文件保持原位、STRM 补交付和一次通知。

## 验证与收尾

定向命令在仓库根目录执行。

```sh
PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -o addopts='' -q --tb=short tests/integration/media_workflows/test_subscription_delivery_recovery.py
```

- [x] 运行相邻订阅、任务、回执与自动分析测试。
- [x] 完整媒体与 Rapid 回归 2919 passed、2 skipped。独立 MediaHelp 兼容回归 88 passed。
- [x] 全仓 ruff、2932 个文件的格式检查和 transients 通过，OpenAPI 与 examples 重新导出后逐字一致。
- [x] 清理本轮临时测试目录及契约副本，保留失败日志、验证结果及文件哈希。[验收报告](/Users/dala/Documents/Codex/2026-12-01/codex-threads-01a22d38-eded-72f0-b18c/outputs/native-media-delivery-audit-2026-12-02.md)

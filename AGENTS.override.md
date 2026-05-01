# AGENTS 临时覆盖（SubNotifyHub）

本文件只用于当前任务、当前分支或短期实验。任务结束后，应删除本文件，或把仍然稳定有效的规则合并回 `AGENTS.md`。

## 0. 启用条件
- 只有当本轮任务确实需要临时覆盖项目默认规则时，才保留本文件。
- 如果本文件只是重复 `AGENTS.md`，应删除它，避免覆盖链变复杂。
- 若连续两次任务都需要同一条临时规则，应把它提炼进 `AGENTS.md` 或对应 `SKILL.md`。
- 新增临时规则时必须能回答：触发任务是什么、何时删除、是否会误伤后续任务。

## 1. 当前覆盖原则
- 只处理用户当前明确提出的问题，不顺手扩展到无关 UI、架构、依赖升级或大规模重构。
- 以最小可验证改动为优先；能局部修复就不做全局改造。
- 若临时要求与 `AGENTS.md` 的安全、测试、数据保护规则冲突，以 `AGENTS.md` 为准。
- 对话默认中文；代码、命令、路径、配置键和错误原文保持原样。
- 借鉴外部模板时只提炼可执行规则，不整段复制网上 prompt、人格设定或历史经验贴。

## 2. 当前执行边界
- 先确认任务属于 Q、S、C、R 哪条路径，再选择执行深度。
- 小任务直接 `Discover -> Execute -> Verify`；复杂任务先写清边界和验证方案。
- 不修改 `.venv/`、缓存目录、本地 IDE 配置、密钥、生产配置，除非用户明确要求。
- 不删除 `.codex/`、`.windsurf/` 或其它本地配置目录，除非用户明确授权。

## 3. 当前验证口径
- 首选定向验证：`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. .venv/bin/python3.12 -m pytest -q <target>`。
- `.venv/bin/python3.12` 不可用时退回：`PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS='-p no:cacheprovider' PYTHONPATH=. python3 -m pytest -q <target>`。
- 涉及 Python 代码质量时补：`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. .venv/bin/python3.12 -m ruff check --no-cache <target>`。
- 验证后清理缓存：`npm run clean`；能用 `npm run test:clean -- <target>` 时优先使用。
- 只改文档或 agent 规则时，至少检查 diff、文件编码和关键内容是否符合预期。
- 参考网上资料后，最终汇报要说明采用了哪些原则、哪些没有采用以及原因。

## 4. 高风险提醒
- 订阅状态、通知发送、支付、权限、用户数据、调度、数据库和生产配置都属于高风险。
- 触及高风险区域前，先说明影响范围、回滚方式和验证计划。
- 不用吞异常、静默 fallback、假成功来掩盖真实失败。

## 5. 生命周期
- 本文件不是长期人格模板，也不是全局工作流文档。
- 当前任务完成后，如果没有继续覆盖的必要，建议删除。
- 若某条规则被多次复用，应迁移到项目级 `AGENTS.md` 或对应 `SKILL.md`。
- 最终汇报时如本文件仍存在，应提醒用户它是临时覆盖文件。

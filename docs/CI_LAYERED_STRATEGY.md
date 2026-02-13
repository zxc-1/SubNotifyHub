# CI 分层执行策略（SubNotifyHub）

## 目标

在保证主干稳定的前提下，缩短 PR 反馈时间。

## 分层设计

### 1) PR Gate：`.github/workflows/ci.yml`

触发条件：

- `pull_request`
- `merge_group`

执行内容：

- 变更分类（基于 `git diff` 的内置检测，不依赖第三方 Action）
- `lint / format / compile`
- `tests/unit`（快速门禁）
- `tests/integration`（目标集成）

说明：

- 文档类改动默认跳过测试。
- 推荐将以下检查设为 Required：
  - `lint / format / compile`
  - `tests / unit-fast`
  - `tests / targeted-integration`

### 2) Main Full：`.github/workflows/ci-full.yml`

触发条件：

- `push` 到 `main`
- 手动触发（`workflow_dispatch`）

执行内容：

- 全量 `pytest -q`
- 失败时上传 `.pytest_cache`

### 3) Nightly Regression：`.github/workflows/ci-nightly.yml`

触发条件：

- 每日定时（UTC 18:00）
- 手动触发（`workflow_dispatch`）

执行内容：

- `tests/integration`
- `tests/contract`
- `tests/property`

## 配置建议

1. 启用 GitHub Branch protection。  
2. 打开 Require status checks to pass before merging。  
3. 至少将 PR Gate 的 3 个作业设为 Required。  
4. 开启 Merge queue，确保 `merge_group` 流程生效。  
5. 定期查看 Nightly 失败趋势，按模块修复 flaky tests。

# Solution A 本地交付说明

当前本地交付包含三部分：

1. 代码分支
   - Branch: `codex/solution-a-rollout-finish`
   - 核心 rollout 提交: `9799621` `refactor: complete solution a rollout`
   - 本地交付补充提交可用 `git log --oneline 9799621..HEAD` 查询
   - 当前分支头提交可用 `git rev-parse --short HEAD` 查询

2. PR 草稿
   - 文件：`.codex-artifacts/solution-a-rollout-finish-pr.md`

3. 可搬运 bundle
   - 文件：`.codex-artifacts/solution-a-rollout-finish.bundle`
   - 每次交付前按当前分支最新提交重新导出

4. 完整性校验
   - 校验清单：`.codex-artifacts/SHA256SUMS`
   - 校验脚本：`.codex-artifacts/verify-solution-a-rollout-artifacts.sh`
   - bundle 使用 `git bundle verify` 校验，不写死 SHA256，避免和分支最新提交互相套娃

5. 一键打包
   - 打包脚本：`.codex-artifacts/pack-solution-a-rollout-delivery.sh`
   - 输出文件：`.codex-artifacts/solution-a-rollout-delivery.tar.gz`

6. 一键刷新
   - 刷新脚本：`.codex-artifacts/refresh-solution-a-rollout-artifacts.sh`
   - 动作：重算 `SHA256SUMS`、重建 bundle、执行完整性校验、执行导入冒烟测试、重新生成整包交付

7. 导入冒烟测试
   - 脚本：`.codex-artifacts/smoke-test-solution-a-rollout-import.sh`
   - 动作：导入 bundle 到临时目录，并核对导入后的分支与提交头

8. 状态报告
   - 脚本：`.codex-artifacts/report-solution-a-rollout-status.sh`
   - 动作：输出当前分支头、bundle 头、附件大小、远端配置状态

9. 机器清单
   - 生成脚本：`.codex-artifacts/generate-solution-a-rollout-manifest.sh`
   - 输出文件：`.codex-artifacts/solution-a-rollout-manifest.json`
   - 动作：输出机器可读的 JSON 元数据，便于脚本集成或二次分发

10. 整包冒烟测试
   - 脚本：`.codex-artifacts/smoke-test-solution-a-rollout-archive.sh`
   - 动作：解压 `solution-a-rollout-delivery.tar.gz`，校验附件并执行一次归档内导入测试

## 方案 1：直接推送当前本地分支

```bash
cd /Users/dala/Desktop/项目/0322/SubNotifyHub
git remote add origin <remote-url>
git push -u origin codex/solution-a-rollout-finish
```

如果已经有 `origin`：

```bash
cd /Users/dala/Desktop/项目/0322/SubNotifyHub
git remote set-url origin <remote-url>
git push -u origin codex/solution-a-rollout-finish
```

也可以直接用现成脚本：

```bash
/Users/dala/Desktop/项目/0322/SubNotifyHub/.codex-artifacts/push-solution-a-rollout-finish.sh <remote-url>
```

## 方案 2：用 bundle 导入到别的仓库或机器

```bash
/Users/dala/Desktop/项目/0322/SubNotifyHub/.codex-artifacts/import-solution-a-rollout-finish.sh <target-dir>
```

示例：

```bash
/Users/dala/Desktop/项目/0322/SubNotifyHub/.codex-artifacts/import-solution-a-rollout-finish.sh /tmp/SubNotifyHub-copy
```

导入后会得到：

- Git 仓库
- 分支 `codex/solution-a-rollout-finish`
- 指向 bundle 里的完整提交历史

导入或传输完成后，建议先校验附件完整性：

```bash
/Users/dala/Desktop/项目/0322/SubNotifyHub/.codex-artifacts/verify-solution-a-rollout-artifacts.sh
```

如果想单独验证 bundle 真的能导入，不想只看静态校验：

```bash
/Users/dala/Desktop/项目/0322/SubNotifyHub/.codex-artifacts/smoke-test-solution-a-rollout-import.sh
```

如果想直接验证整包压缩产物能不能独立交付：

```bash
/Users/dala/Desktop/项目/0322/SubNotifyHub/.codex-artifacts/smoke-test-solution-a-rollout-archive.sh
```

如果要把整套交付附件一次性发走，可以直接打包：

```bash
/Users/dala/Desktop/项目/0322/SubNotifyHub/.codex-artifacts/pack-solution-a-rollout-delivery.sh
```

如果本地又补了新的交付说明或脚本，建议直接一键刷新：

```bash
/Users/dala/Desktop/项目/0322/SubNotifyHub/.codex-artifacts/refresh-solution-a-rollout-artifacts.sh
```

如果要先看当前交付到底刷新到了哪一步，可以直接看状态报告：

```bash
/Users/dala/Desktop/项目/0322/SubNotifyHub/.codex-artifacts/report-solution-a-rollout-status.sh
```

如果需要把当前交付元数据给别的脚本消费，可以直接生成机器清单：

```bash
/Users/dala/Desktop/项目/0322/SubNotifyHub/.codex-artifacts/generate-solution-a-rollout-manifest.sh
```

## PR 建议

- 标题：`refactor: complete solution a rollout`
- 正文草稿：见 `.codex-artifacts/solution-a-rollout-finish-pr.md`

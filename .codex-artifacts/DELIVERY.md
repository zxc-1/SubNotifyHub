# Solution A 本地交付说明

当前本地交付包含三部分：

1. 代码分支
   - Branch: `codex/solution-a-rollout-finish`
   - 核心 rollout 提交: `9799621` `refactor: complete solution a rollout`
   - 本地交付附件提交:
     - `0f9bc38` `chore: ignore local rollout bundles`
     - `e549d3a` `docs: add local rollout import guide`
     - `d47f766` `docs: trim delivery guide formatting`
     - `f9eb8a4` `docs: refresh local rollout artifacts`
   - 当前分支头提交可用 `git rev-parse --short HEAD` 查询

2. PR 草稿
   - 文件：`.codex-artifacts/solution-a-rollout-finish-pr.md`

3. 可搬运 bundle
   - 文件：`.codex-artifacts/solution-a-rollout-finish.bundle`
   - 每次交付前按当前分支最新提交重新导出

4. 完整性校验
   - 校验清单：`.codex-artifacts/SHA256SUMS`
   - 校验脚本：`.codex-artifacts/verify-solution-a-rollout-artifacts.sh`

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

## PR 建议

- 标题：`refactor: complete solution a rollout`
- 正文草稿：见 `.codex-artifacts/solution-a-rollout-finish-pr.md`

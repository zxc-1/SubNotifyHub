# PowerList 单实例迁移 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在维护窗口内把 `/Users/dala/Desktop/emby-orbstack` 中唯一的 `openlist` 服务从固定 OpenList 回滚基线切换为固定 PowerList 镜像，同时保留可验证的数据副本和单命令回滚路径。

**Architecture:** 先用 SubNotifyHub 的只读合同工具记录当前 storage 基线，再停止 Rapid 入口和 OpenList，完整复制 `openlist_data` 为 `powerlist_data`。Compose 只改 `image` 和数据挂载目标，服务名、容器名、端口、网络、`/media` 挂载及 SubNotifyHub Base URL/Token 均不变。PowerList 启动后先验证版本、driver、storage 和 OpenList v4 API，再恢复 SubNotifyHub；任一关键检查失败立即停 PowerList 并切回原数据目录和固定 OpenList digest。

**Tech Stack:** Docker Compose, OrbStack/Docker CLI, POSIX shell, rsync, Python 3.12, SubNotifyHub PowerList contract smoke, OpenList v4 HTTP API.

## Global Constraints

- 必须先完成 `docs/superpowers/plans/2026-07-27-powerlist-share-expansion.md` 的 Task 1-10，并确保工作区门禁通过。
- 维护窗口内先停止 `emby_notifier`，防止新 Rapid 任务进入；确认无运行中 Rapid 任务后才停止 `openlist`。
- 任一时刻只能运行一个名为 `openlist` 的文件列表容器；不得启动第二个 PowerList/OpenList 常驻服务。
- PowerList 镜像固定为 `haroldli/alist@sha256:d3933b7155b6bc679f559eda7ae163dc7c09067fd7443206361b871840589ba8`。
- OpenList 回滚镜像固定为 `openlistteam/openlist@sha256:b1df5cd378dbd0b04f8978afb1e78f2fd19749e9c7a8eedb4d780e9ea6659f8e`，不得使用 `latest` 回滚。
- 原 `openlist_data` 只读保留；PowerList 只能打开完整副本 `powerlist_data`，OpenList 不得打开已迁移副本。
- Compose 服务名、容器名 `openlist`、host port `5244`、网络、restart policy、时区、UMASK 和 `./strm:/media:rw` 保持不变。
- 不导出 storage addition，不把 Token、Cookie、手机号、refresh token、验证码或真实分享 URL 写入证据文件和命令日志。
- 所有 destructive cleanup 延后；成功发布后 `openlist_data` 至少保留 14 个自然日，届时另行确认后才能删除。
- 实际迁移是运行环境变更，不产生 SubNotifyHub Git 提交；所有仓库代码提交必须在维护窗口前完成。

---

### Task 1: 建立维护窗口和只读回滚基线

**Files:**
- Read: `/Users/dala/Desktop/emby-orbstack/docker-compose.yaml`
- Create runtime evidence: `/tmp/subnotifyhub-powerlist-migration-20260727/`
- Read only: `/Users/dala/Desktop/emby-orbstack/openlist_data/`

**Interfaces:**
- Consumes: `scripts/powerlist_contract_smoke.py snapshot`。
- Produces: 不含密钥的 `openlist-contract-before.json`、`container-before.txt`、`compose-before.sha256`、`data-before.sha256`。
- Stop condition: 发现运行中 Rapid task、第二个文件列表容器、Compose 漂移或 snapshot 失败时不进入 Task 2。

- [ ] **Step 1: 确认仓库实现和工作区基线**

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub && git status --short && git log -10 --oneline && npm run test:clean -- tests/unit/test_powerlist_contract_smoke.py tests/unit/netdisk_rapid/test_openlist_transfer_client.py tests/contract/test_netdisk_rapid_admin_api_contract.py
```

Expected: status 无未说明改动；三个合同测试 PASS；cleanup 报 `[OK] transients is clean`。

- [ ] **Step 2: 创建权限收紧的临时证据目录**

```bash
umask 077 && mkdir -p /tmp/subnotifyhub-powerlist-migration-20260727 && chmod 700 /tmp/subnotifyhub-powerlist-migration-20260727
```

Expected: 目录 mode 为 `700`。该目录只保存脱敏结构和哈希，发布完成后删除。

- [ ] **Step 3: 记录容器和 Compose 非敏感事实**

```bash
cd /Users/dala/Desktop/emby-orbstack && docker compose ps > /tmp/subnotifyhub-powerlist-migration-20260727/compose-ps-before.txt && docker inspect openlist --format 'name={{.Name}} image={{.Config.Image}} image_id={{.Image}} status={{.State.Status}} ports={{json .NetworkSettings.Ports}} mounts={{range .Mounts}}{{.Source}}:{{.Destination}};{{end}}' > /tmp/subnotifyhub-powerlist-migration-20260727/container-before.txt && shasum -a 256 docker-compose.yaml > /tmp/subnotifyhub-powerlist-migration-20260727/compose-before.sha256 && shasum -a 256 openlist_data/data.db > /tmp/subnotifyhub-powerlist-migration-20260727/data-before.sha256
```

Expected decisive lines: one `openlist` container, `5244:5244`, `openlist_data:/opt/openlist/data`。若列出第二个 PowerList/OpenList 容器，停止。

- [ ] **Step 4: 通过本机 settings 创建脱敏 API snapshot**

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub && NETDISK_RAPID_OPENLIST_BASE_URL="$(PYTHONPATH=. .venv/bin/python3.12 -c 'from settings.runtime import get_settings; print(get_settings().NETDISK_RAPID_OPENLIST_BASE_URL or "", end="")')" NETDISK_RAPID_OPENLIST_TOKEN="$(PYTHONPATH=. .venv/bin/python3.12 -c 'from settings.runtime import get_settings; print(get_settings().NETDISK_RAPID_OPENLIST_TOKEN or "", end="")')" PYTHONPATH=. .venv/bin/python3.12 scripts/powerlist_contract_smoke.py snapshot --output /tmp/subnotifyhub-powerlist-migration-20260727/openlist-contract-before.json
```

Expected: exit 0；JSON 只含 `checked_at/storages/driver_names/providers`，不含 `addition`、Token、Cookie 或下载链接。

- [ ] **Step 5: 确认没有运行中 Rapid 任务**

先在已登录管理后台确认 Rapid task/batch 列表没有非终态记录，再通过运行中的 `subnotifyhub` 容器对隔离 runtime DB 执行只读双检：

```bash
docker exec subnotifyhub python3 -c 'import collections,json,sqlite3; terminal_tasks={"success","failed","skipped","cancelled","cleaned"}; terminal_batches={"success","partial_success","failed","cancelled"}; conn=sqlite3.connect("file:/data/netdisk_rapid/runtime.db?mode=ro",uri=True); rows=conn.execute("SELECT kind,payload FROM netdisk_rapid_kv WHERE kind IN (\"task\",\"batch\")").fetchall(); active_tasks=collections.Counter(str(json.loads(payload).get("status","")) for kind,payload in rows if kind=="task" and str(json.loads(payload).get("status","")) not in terminal_tasks); active_batches=collections.Counter(str(json.loads(payload).get("status","")) for kind,payload in rows if kind=="batch" and str(json.loads(payload).get("status","")) not in terminal_batches); print(json.dumps({"active_task_statuses":dict(active_tasks),"active_batch_statuses":dict(active_batches)},sort_keys=True)); raise SystemExit(1 if active_tasks or active_batches else 0)'
```

Expected: `active_task_statuses` 和 `active_batch_statuses` 均为 `{}`，exit 0。命令只输出状态计数，不输出 task ID、来源路径、密码或 payload。若容器未运行、数据库不可读或任何状态计数非零，停止迁移；先查明停机原因，或等待任务终态/显式取消并完成清理，不得直接进入 Task 2。

- [ ] **Step 6: 备份 Compose 并停止入口**

```bash
cd /Users/dala/Desktop/emby-orbstack && install -m 600 docker-compose.yaml /tmp/subnotifyhub-powerlist-migration-20260727/docker-compose.before.yaml && docker compose stop emby_notifier && docker compose stop openlist && docker compose ps
```

Expected: `emby_notifier` 和 `openlist` 均不处于 running；其他 emby-orbstack 服务不受影响。

### Task 2: 创建数据副本并切换唯一 Compose 服务

**Files:**
- Create: `/Users/dala/Desktop/emby-orbstack/powerlist_data/`
- Modify: `/Users/dala/Desktop/emby-orbstack/docker-compose.yaml`
- Preserve: `/Users/dala/Desktop/emby-orbstack/openlist_data/`

- [ ] **Step 1: 拒绝覆盖已有副本**

```bash
cd /Users/dala/Desktop/emby-orbstack && test ! -e powerlist_data
```

Expected: exit 0。若目录已存在，停止并人工确认其来源；不得 `rm -rf`、覆盖或 `rsync --delete`。

- [ ] **Step 2: 完整复制停机后的数据目录**

```bash
cd /Users/dala/Desktop/emby-orbstack && mkdir powerlist_data && rsync -a openlist_data/ powerlist_data/ && test -z "$(rsync -ani --delete openlist_data/ powerlist_data/)" && shasum -a 256 openlist_data/data.db powerlist_data/data.db && du -sk openlist_data powerlist_data
```

Expected: dry-run rsync 无输出，两个 `data.db` SHA-256 完全一致；目录大小在文件系统元数据允许的轻微差异内。此时不得重启旧 OpenList。

- [ ] **Step 3: 验证 PowerList 默认运行用户能读写副本**

```bash
cd /Users/dala/Desktop/emby-orbstack && docker run --rm --entrypoint /bin/sh -v "$PWD/powerlist_data:/opt/alist/data" haroldli/alist@sha256:d3933b7155b6bc679f559eda7ae163dc7c09067fd7443206361b871840589ba8 -c 'test -r /opt/alist/data/data.db && test -w /opt/alist/data && touch /opt/alist/data/.snh-write-check && rm /opt/alist/data/.snh-write-check'
```

Expected: exit 0，且副本中不残留 `.snh-write-check`。该命令是短生命周期权限检查，不启动常驻服务。

- [ ] **Step 4: 只修改镜像和数据挂载**

对 `/Users/dala/Desktop/emby-orbstack/docker-compose.yaml` 的 `openlist` service 应用以下精确 diff：

```diff
   openlist:
-    image: openlistteam/openlist:latest
+    image: haroldli/alist@sha256:d3933b7155b6bc679f559eda7ae163dc7c09067fd7443206361b871840589ba8
     container_name: openlist
     restart: unless-stopped
     ports:
       - "5244:5244"
     environment:
       - TZ=Asia/Shanghai
       - UMASK=022
     volumes:
-      - ./openlist_data:/opt/openlist/data
+      - ./powerlist_data:/opt/alist/data
       - ./strm:/media:rw
```

不得重排或修改其他 service。

- [ ] **Step 5: 静态验证 Compose 与单实例约束**

```bash
cd /Users/dala/Desktop/emby-orbstack && docker compose config --quiet && docker compose config --services | awk '$0 == "openlist" {count++} END {exit count == 1 ? 0 : 1}' && docker compose config | sed -n '/^[[:space:]]*openlist:/,/^[[:space:]][[:alnum:]_-]*:/p'
```

Expected: config exit 0，service 列表恰好一个 `openlist`；渲染结果显示固定 PowerList digest、`5244`、`powerlist_data:/opt/alist/data` 和原 `/media`。

### Task 3: 启动 PowerList 并验证 OpenList v4 合同

- [ ] **Step 1: 只启动唯一 `openlist` service**

```bash
cd /Users/dala/Desktop/emby-orbstack && docker compose up -d openlist && docker compose ps openlist
```

Expected: 只有容器名 `openlist` 运行，host port 为 `5244`；不得另起 `powerlist` 容器名。

- [ ] **Step 2: 验证固定镜像与构建身份**

```bash
docker inspect openlist --format 'image={{.Config.Image}} image_id={{.Image}} status={{.State.Status}} mounts={{range .Mounts}}{{.Source}}:{{.Destination}};{{end}}' && docker exec openlist /opt/alist/alist version
```

Expected decisive lines:

```text
image=haroldli/alist@sha256:d3933b7155b6bc679f559eda7ae163dc7c09067fd7443206361b871840589ba8
Commit ID: addd657
Version: v0.0.0
WebVersion: 4.2.3
```

`Version: v0.0.0` 不能作为失败条件；digest、Commit ID 和 API 合同才是准入依据。

- [ ] **Step 3: 查看启动日志但不扩散敏感正文**

```bash
cd /Users/dala/Desktop/emby-orbstack && docker compose logs --no-color --tail=200 openlist > /tmp/subnotifyhub-powerlist-migration-20260727/powerlist-startup.log && if rg -ni 'panic|fatal|migration.*fail|permission denied|database.*locked' /tmp/subnotifyhub-powerlist-migration-20260727/powerlist-startup.log; then exit 1; fi
```

Expected: exit 0 且敏感错误模式无命中。若日志疑似含 token/Cookie/addition，不在聊天或 Git 中粘贴，只本地检查并在清理步骤删除。

- [ ] **Step 4: 对比迁移前 storage 并验证必需 driver**

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub && NETDISK_RAPID_OPENLIST_BASE_URL="$(PYTHONPATH=. .venv/bin/python3.12 -c 'from settings.runtime import get_settings; print(get_settings().NETDISK_RAPID_OPENLIST_BASE_URL or "", end="")')" NETDISK_RAPID_OPENLIST_TOKEN="$(PYTHONPATH=. .venv/bin/python3.12 -c 'from settings.runtime import get_settings; print(get_settings().NETDISK_RAPID_OPENLIST_TOKEN or "", end="")')" PYTHONPATH=. .venv/bin/python3.12 scripts/powerlist_contract_smoke.py verify --baseline /tmp/subnotifyhub-powerlist-migration-20260727/openlist-contract-before.json
```

Expected: exit 0；原 storage 的 `id/driver/mount_path/status` 未丢失；唯一 `115 Open` 为 `work`；driver names 至少包含 `Quark`、`UC`、`BaiduShare2`、`BaiduNetdisk`、`123PanShare`、`189Share`、`189CloudPC`、`ThunderShare`、`ThunderBrowser`、`PikPakShare`、`AliyundriveShare`、`AliyundriveOpen`、`GuangYaPanShare` 和 `GuangYaPan`。

- [ ] **Step 5: 显式执行隔离小文件 copy task 合同**

在 PowerList 中准备一个无敏感路径名、可删除的 50-200 MB 隔离文件，并将两个 shell 变量设置为该文件的绝对挂载路径和隔离 115 目标目录。确认目标目录没有同名文件后运行：

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub && test -n "$POWERLIST_SMOKE_SOURCE" && test -n "$POWERLIST_SMOKE_DESTINATION" && NETDISK_RAPID_OPENLIST_BASE_URL="$(PYTHONPATH=. .venv/bin/python3.12 -c 'from settings.runtime import get_settings; print(get_settings().NETDISK_RAPID_OPENLIST_BASE_URL or "", end="")')" NETDISK_RAPID_OPENLIST_TOKEN="$(PYTHONPATH=. .venv/bin/python3.12 -c 'from settings.runtime import get_settings; print(get_settings().NETDISK_RAPID_OPENLIST_TOKEN or "", end="")')" PYTHONPATH=. .venv/bin/python3.12 scripts/powerlist_contract_smoke.py transfer --source "$POWERLIST_SMOKE_SOURCE" --destination "$POWERLIST_SMOKE_DESTINATION" --exercise-cancel-retry
```

Expected: `list/get/link` 可解析且 link 正文不输出；单个 copy task 经 `info` 可观察，cancel 到终态后 retry 同一 task 并轮询至 succeeded。若文件在 cancel 前已完成，脚本返回非零，换用更大的隔离文件重跑，不把竞态当成通过。随后在 PowerList 后台精确删除本次隔离目标文件，不删除目标目录中的其他内容。

- [ ] **Step 6: 恢复 SubNotifyHub 并验证能力页**

```bash
cd /Users/dala/Desktop/emby-orbstack && docker compose up -d --wait emby_notifier && docker compose ps emby_notifier openlist
```

Expected: `subnotifyhub` health 为 healthy，`openlist` 仍是唯一文件列表容器。管理后台“PowerList（OpenList v4 兼容）”能力页返回九项且状态与实际账号配置一致。

### Task 4: 真实四来源验收、回滚判定和证据清理

**Input Gate:**
- PowerList 后台已配置并启用 `BaiduNetdisk`、`189CloudPC`、`ThunderBrowser`、`GuangYaPan`。
- 本地准备百度、天翼、迅雷、光鸭各一个隔离的 10-200 MB 小文件分享；链接和提取码只在本机输入，不写进计划、日志或聊天。
- PowerList 中四个账号的专用临时目录为空或已记录既有内容，避免把用户文件误认作本次残留。

- [ ] **Step 1: 逐盘执行真实端到端验收**

每个来源严格逐一执行，不并发：

```text
识别链接
-> 浏览根目录和子目录
-> 选择单文件
-> 尝试 115 秒传
-> 未命中时 PowerList copy
-> 115 目标文件存在且大小正确
-> SubNotifyHub 临时分享 storage 已删除
-> provider 账号专用临时目录在驱动延迟窗口后无本次文件
```

只记录 provider、阶段布尔值、文件大小、稳定错误码和 cleanup 状态；不记录真实 URL、密码、token、task body 或下载链接。

- [ ] **Step 2: 验证目录、取消、恢复和特殊边界**

- 百度、天翼、迅雷、光鸭各验证一次子目录钻取和整目录确认。
- 对一个无密码测试分享在传输中取消，确认 task owner 释放且临时 storage 最终删除。
- 重启 SubNotifyHub 后恢复一个无密码 pending task，确认仍走统一 gate/lease/copy。
- 迅雷普通文件不要求 `189CloudPC` 额外预检；隔离的 `.cas` fixture 缺 `189CloudPC` 时必须在 copy 前返回 `OPENLIST_PROVIDER_NOT_CONFIGURED`。
- 同时提交两个同名同大小光鸭小文件，确认第二个任务在第一个完成清理前没有进入 PowerList link/copy 阶段。
- 天翼在延迟删除窗口内重启一次 PowerList，审计账号临时目录残留；只记录风险，不由 SubNotifyHub 扫描删除。

- [ ] **Step 3: 作出发布或回滚判定**

只有以下全部成立才发布：固定 digest/Commit ID 正确、原 storage 与 115 目标正常、九项 capability 正确、四个来源均完成 E2E、无 SubNotifyHub 临时 storage 遗留、日志/API 无敏感信息。任何一项失败立即执行 Step 4，不带病恢复 Rapid 流量。

- [ ] **Step 4: 需要时执行固定 digest 回滚**

先停止入口和 PowerList：

```bash
cd /Users/dala/Desktop/emby-orbstack && docker compose stop emby_notifier && docker compose stop openlist
```

只把 Compose 的两行改回：

```diff
-    image: haroldli/alist@sha256:d3933b7155b6bc679f559eda7ae163dc7c09067fd7443206361b871840589ba8
+    image: openlistteam/openlist@sha256:b1df5cd378dbd0b04f8978afb1e78f2fd19749e9c7a8eedb4d780e9ea6659f8e
@@
-      - ./powerlist_data:/opt/alist/data
+      - ./openlist_data:/opt/openlist/data
```

然后运行：

```bash
cd /Users/dala/Desktop/emby-orbstack && docker compose config --quiet && docker compose up -d openlist && docker compose up -d --wait emby_notifier && docker compose ps openlist emby_notifier
```

随后使用回滚后的服务重新验证原 snapshot：

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub && NETDISK_RAPID_OPENLIST_BASE_URL="$(PYTHONPATH=. .venv/bin/python3.12 -c 'from settings.runtime import get_settings; print(get_settings().NETDISK_RAPID_OPENLIST_BASE_URL or "", end="")')" NETDISK_RAPID_OPENLIST_TOKEN="$(PYTHONPATH=. .venv/bin/python3.12 -c 'from settings.runtime import get_settings; print(get_settings().NETDISK_RAPID_OPENLIST_TOKEN or "", end="")')" PYTHONPATH=. .venv/bin/python3.12 scripts/powerlist_contract_smoke.py verify --baseline /tmp/subnotifyhub-powerlist-migration-20260727/openlist-contract-before.json
```

Expected: 原 OpenList 只打开未迁移的 `openlist_data`，storage snapshot 与 Task 1 基线一致。保留 `powerlist_data` 供故障分析，不删除或交给 OpenList 打开。

- [ ] **Step 5: 成功发布后的保留和清理**

成功时写入本地保留标记，截止前保留 `openlist_data`；Compose before 副本只用于本维护窗口，固定 digest 回滚合同已由本计划和当前 Compose 明确记录：

```bash
cd /Users/dala/Desktop/emby-orbstack && printf 'retain openlist_data through %s for PowerList rollback\n' "$(date -v+14d +%F)" > .powerlist-rollback-retain-until
```

然后清除本轮临时证据：

```bash
rm -rf /tmp/subnotifyhub-powerlist-migration-20260727
```

只删除上述精确 `/tmp` 目录。不得删除 `openlist_data`、`powerlist_data`、Docker 镜像或用户分享文件。最终运行：

```bash
cd /Users/dala/Desktop/项目/SubNotifyHub && git status --short && git diff --check && npm run clean
```

Expected: 仓库没有迁移产生的缓存或未说明改动。

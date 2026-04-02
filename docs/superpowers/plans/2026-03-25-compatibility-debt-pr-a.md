# Compatibility Debt PR-A Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为 `CD-001 / CD-003 / CD-007 / CD-009` 建立可审计的首轮证据链，补齐 owner、目标版本、证据锚点和下一步动作，使兼容治理从“方向正确”进入“可以排期执行”状态。

**Architecture:** 本 PR 只做文档与证据治理，不改运行时代码，不碰协议行为、不碰 schema 逻辑、不删 shim。输出集中到兼容债务文档：主台账继续作为唯一索引，新增 PR-A 证据附录承载 `rg` 命中、真相源说明、验证命令和缺口说明，避免把证据散落在聊天记录和 PR 评论里。

**Tech Stack:** Markdown, rg, Python 3.12, pytest, ruff, existing governance docs and contract tests

---

### Task 1: 建立 PR-A 证据附录骨架

**Files:**
- Create: `docs/compatibility-debt-evidence-pr-a.md`
- Reference: `docs/compatibility-debt-ledger.md`
- Reference: `docs/GOVERNANCE_LEDGER.md`
- Reference: `docs/superpowers/plans/2026-03-25-compatibility-debt-governance.md`

- [ ] **Step 1: 创建 PR-A 证据附录文件**

写入以下结构：

```md
# Compatibility Debt PR-A Evidence

## Scope
- In scope: CD-001, CD-003, CD-007, CD-009
- Out of scope: behavior changes, schema rewrites, shim removal

## CD-001
### Truth Source
### Current Evidence
### Verification
### Gaps Before PR-B

## CD-003
...

## CD-007
...

## CD-009
...
```

- [ ] **Step 2: 明确 PR-A 边界与非目标**

在附录 `Scope` 段补齐：

- 这轮不改任何生产逻辑
- 这轮不新增兼容行为
- 这轮不删除任何 shim / 旧路由 / 旧列
- 这轮只做 evidence + owner + target version + next-action 细化

- [ ] **Step 3: 记录统一证据格式**

在附录顶部写死每条对象必须包含：

- `Truth Source`
- `Files / Anchors`
- `Tests / Commands`
- `Open Questions`
- `Next PR Entry`

- [ ] **Step 4: 保存文件并确认存在**

Run: `test -f docs/compatibility-debt-evidence-pr-a.md`
Expected: exit code `0`

### Task 2: 采集 CD-001 与 CD-003 的协议层证据

**Files:**
- Modify: `docs/compatibility-debt-evidence-pr-a.md`
- Reference: `forward_bridge/routes.py`
- Reference: `forward_bridge/mh_api.py`
- Reference: `forward_bridge/endpoints.py`
- Reference: `forward_bridge/http_client.py`
- Reference: `tests/unit/test_unified_config_api.py`
- Reference: `tests/property/test_unified_config_properties.py`
- Reference: `tests/property/test_forward_properties.py`

- [ ] **Step 1: 抓取 `/api/v1/*` 路径锚点**

Run:

```bash
rg -n "/api/v1|login/access-token|subscribe/" \
  forward_bridge/routes.py forward_bridge/mh_api.py forward_bridge/endpoints.py
```

Expected: 命中 `forward_bridge/routes.py`、`forward_bridge/mh_api.py`、`forward_bridge/endpoints.py` 中的 `v1` 路径定义或拼接点

- [ ] **Step 2: 把 CD-001 的真相源写入附录**

在 `CD-001` 段落里明确：

- 旧 `v1` 路径只是协议入口，不是业务真相
- 真相源应为统一 handler / service / presenter 链路
- 当前缺口是：尚未把每个 `v1` 路由映射到唯一 canonical handler

- [ ] **Step 3: 抓取 CD-003 的动态 facade 证据**

Run:

```bash
rg -n "__getattr__|MEDIAHELP_TOKEN|MediaHelpAuthState|legacy" \
  forward_bridge/http_client.py
```

Expected: 命中 `__getattr__`、legacy 属性名和 `MediaHelpAuthState`

- [ ] **Step 4: 把 CD-003 的真相源写入附录**

在 `CD-003` 段落里明确：

- `forward_bridge.auth_state.MediaHelpAuthState` 是唯一运行时真相
- `forward_bridge.http_client` 只是兼容 facade
- 下一步需要搜索并禁止主干内部直接读 `MEDIAHELP_TOKEN*`

- [ ] **Step 5: 记录当前验证基线**

在附录中登记以下命令：

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_unified_config_api.py \
  tests/property/test_unified_config_properties.py \
  tests/property/test_forward_properties.py
```

Expected: 当前基线应可作为 PR-B 的回归命令

### Task 3: 采集 CD-007 与 CD-009 的存储层证据

**Files:**
- Modify: `docs/compatibility-debt-evidence-pr-a.md`
- Reference: `tg_bot/storage/schema.py`
- Reference: `tg_bot/storage/tables/share_map.py`
- Reference: `services/dedup/stores/scan_store.py`
- Reference: `tests/unit/test_storage_schema_pr5.py`
- Reference: `tests/property/test_cache_signature_properties.py`
- Reference: `tests/unit/test_dedup_scan_store_pr8.py`

- [ ] **Step 1: 抓取 CD-007 的 schema / fallback 证据**

Run:

```bash
rg -n "share_tmdb_map_v2|content_hash|RENAME TO|fallback_upsert|legacy" \
  tg_bot/storage/schema.py tg_bot/storage/tables/share_map.py
```

Expected: 命中多轮迁移、`v2/v3` 签名处理、legacy upsert/fallback 路径

- [ ] **Step 2: 把 CD-007 的真相源写入附录**

在 `CD-007` 段落里明确：

- canonical 模型是 `(share_code, content_hash)` 复合主键 + canonical upsert
- legacy schema / fallback 仍然承担历史库兼容职责
- 当前缺口是：没有“旧 schema 命中率”和“fallback upsert 命中率”观测

- [ ] **Step 3: 抓取 CD-009 的显式列证据**

Run:

```bash
rg -n "duplicate_groups|reclaimable_size|summary_json|json_extract|回填" \
  services/dedup/stores/scan_store.py
```

Expected: 命中显式列定义、自动补列、从 `summary_json` 回填和查询使用点

- [ ] **Step 4: 把 CD-009 的真相源写入附录**

在 `CD-009` 段落里明确：

- `duplicate_groups` / `reclaimable_size` 是查询真相源
- `summary_json` 仅是兼容快照
- 下一步应补 contract，防止新查询回到 JSON 扫描

- [ ] **Step 5: 记录当前验证基线**

在附录中登记以下命令：

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_storage_schema_pr5.py \
  tests/property/test_cache_signature_properties.py \
  tests/unit/test_dedup_scan_store_pr8.py
```

Expected: 当前基线应可作为 PR-C 的回归命令

### Task 4: 回填主台账的 owner / target / evidence link

**Files:**
- Modify: `docs/compatibility-debt-ledger.md`
- Reference: `docs/compatibility-debt-evidence-pr-a.md`

- [ ] **Step 1: 为 CD-001 / CD-003 / CD-007 / CD-009 填充 owner**

把 `负责人` 从 `待定` 改成明确 owner，至少先写角色占位：

- `Forward 协议 owner`
- `Forward 状态 owner`
- `TG 存储 owner`
- `Dedup 存储 owner`

如果当前没有具体名字，先用角色，不要继续留 `待定`

- [ ] **Step 2: 为四条记录补目标版本**

把目标时间从泛化值收敛成更明确的执行窗口，例如：

- `PR-B / 2026-Q2`
- `PR-C / 2026-Q2`
- `v1.8 freeze before removal`

- [ ] **Step 3: 在当前证据列或备注中添加附录链接**

把每条对象都指向 `docs/compatibility-debt-evidence-pr-a.md` 对应小节，例如：

```md
详见 `docs/compatibility-debt-evidence-pr-a.md#cd-001`
```

- [ ] **Step 4: 在“当前结论”区更新下一步入口**

把主台账底部的 `PR-A / PR-B / PR-C` 建议改成：

- `PR-A` 已完成内容
- `PR-B` 入口对象与边界
- `PR-C` 入口对象与边界

- [ ] **Step 5: 检查四条对象是否仍满足状态分类**

Run:

```bash
rg -n "CD-001|CD-003|CD-007|CD-009" docs/compatibility-debt-ledger.md
```

Expected: 四条记录都存在，且状态未被误改成 `removed` 或 `dead-candidate`

### Task 5: 形成 PR-A 交付摘要并做文档校验

**Files:**
- Modify: `docs/compatibility-debt-evidence-pr-a.md`
- Modify: `docs/compatibility-debt-ledger.md`
- Reference: `docs/superpowers/plans/2026-03-25-compatibility-debt-governance.md`

- [ ] **Step 1: 在证据附录末尾添加“Open Questions”**

至少记录以下未决问题：

- `CD-001`：是否已有现成的统一 handler 映射表
- `CD-003`：主干内部是否还有 legacy 属性直接访问
- `CD-007`：是否能拿到历史 SQLite 样本库做真实迁移统计
- `CD-009`：是否已有查询层 contract 可复用

- [ ] **Step 2: 在证据附录末尾添加“Next PR Entry”**

写清：

- `PR-B` 只处理 `CD-001 + CD-003`
- `PR-C` 只处理 `CD-007 + CD-009`

- [ ] **Step 3: 校验文档交叉引用**

Run:

```bash
rg -n "compatibility-debt-evidence-pr-a|CD-001|CD-003|CD-007|CD-009" \
  docs/compatibility-debt-ledger.md docs/compatibility-debt-evidence-pr-a.md
```

Expected: 两个文档都能命中四个对象与证据附录引用

- [ ] **Step 4: 做 Markdown 层面的最小人工复核**

检查：

- 标题层级没有乱套
- 对象编号没有漏
- 每条对象都有 `Truth Source / Evidence / Verification / Gaps`

- [ ] **Step 5: 准备提交**

Run:

```bash
git add docs/compatibility-debt-ledger.md \
  docs/compatibility-debt-evidence-pr-a.md \
  docs/superpowers/plans/2026-03-25-compatibility-debt-pr-a.md
git commit -m "docs: detail compatibility debt PR-A evidence plan"
```

Expected: 仅文档文件进入提交，不夹带运行时代码改动

# Compatibility Debt PR-C Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 收口 `CD-007 + CD-009`，给 `share_tmdb_map` 的 schema / fallback 兼容路径补结构化观测，并把 `scan_store` 的 `summary_json` 边界从“已有单测”升级成“更难回流的 contract + backfill 命中观测”。

**Architecture:** 不删除旧 schema、不删除 fallback、不改分享解析策略；只做三件事：一是给 [tg_bot/storage/tables/share_map.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/storage/tables/share_map.py) 和 [tg_bot/storage/schema.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/tg_bot/storage/schema.py) 增加成功命中观测，让 `legacy fallback / schema rebuild / content_hash backfill` 有据可查；二是给 [services/dedup/stores/scan_store.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/services/dedup/stores/scan_store.py) 增加 `summary_json` 回填命中观测；三是补 contract，锁定 `summary_json` 只能继续承担兼容快照职责，不能重新成为查询过滤主路径。

**Tech Stack:** Python 3.12, SQLite, pytest, ruff, existing storage modules, governance docs

---

### Task 1: 先为 `share_map` 兼容 fallback 写失败测试

**Files:**
- Create: `tests/unit/test_share_map_compatibility_observability_prc.py`
- Reference: `tg_bot/storage/tables/share_map.py`

- [ ] **Step 1: 写 “缺少 share_host 列时触发 current-schema-without-host fallback” 测试**

目标：

- 构造一个缺少 `share_host` 列、但已有 `content_hash` 复合主键的新表形态。
- 直接调用 `upsert_mapping(...)`。
- 断言写入成功。
- 断言记录了一条结构化观测，至少带：
  - `事件="share_tmdb_map_fallback_used"`
  - `fallback_mode="current_schema_without_host"`

- [ ] **Step 2: 跑单测确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_share_map_compatibility_observability_prc.py -k without_host
```

Expected: FAIL，原因是当前还没有成功命中观测

- [ ] **Step 3: 再写 “旧 schema fallback 命中” 测试**

目标：

- 构造只有 `share_code` 主键的旧表结构。
- 调用 `upsert_mapping(...)`。
- 断言 fallback 写入成功。
- 断言记录了：
  - `事件="share_tmdb_map_fallback_used"`
  - `fallback_mode` 属于 `legacy_with_season / legacy_no_season / legacy_minimal` 之一

### Task 2: 再为 `schema.py` 的重建 / backfill 观测写失败测试

**Files:**
- Extend: `tests/unit/test_share_map_compatibility_observability_prc.py`
- Reference: `tg_bot/storage/schema.py`

- [ ] **Step 1: 写 “content_hash backfill 成功时有命中观测” 测试**

目标：

- 构造 `content_hash` 为空、`file_sig` 为 `v2:` 结构的旧记录。
- 调用 `_backfill_share_content_hash(conn)`。
- 断言 `content_hash` 被回填。
- 断言记录了一条结构化观测，至少带：
  - `事件="share_tmdb_map_content_hash_backfilled"`
  - `rows_updated` 或等价字段

- [ ] **Step 2: 写 “share_tmdb_map 重建成功时有命中观测” 测试**

目标：

- 构造只有 `share_code` 单主键的旧表。
- 调用 `_rebuild_share_tmdb_map_if_needed(conn)`。
- 断言主键被升级为 `(share_code, content_hash)`。
- 断言记录了一条结构化观测，至少带：
  - `事件="share_tmdb_map_rebuilt"`
  - `backup_table="share_tmdb_map_bak"` 或等价字段

- [ ] **Step 3: 跑整组 `share_map/schema` 观测测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_share_map_compatibility_observability_prc.py
```

Expected: FAIL，失败点集中在“缺少结构化观测”

### Task 3: 为 `scan_store` 真相边界写失败测试

**Files:**
- Create: `tests/contract/test_scan_store_summary_boundary_prc.py`
- Extend: `tests/unit/test_dedup_scan_store_pr8.py`
- Reference: `services/dedup/stores/scan_store.py`

- [ ] **Step 1: 写 contract，禁止 `scan_store.py` 使用 `json_extract(summary_json, ...)`**

目标：

- 直接读取 [scan_store.py](/Users/dala/Desktop/项目/0322/SubNotifyHub/services/dedup/stores/scan_store.py) 源码。
- 断言源码中不存在 `json_extract(summary_json`。
- 断言 `get_stats` / `get_cleanable_results` / `cleanup_old_records` 不得新增对 `summary_json` 的过滤条件。

- [ ] **Step 2: 写 “summary_json backfill 成功时有命中观测” 测试**

目标：

- 构造 legacy `scan_results` 表。
- 调用 `store.load(...)` 或 `store.list_history()` 触发 `_backfill_summary_query_columns(...)`。
- 断言 `duplicate_groups / reclaimable_size` 回填成功。
- 断言记录了一条结构化观测，至少带：
  - `事件="scan_results_summary_columns_backfilled"`
  - `rows_updated`

- [ ] **Step 3: 跑 `scan_store` 测试确认先红**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_dedup_scan_store_pr8.py \
  tests/contract/test_scan_store_summary_boundary_prc.py
```

Expected: FAIL，失败点集中在“缺少 backfill 观测 / contract 还未覆盖”

### Task 4: 做最小实现

**Files:**
- Modify: `tg_bot/storage/tables/share_map.py`
- Modify: `tg_bot/storage/schema.py`
- Modify: `services/dedup/stores/scan_store.py`

- [ ] **Step 1: 给 `share_map` fallback 路径补结构化观测**

要求：

- 只在 fallback 真命中时记录，别把正常 canonical write 也刷成噪音。
- 至少区分：
  - `current_schema_without_host`
  - `legacy_with_season`
  - `legacy_no_season`
  - `legacy_minimal`

- [ ] **Step 2: 给 `schema.py` 的 `content_hash` backfill / rebuild 成功路径补结构化观测**

要求：

- 成功路径记录命中数量或关键上下文。
- 不改变现有 migration 语义。

- [ ] **Step 3: 给 `scan_store` 的 summary 列回填成功路径补结构化观测**

要求：

- 只在真的产生回填更新时记录。
- 不改变现有显式列优先查询逻辑。

### Task 5: 回填文档与验证

**Files:**
- Modify: `docs/compatibility-debt-evidence-pr-a.md`
- Modify: `docs/compatibility-debt-ledger.md`

- [ ] **Step 1: 回填 `CD-007 / CD-009` 的 PR-C 落地事实**

至少写清：

- `share_tmdb_map` 已补 fallback / rebuild / backfill 命中观测
- `scan_store` 已补 summary 列回填观测与边界 contract

- [ ] **Step 2: 跑 PR-C 最小验证集合**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m pytest -q \
  tests/unit/test_share_map_compatibility_observability_prc.py \
  tests/unit/test_storage_schema_pr5.py \
  tests/property/test_cache_signature_properties.py \
  tests/unit/test_dedup_scan_store_pr8.py \
  tests/contract/test_scan_store_summary_boundary_prc.py \
  tests/contract/test_governance_phase_d_contract.py
```

- [ ] **Step 3: 对改动文件跑定向 ruff**

Run:

```bash
PYTHONPATH=. .venv/bin/python3.12 -m ruff check \
  tg_bot/storage/tables/share_map.py \
  tg_bot/storage/schema.py \
  services/dedup/stores/scan_store.py \
  tests/unit/test_share_map_compatibility_observability_prc.py \
  tests/contract/test_scan_store_summary_boundary_prc.py \
  tests/unit/test_dedup_scan_store_pr8.py
```

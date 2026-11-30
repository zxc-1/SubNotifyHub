-- Crawler SQLite schema (split logical namespaces via ATTACH: crawler/public)

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS public.article (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  tid INTEGER,
  source TEXT NOT NULL,
  title TEXT NOT NULL,
  publish_date TEXT,
  magnet TEXT NOT NULL,
  magnet_hash TEXT,
  preview_images TEXT NOT NULL DEFAULT '[]',
  cover_url TEXT,
  detail_url TEXT,
  size INTEGER,
  section TEXT,
  category TEXT,
  sub_type TEXT,
  number TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS public.uq_article_source_tid
  ON article(source, tid)
  WHERE tid IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS public.uq_article_detail_url
  ON article(detail_url)
  WHERE detail_url IS NOT NULL AND detail_url <> '';

CREATE INDEX IF NOT EXISTS public.idx_article_source_created
  ON article(source, created_at DESC);

CREATE INDEX IF NOT EXISTS public.idx_article_section_created
  ON article(section, created_at DESC);

CREATE INDEX IF NOT EXISTS public.idx_article_category_created
  ON article(category, created_at DESC);

CREATE INDEX IF NOT EXISTS public.idx_article_magnet_hash
  ON article(magnet_hash)
  WHERE magnet_hash IS NOT NULL;

CREATE INDEX IF NOT EXISTS public.idx_article_publish_date
  ON article(publish_date DESC);

-- 海报墙 / 列表默认排序和游标翻页：ORDER BY created_at, id（正反向都能用）
CREATE INDEX IF NOT EXISTS public.idx_article_created_id
  ON article(created_at DESC, id DESC);

-- 板块（section 为空时用 category）：按板块筛选的一页 / 总数、板块下拉的 DISTINCT。
-- 表达式要和 item_query_handlers 里的写法逐字一致，SQLite 才会用它
CREATE INDEX IF NOT EXISTS public.idx_article_board_created
  ON article(COALESCE(NULLIF(section,''), NULLIF(category,'')), created_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS public.article_meta (
  article_id INTEGER PRIMARY KEY REFERENCES article(id) ON DELETE CASCADE,
  raw TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS public.article_flags (
  article_id INTEGER PRIMARY KEY REFERENCES article(id) ON DELETE CASCADE,
  emby INTEGER NOT NULL DEFAULT 0,
  favorite INTEGER NOT NULL DEFAULT 0,
  hidden INTEGER NOT NULL DEFAULT 0,
  manual_status TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS public.idx_article_flags_emby
  ON article_flags(emby);

CREATE VIRTUAL TABLE IF NOT EXISTS public.article_fts USING fts5(
  title,
  section,
  category,
  source,
  content='article',
  content_rowid='id',
  tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS public.article_ai
AFTER INSERT ON article
BEGIN
  INSERT INTO article_fts(rowid, title, section, category, source)
  VALUES (new.id, new.title, new.section, new.category, new.source);
END;

CREATE TRIGGER IF NOT EXISTS public.article_ad
AFTER DELETE ON article
BEGIN
  INSERT INTO article_fts(article_fts, rowid, title, section, category, source)
  VALUES ('delete', old.id, old.title, old.section, old.category, old.source);
END;

CREATE TRIGGER IF NOT EXISTS public.article_au
AFTER UPDATE ON article
BEGIN
  INSERT INTO article_fts(article_fts, rowid, title, section, category, source)
  VALUES ('delete', old.id, old.title, old.section, old.category, old.source);
  INSERT INTO article_fts(rowid, title, section, category, source)
  VALUES (new.id, new.title, new.section, new.category, new.source);
END;

-- 海报墙搜索：trigram 索引支持任意子串（含中文），不再整表 LIKE。外部内容表不存原文，只多出索引本身。
-- 建表、触发器、回填放进同一个事务：触发器生效时索引必须已经回填，否则更新老文章会删一条不存在的索引项。
BEGIN IMMEDIATE;

CREATE VIRTUAL TABLE IF NOT EXISTS public.article_trgm USING fts5(
  title,
  number,
  tid,
  content='article',
  content_rowid='id',
  tokenize='trigram'
);

CREATE TRIGGER IF NOT EXISTS public.article_trgm_ai
AFTER INSERT ON article
BEGIN
  INSERT INTO article_trgm(rowid, title, number, tid)
  VALUES (new.id, new.title, new.number, new.tid);
END;

CREATE TRIGGER IF NOT EXISTS public.article_trgm_ad
AFTER DELETE ON article
BEGIN
  INSERT INTO article_trgm(article_trgm, rowid, title, number, tid)
  VALUES ('delete', old.id, old.title, old.number, old.tid);
END;

-- 只有索引列变了才重写，导入 / 抓取更新别的列时不多花代价
CREATE TRIGGER IF NOT EXISTS public.article_trgm_au
AFTER UPDATE OF title, number, tid ON article
BEGIN
  INSERT INTO article_trgm(article_trgm, rowid, title, number, tid)
  VALUES ('delete', old.id, old.title, old.number, old.tid);
  INSERT INTO article_trgm(rowid, title, number, tid)
  VALUES (new.id, new.title, new.number, new.tid);
END;

-- 老库升级后第一次启动：文章已经在了但索引是空的，回填一次（41.5 万篇约 6 秒）；之后 docsize 非空，这条什么都不做
INSERT INTO public.article_trgm(article_trgm)
SELECT 'rebuild'
WHERE NOT EXISTS (SELECT 1 FROM public.article_trgm_docsize)
  AND EXISTS (SELECT 1 FROM public.article);

COMMIT;

CREATE TABLE IF NOT EXISTS public.crawler_section (
  source TEXT NOT NULL,
  name TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 0,
  sort INTEGER NOT NULL DEFAULT 9999,
  last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (source, name)
);

CREATE INDEX IF NOT EXISTS public.idx_crawler_section_enabled_sort
  ON crawler_section(enabled, sort, name);

CREATE TABLE IF NOT EXISTS public.crawler_section_alias (
  source TEXT NOT NULL DEFAULT '',
  alias_name TEXT NOT NULL,
  canonical_name TEXT NOT NULL,
  PRIMARY KEY (source, alias_name)
);

CREATE TABLE IF NOT EXISTS crawler.crawler_jobs (
  id TEXT PRIMARY KEY,
  queue TEXT NOT NULL,
  source TEXT NOT NULL,
  kind TEXT NOT NULL,
  params TEXT NOT NULL DEFAULT '{}',
  plan_id TEXT,
  run_id TEXT,
  plan_name_snapshot TEXT,
  dedup_key TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  run_after TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  attempt INTEGER NOT NULL DEFAULT 0,
  max_attempt INTEGER NOT NULL DEFAULT 8,
  locked_at TEXT,
  lock_owner TEXT,
  heartbeat_at TEXT,
  progress_done INTEGER NOT NULL DEFAULT 0,
  progress_total INTEGER NOT NULL DEFAULT 0,
  last_error TEXT,
  meta TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS crawler.uq_jobs_dedup_key
  ON crawler_jobs(dedup_key);

CREATE INDEX IF NOT EXISTS crawler.idx_jobs_poll
  ON crawler_jobs(status, run_after, queue);

CREATE INDEX IF NOT EXISTS crawler.idx_jobs_run_status
  ON crawler_jobs(run_id, status, queue, run_after);

CREATE INDEX IF NOT EXISTS crawler.idx_jobs_plan_status
  ON crawler_jobs(plan_id, status, queue, run_after);

CREATE TABLE IF NOT EXISTS crawler.crawler_plans (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  sources TEXT NOT NULL DEFAULT '[]',
  sections TEXT NOT NULL DEFAULT '{}',
  keywords TEXT NOT NULL DEFAULT '[]',
  discover_mode TEXT NOT NULL DEFAULT 'stop_tid',
  page_limit INTEGER NOT NULL DEFAULT 9,
  cron_enabled INTEGER NOT NULL DEFAULT 0,
  cron_expr TEXT NOT NULL DEFAULT '0 3 * * *',
  last_run_at TEXT,
  last_run_summary TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS crawler.idx_plans_enabled
  ON crawler_plans(enabled);

CREATE INDEX IF NOT EXISTS crawler.idx_plans_updated_at
  ON crawler_plans(updated_at DESC);

CREATE TABLE IF NOT EXISTS crawler.crawler_runs (
  id TEXT PRIMARY KEY,
  plan_id TEXT NOT NULL REFERENCES crawler_plans(id) ON DELETE CASCADE,
  plan_name_snapshot TEXT NOT NULL,
  trigger TEXT NOT NULL DEFAULT 'manual',
  scheduled_for TEXT,
  status TEXT NOT NULL DEFAULT 'running',
  summary TEXT NOT NULL DEFAULT '{}',
  trace_id TEXT,
  started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  finished_at TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS crawler.idx_runs_plan_started
  ON crawler_runs(plan_id, started_at DESC);

CREATE INDEX IF NOT EXISTS crawler.idx_runs_status_started
  ON crawler_runs(status, started_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS crawler.uq_runs_plan_scheduled
  ON crawler_runs(plan_id, scheduled_for)
  WHERE scheduled_for IS NOT NULL;

CREATE TABLE IF NOT EXISTS crawler.crawler_source_state (
  source TEXT NOT NULL,
  scope TEXT NOT NULL,
  cursor TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (source, scope)
);

CREATE TABLE IF NOT EXISTS crawler.schema_migrations (
  id TEXT PRIMARY KEY,
  applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS crawler.detail_fetch_attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT,
  job_id TEXT,
  source TEXT NOT NULL,
  external_id TEXT,
  detail_url TEXT,
  step TEXT NOT NULL,
  fetch_url TEXT,
  success INTEGER NOT NULL DEFAULT 0,
  page_state TEXT,
  status INTEGER,
  html_len INTEGER NOT NULL DEFAULT 0,
  magnet_count INTEGER NOT NULL DEFAULT 0,
  magnet_preview TEXT,
  error TEXT,
  fetch_meta TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS crawler.idx_detail_fetch_attempts_job
  ON detail_fetch_attempts(job_id, source);

CREATE INDEX IF NOT EXISTS crawler.idx_detail_fetch_attempts_run
  ON detail_fetch_attempts(run_id, source, created_at);

CREATE TABLE IF NOT EXISTS crawler.crawler_delivery_tasks (
  id TEXT PRIMARY KEY,
  article_id INTEGER NOT NULL,
  deliver_to TEXT NOT NULL,
  magnet TEXT NOT NULL,
  save_path TEXT NOT NULL,
  directory_cid INTEGER CHECK(directory_cid IS NULL OR directory_cid >= 0),
  target_key TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  run_after TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  attempt INTEGER NOT NULL DEFAULT 0,
  max_attempt INTEGER NOT NULL DEFAULT 10,
  locked_at TEXT,
  lock_owner TEXT,
  last_error TEXT,
  meta TEXT NOT NULL DEFAULT '{}',
  remote_kind TEXT,
  remote_backend TEXT,
  remote_task_id TEXT,
  remote_status TEXT,
  remote_progress INTEGER,
  remote_error_code TEXT,
  remote_error_msg TEXT,
  result_paths TEXT,
  next_poll_at TEXT,
  poll_attempts INTEGER NOT NULL DEFAULT 0,
  last_polled_at TEXT,
  submitted_at TEXT,
  finished_at TEXT,
  notified_at TEXT,
  notify_success INTEGER,
  notify_failed INTEGER,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS crawler.idx_delivery_poll
  ON crawler_delivery_tasks(deliver_to, status, run_after);

CREATE INDEX IF NOT EXISTS crawler.idx_delivery_cd2_poll
  ON crawler_delivery_tasks(deliver_to, status, next_poll_at)
  WHERE deliver_to='cd2';

CREATE INDEX IF NOT EXISTS crawler.idx_delivery_article_id
  ON crawler_delivery_tasks(article_id);

CREATE TABLE IF NOT EXISTS crawler.external_metadata_cache (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  provider TEXT NOT NULL,
  number TEXT NOT NULL,
  provider_url TEXT,
  title TEXT,
  release_date TEXT,
  studio TEXT,
  actors_json TEXT NOT NULL DEFAULT '[]',
  tags_json TEXT NOT NULL DEFAULT '[]',
  cover_url TEXT,
  preview_urls_json TEXT NOT NULL DEFAULT '[]',
  summary TEXT,
  rating REAL,
  raw_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'failed' CHECK (status IN ('success', 'failed', 'refreshing')),
  error_message TEXT,
  last_failed_at TEXT,
  fetched_at TEXT,
  expires_at TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS crawler.uq_external_metadata_provider_number
  ON external_metadata_cache(provider, number);

CREATE INDEX IF NOT EXISTS crawler.idx_external_metadata_expires_at
  ON external_metadata_cache(expires_at);

CREATE INDEX IF NOT EXISTS crawler.idx_external_metadata_status_last_failed_at
  ON external_metadata_cache(status, last_failed_at);

CREATE TABLE IF NOT EXISTS crawler.discovered_items (
  key TEXT PRIMARY KEY,
  detail_url TEXT,
  external_id TEXT,
  title TEXT NOT NULL,
  publish_date TEXT,
  source TEXT,
  section TEXT,
  category TEXT,
  preview_images TEXT,
  raw TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'discovered',
  last_error TEXT,
  article_id INTEGER,
  discovered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS crawler.idx_discovered_status
  ON discovered_items(status);

CREATE INDEX IF NOT EXISTS crawler.idx_discovered_updated
  ON discovered_items(updated_at);

CREATE INDEX IF NOT EXISTS crawler.idx_discovered_article_id
  ON discovered_items(article_id)
  WHERE article_id IS NOT NULL;

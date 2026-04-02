-- Crawler SQLite schema (split logical namespaces via ATTACH: crawler/public)

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS public.article (
  tid INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT,
  publish_date TEXT,
  magnet TEXT,
  preview_images TEXT,
  detail_url TEXT,
  size INTEGER,
  section TEXT,
  category TEXT,
  website TEXT,
  create_time TEXT DEFAULT CURRENT_TIMESTAMP,
  update_time TEXT DEFAULT CURRENT_TIMESTAMP,
  sub_type TEXT,
  number INTEGER
);

CREATE UNIQUE INDEX IF NOT EXISTS public.uq_article_detail_url
  ON article(detail_url)
  WHERE detail_url IS NOT NULL AND detail_url <> '';

CREATE UNIQUE INDEX IF NOT EXISTS public.uq_article_website_magnet
  ON article(website, magnet)
  WHERE magnet IS NOT NULL AND magnet <> '';

CREATE INDEX IF NOT EXISTS public.idx_article_create_time
  ON article(create_time);

CREATE INDEX IF NOT EXISTS public.idx_article_section_ctime_desc
  ON article(section, create_time DESC);

CREATE INDEX IF NOT EXISTS public.idx_article_category_ctime_desc
  ON article(category, create_time DESC);

CREATE INDEX IF NOT EXISTS public.idx_article_website_ctime_desc
  ON article(website, create_time DESC);

CREATE TABLE IF NOT EXISTS public.article_meta (
  tid INTEGER PRIMARY KEY REFERENCES article(tid) ON DELETE CASCADE,
  raw TEXT NOT NULL DEFAULT '{}',
  updated_time TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS public.idx_article_meta_updated_time
  ON article_meta(updated_time DESC);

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

CREATE TABLE IF NOT EXISTS crawler.crawler_items (
  id TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  external_id TEXT,
  detail_url TEXT,
  hash TEXT NOT NULL,
  title TEXT,
  publish_time TEXT,
  publish_date TEXT,
  first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  section TEXT,
  category TEXT,
  tags TEXT NOT NULL DEFAULT '[]',
  magnet TEXT,
  magnet_hash TEXT,
  size_mb INTEGER,
  resolution TEXT,
  duration_sec INTEGER,
  code TEXT,
  actors TEXT NOT NULL DEFAULT '[]',
  actors_text TEXT,
  studio TEXT,
  cover_url TEXT,
  cover_path TEXT,
  preview_urls TEXT NOT NULL DEFAULT '[]',
  website TEXT,
  summary TEXT,
  content TEXT,
  author TEXT,
  offline_status TEXT,
  offline_method TEXT,
  offline_job_id TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  ingest_run_id TEXT,
  raw TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS crawler.uq_items_hash
  ON crawler_items(hash);

CREATE UNIQUE INDEX IF NOT EXISTS crawler.uq_items_source_external
  ON crawler_items(source, external_id)
  WHERE external_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS crawler.idx_items_magnet_hash
  ON crawler_items(magnet_hash)
  WHERE magnet_hash IS NOT NULL;

CREATE INDEX IF NOT EXISTS crawler.idx_items_latest
  ON crawler_items(created_at DESC);

CREATE INDEX IF NOT EXISTS crawler.idx_items_source_time
  ON crawler_items(source, publish_time DESC);

CREATE INDEX IF NOT EXISTS crawler.idx_items_section_time
  ON crawler_items(section, publish_time DESC);

CREATE TABLE IF NOT EXISTS crawler.crawler_offline_tasks (
  id TEXT PRIMARY KEY,
  item_id TEXT,
  magnet TEXT NOT NULL,
  save_path TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  run_after TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  attempt INTEGER NOT NULL DEFAULT 0,
  max_attempt INTEGER NOT NULL DEFAULT 10,
  locked_at TEXT,
  lock_owner TEXT,
  last_error TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS crawler.idx_offline_poll
  ON crawler_offline_tasks(status, run_after);

CREATE UNIQUE INDEX IF NOT EXISTS crawler.uq_offline_item_magnet_path
  ON crawler_offline_tasks(item_id, magnet, save_path);

CREATE TABLE IF NOT EXISTS crawler.crawler_source_state (
  source TEXT NOT NULL,
  scope TEXT NOT NULL,
  cursor TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (source, scope)
);

CREATE TABLE IF NOT EXISTS crawler.crawler_subscriptions (
  id TEXT PRIMARY KEY,
  user_key TEXT,
  name TEXT NOT NULL DEFAULT '',
  sub_type TEXT NOT NULL,
  deliver_to TEXT NOT NULL,
  deliver_targets TEXT NOT NULL DEFAULT '["115"]',
  save_paths TEXT NOT NULL DEFAULT '{}',
  save_path TEXT NOT NULL,
  rule TEXT NOT NULL DEFAULT '{}',
  is_enabled INTEGER NOT NULL DEFAULT 1,
  notify_enabled INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS crawler.idx_subs_enabled
  ON crawler_subscriptions(is_enabled, deliver_to);

CREATE TABLE IF NOT EXISTS crawler.crawler_subscription_state (
  subscription_id TEXT PRIMARY KEY REFERENCES crawler_subscriptions(id) ON DELETE CASCADE,
  last_seen_updated_at TEXT,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS crawler.crawler_subscription_scans (
  id TEXT PRIMARY KEY,
  trigger TEXT NOT NULL DEFAULT 'cron',
  status TEXT NOT NULL DEFAULT 'running',
  subscription_id TEXT REFERENCES crawler_subscriptions(id) ON DELETE SET NULL,
  started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  finished_at TEXT,
  summary TEXT NOT NULL DEFAULT '{}',
  trace_id TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS crawler.idx_sub_scans_started
  ON crawler_subscription_scans(started_at DESC);

CREATE INDEX IF NOT EXISTS crawler.idx_sub_scans_status_started
  ON crawler_subscription_scans(status, started_at DESC);

CREATE INDEX IF NOT EXISTS crawler.idx_sub_scans_subscription_started
  ON crawler_subscription_scans(subscription_id, started_at DESC)
  WHERE subscription_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS crawler.crawler_delivery_tasks (
  id TEXT PRIMARY KEY,
  subscription_id TEXT REFERENCES crawler_subscriptions(id) ON DELETE SET NULL,
  scan_id TEXT REFERENCES crawler_subscription_scans(id) ON DELETE SET NULL,
  item_id TEXT NOT NULL,
  deliver_to TEXT NOT NULL,
  magnet TEXT NOT NULL,
  save_path TEXT NOT NULL,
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

CREATE INDEX IF NOT EXISTS crawler.idx_delivery_scan_id
  ON crawler_delivery_tasks(scan_id)
  WHERE scan_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS crawler.uq_delivery_item_target_path
  ON crawler_delivery_tasks(item_id, deliver_to, save_path);

CREATE TABLE IF NOT EXISTS crawler.discovered_items (
  key TEXT PRIMARY KEY,
  detail_url TEXT,
  external_id TEXT,
  title TEXT NOT NULL,
  publish_date TEXT,
  website TEXT,
  section TEXT,
  category TEXT,
  preview_images TEXT,
  raw TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'discovered',
  last_error TEXT,
  tid INTEGER,
  discovered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS crawler.idx_discovered_status
  ON discovered_items(status);

CREATE INDEX IF NOT EXISTS crawler.idx_discovered_updated
  ON discovered_items(updated_at);

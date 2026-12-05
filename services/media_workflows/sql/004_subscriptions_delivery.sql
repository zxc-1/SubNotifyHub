CREATE TABLE mw_subscriptions (
    subscription_id TEXT PRIMARY KEY,
    owner_key TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_origin TEXT NOT NULL CHECK (created_origin IN ('admin_api','tg','forward','rex','hotlist','scheduler','import','system')),
    media_type TEXT NOT NULL CHECK (media_type IN ('movie','tv')),
    tmdb_id INTEGER NOT NULL CHECK (tmdb_id > 0),
    title TEXT NOT NULL,
    display_name TEXT,
    binding_id TEXT NOT NULL REFERENCES mw_bindings(binding_id),
    target_root_id TEXT NOT NULL,
    variant TEXT NOT NULL DEFAULT 'default',
    -- selection_json 包含规范化的逐季 episode_ranges。
    selection_json TEXT NOT NULL CHECK (json_valid(selection_json)),
    policy_json TEXT NOT NULL CHECK (json_valid(policy_json)),
    manual_sources_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(manual_sources_json)),
    strm_profile_id TEXT REFERENCES mw_strm_profiles(profile_id),
    lifecycle TEXT NOT NULL CHECK (lifecycle IN ('active','paused','archived')),
    completion TEXT NOT NULL CHECK (completion IN ('unknown','incomplete','complete')),
    revision INTEGER NOT NULL DEFAULT 1,
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL,
    UNIQUE(owner_key,media_type,tmdb_id,binding_id,target_root_id,variant)
);
CREATE TABLE mw_subscription_items (
    subscription_id TEXT NOT NULL REFERENCES mw_subscriptions(subscription_id),
    season INTEGER NOT NULL,
    episode INTEGER NOT NULL,
    expected_air_at_ms INTEGER,
    acquisition_state TEXT NOT NULL CHECK (acquisition_state IN ('wanted','waiting','verified','unknown')),
    artifact_state TEXT NOT NULL CHECK (artifact_state IN ('not_requested','pending','committed','failed')),
    binding_id TEXT,
    file_id TEXT,
    artifact_id TEXT REFERENCES mw_artifacts(artifact_id),
    verified_at_ms INTEGER,
    PRIMARY KEY(subscription_id,season,episode),
    CHECK ((binding_id IS NULL) = (file_id IS NULL)),
    FOREIGN KEY(binding_id,file_id) REFERENCES mw_cloud_files(binding_id,file_id)
);
CREATE TABLE mw_schedules (
    schedule_id TEXT PRIMARY KEY,
    subject_type TEXT NOT NULL CHECK (subject_type IN ('subscription','strm_profile')),
    subject_id TEXT NOT NULL,
    cron TEXT NOT NULL,
    timezone TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK (enabled IN (0,1)),
    next_run_at_ms INTEGER NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    UNIQUE(subject_type,subject_id)
);
CREATE TABLE mw_schedule_occurrences (
    schedule_id TEXT NOT NULL REFERENCES mw_schedules(schedule_id),
    due_at_ms INTEGER NOT NULL,
    job_id TEXT NOT NULL REFERENCES mw_jobs(job_id),
    coalesced_count INTEGER NOT NULL DEFAULT 1 CHECK (coalesced_count > 0),
    PRIMARY KEY(schedule_id,due_at_ms)
);
CREATE TABLE mw_external_tasks (
    operation_key TEXT PRIMARY KEY REFERENCES mw_operation_receipts(operation_key),
    engine TEXT NOT NULL CHECK (engine IN ('rapid','pan115_receive','pan115_offline')),
    external_task_id TEXT,
    state TEXT NOT NULL,
    observed_at_ms INTEGER NOT NULL,
    receipt_json TEXT CHECK (receipt_json IS NULL OR json_valid(receipt_json)),
    -- pan115_offline 的外部 ID 使用 binding_id+infohash 的规范键，避免不同账号碰撞。
    UNIQUE(engine,external_task_id)
);
CREATE TABLE mw_outbox (
    event_id TEXT PRIMARY KEY,
    -- 管理事件可以没有 Job；source_event_id 总是指向同事务写入的业务事件。
    source_event_id INTEGER NOT NULL REFERENCES mw_job_events(event_id),
    job_id TEXT REFERENCES mw_jobs(job_id),
    subscription_id TEXT REFERENCES mw_subscriptions(subscription_id),
    owner_key TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('emby.refresh','notify')),
    dedupe_key TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    state TEXT NOT NULL CHECK (state IN ('pending','dispatching','sent','partial_success','unknown','failed','skipped')),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    dispatch_epoch INTEGER NOT NULL DEFAULT 0 CHECK (dispatch_epoch >= 0),
    lease_owner TEXT,
    lease_until_ms INTEGER,
    available_at_ms INTEGER NOT NULL,
    receipt_json TEXT CHECK (receipt_json IS NULL OR json_valid(receipt_json)),
    error_code TEXT,
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL,
    CHECK (state <> 'dispatching' OR (lease_owner IS NOT NULL AND lease_until_ms IS NOT NULL)),
    CHECK (state NOT IN ('sent','partial_success') OR receipt_json IS NOT NULL),
    UNIQUE(source_event_id,kind)
);
CREATE INDEX mw_outbox_pending ON mw_outbox(state,available_at_ms);
CREATE TABLE mw_legacy_links (
    source_instance_id TEXT NOT NULL,
    entity_kind TEXT NOT NULL CHECK (entity_kind IN ('subscription','strm_profile','artifact')),
    external_id TEXT NOT NULL,
    local_id TEXT NOT NULL,
    payload_digest TEXT NOT NULL,
    imported_at_ms INTEGER NOT NULL,
    PRIMARY KEY(source_instance_id,entity_kind,external_id)
);

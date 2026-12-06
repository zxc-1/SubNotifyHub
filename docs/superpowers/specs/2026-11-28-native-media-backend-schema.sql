-- 2026-12-06 起作废：运行时结构以 services/media_workflows/sql/001_baseline.sql 为准（导入表和接管取值已删）。
-- 2026-11-28: 后端计划的最终目标 schema，非运行时迁移入口。
-- 只允许在内存/临时数据库验证本文；生产执行前按 AGENTS.md 单独确认。
-- 实施时按下方 001~004 分为不可修改的增量迁移，并保存 SQL checksum。
PRAGMA foreign_keys = ON;

-- 001_core: T01/T02/T03
CREATE TABLE mw_schema_versions (
    version INTEGER PRIMARY KEY,
    checksum TEXT NOT NULL,
    applied_at_ms INTEGER NOT NULL
);
CREATE TABLE mw_config_versions (
    revision INTEGER PRIMARY KEY CHECK (revision > 0),
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    created_by TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL
);
CREATE TABLE mw_runtime_control (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    -- 初始化一次；backend identity = native:<runtime_instance_id>，重启不重新生成。
    runtime_instance_id TEXT NOT NULL UNIQUE CHECK (length(runtime_instance_id) > 0),
    active_config_revision INTEGER NOT NULL REFERENCES mw_config_versions(revision),
    queue_paused INTEGER NOT NULL DEFAULT 0 CHECK (queue_paused IN (0,1)),
    scheduler_paused INTEGER NOT NULL DEFAULT 0 CHECK (scheduler_paused IN (0,1)),
    events_pruned_through_id INTEGER NOT NULL DEFAULT 0 CHECK (events_pruned_through_id >= 0),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0)
);
CREATE TABLE mw_bindings (
    binding_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL CHECK (provider_id = 'pan115'),
    principal_digest TEXT NOT NULL,
    credential_ref TEXT NOT NULL,
    credential_revision INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL CHECK (state IN ('verified','unavailable','identity_changed','retired')),
    verified_at_ms INTEGER,
    created_at_ms INTEGER NOT NULL,
    UNIQUE(provider_id, principal_digest)
);
CREATE TABLE mw_jobs (
    job_id TEXT PRIMARY KEY,
    parent_job_id TEXT REFERENCES mw_jobs(job_id),
    kind TEXT NOT NULL,
    subject_ref TEXT NOT NULL,
    -- owner_key 是媒体库 scope；v1 由服务端赋 library:default，不是入口用户名。
    owner_key TEXT NOT NULL,
    actor_key TEXT NOT NULL CHECK (length(actor_key) > 0),
    origin TEXT NOT NULL CHECK (origin IN ('admin_api','tg','forward','rex','hotlist','scheduler','import','system')),
    request_id TEXT NOT NULL,
    trace_id TEXT NOT NULL CHECK (length(trace_id) > 0),
    parent_trace_id TEXT,
    parent_span_id TEXT,
    backend_instance_id TEXT NOT NULL,
    dedupe_key TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN (
        'queued','running','waiting_retry','waiting_external','waiting_review',
        'reconciling','cancel_requested','succeeded','partial_success','failed','cancelled'
    )),
    priority INTEGER NOT NULL DEFAULT 50 CHECK (priority BETWEEN 0 AND 100),
    attempt_no INTEGER NOT NULL DEFAULT 1 CHECK (attempt_no > 0),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    config_revision INTEGER NOT NULL REFERENCES mw_config_versions(revision),
    input_json TEXT NOT NULL CHECK (json_valid(input_json)),
    config_snapshot_json TEXT NOT NULL CHECK (json_valid(config_snapshot_json)),
    result_json TEXT CHECK (result_json IS NULL OR json_valid(result_json)),
    error_code TEXT,
    error_message TEXT,
    available_at_ms INTEGER NOT NULL,
    lease_owner TEXT,
    lease_epoch INTEGER NOT NULL DEFAULT 0 CHECK (lease_epoch >= 0),
    lease_until_ms INTEGER,
    cancel_requested_at_ms INTEGER,
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL,
    finished_at_ms INTEGER,
    CHECK (state <> 'running' OR (lease_owner IS NOT NULL AND lease_until_ms IS NOT NULL)),
    UNIQUE(kind,dedupe_key)
);
CREATE INDEX mw_jobs_claim ON mw_jobs(state,available_at_ms,priority DESC,created_at_ms,job_id);
CREATE INDEX mw_jobs_owner ON mw_jobs(owner_key,created_at_ms DESC,job_id);
CREATE INDEX mw_jobs_trace ON mw_jobs(trace_id,job_id);
CREATE UNIQUE INDEX mw_one_active_subscription_run ON mw_jobs(subject_ref)
    WHERE kind = 'subscription.run'
      AND state IN ('queued','running','waiting_retry','waiting_external','waiting_review','reconciling','cancel_requested');
CREATE TABLE mw_job_attempts (
    job_id TEXT NOT NULL REFERENCES mw_jobs(job_id),
    attempt_no INTEGER NOT NULL,
    span_id TEXT NOT NULL,
    timeout_seconds INTEGER NOT NULL CHECK (timeout_seconds > 0),
    active_elapsed_ms INTEGER NOT NULL DEFAULT 0 CHECK (active_elapsed_ms >= 0),
    -- 最近一次占槽计量点，让出槽或重启恢复时清空。
    active_since_ms INTEGER CHECK (active_since_ms IS NULL OR active_since_ms >= 0),
    trigger_context_json TEXT NOT NULL CHECK (json_valid(trigger_context_json)),
    started_at_ms INTEGER,
    finished_at_ms INTEGER,
    outcome TEXT,
    error_code TEXT,
    PRIMARY KEY(job_id,attempt_no)
);
CREATE TABLE mw_job_steps (
    job_id TEXT NOT NULL REFERENCES mw_jobs(job_id),
    step_key TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
    state TEXT NOT NULL CHECK (state IN ('pending','running','waiting','confirmed','failed','skipped','unknown')),
    checkpoint_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(checkpoint_json)),
    processed INTEGER NOT NULL DEFAULT 0 CHECK (processed >= 0),
    total INTEGER CHECK (total IS NULL OR total >= 0),
    error_code TEXT,
    updated_at_ms INTEGER NOT NULL,
    PRIMARY KEY(job_id,step_key),
    UNIQUE(job_id,ordinal)
);
CREATE TABLE mw_job_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT REFERENCES mw_jobs(job_id),
    subscription_id TEXT REFERENCES mw_subscriptions(subscription_id),
    owner_key TEXT NOT NULL,
    actor_key TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('admin_api','tg','forward','rex','hotlist','scheduler','import','system')),
    request_id TEXT NOT NULL,
    trace_id TEXT NOT NULL,
    backend_instance_id TEXT NOT NULL,
    attempt_no INTEGER CHECK (attempt_no IS NULL OR attempt_no > 0),
    step_key TEXT,
    operation_key TEXT,
    event_type TEXT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('INFO','WARNING','ERROR')),
    code TEXT,
    payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
    created_at_ms INTEGER NOT NULL
);
CREATE INDEX mw_job_events_job ON mw_job_events(job_id,event_id);
CREATE INDEX mw_job_events_filter ON mw_job_events(owner_key,level,code,event_id);
CREATE INDEX mw_job_events_trace ON mw_job_events(trace_id,event_id);
CREATE TABLE mw_idempotency (
    actor_key TEXT NOT NULL,
    operation TEXT NOT NULL,
    request_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('reserved','completed')),
    response_status INTEGER,
    response_json TEXT CHECK (response_json IS NULL OR json_valid(response_json)),
    job_id TEXT REFERENCES mw_jobs(job_id),
    created_at_ms INTEGER NOT NULL,
    expires_at_ms INTEGER,
    PRIMARY KEY(actor_key,operation,request_key)
);
CREATE TABLE mw_operation_receipts (
    operation_key TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES mw_jobs(job_id),
    step_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    binding_id TEXT REFERENCES mw_bindings(binding_id),
    state TEXT NOT NULL CHECK (state IN ('prepared','dispatched','confirmed','unknown','rejected')),
    request_digest TEXT NOT NULL,
    intent_json TEXT NOT NULL CHECK (json_valid(intent_json)),
    receipt_json TEXT CHECK (receipt_json IS NULL OR json_valid(receipt_json)),
    updated_at_ms INTEGER NOT NULL,
    FOREIGN KEY(job_id,step_key) REFERENCES mw_job_steps(job_id,step_key)
);
CREATE TABLE mw_secrets (
    secret_ref TEXT PRIMARY KEY,
    purpose TEXT NOT NULL CHECK (purpose IN ('share_access','playback_grant','legacy_strm_backup','search_credential','telegram_user_session')),
    ciphertext_json TEXT NOT NULL CHECK (json_valid(ciphertext_json)),
    key_id TEXT NOT NULL,
    owner_ref TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    expires_at_ms INTEGER
);

-- 002_library_strm: T04/T05/T06/T07
CREATE TABLE mw_cloud_files (
    binding_id TEXT NOT NULL REFERENCES mw_bindings(binding_id),
    file_id TEXT NOT NULL,
    parent_id TEXT NOT NULL,
    name TEXT NOT NULL,
    is_dir INTEGER NOT NULL CHECK (is_dir IN (0,1)),
    size INTEGER NOT NULL CHECK (size >= 0),
    sha1 TEXT,
    pickcode TEXT,
    modified_at_ms INTEGER,
    verified_at_ms INTEGER,
    state TEXT NOT NULL DEFAULT 'present' CHECK (state IN ('present','missing','unknown')),
    PRIMARY KEY(binding_id,file_id)
);
CREATE INDEX mw_cloud_parent ON mw_cloud_files(binding_id,parent_id,file_id);
CREATE TABLE mw_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES mw_jobs(job_id),
    binding_id TEXT NOT NULL REFERENCES mw_bindings(binding_id),
    root_id TEXT NOT NULL,
    scope_json TEXT NOT NULL CHECK (json_valid(scope_json)),
    state TEXT NOT NULL CHECK (state IN ('scanning','complete','incomplete','cancelled')),
    revision INTEGER NOT NULL DEFAULT 1,
    discovered_files INTEGER NOT NULL DEFAULT 0,
    discovered_dirs INTEGER NOT NULL DEFAULT 0,
    failure_count INTEGER NOT NULL DEFAULT 0,
    created_at_ms INTEGER NOT NULL,
    finished_at_ms INTEGER,
    UNIQUE(snapshot_id,binding_id)
);
CREATE TABLE mw_scan_cursors (
    snapshot_id TEXT NOT NULL REFERENCES mw_snapshots(snapshot_id),
    parent_id TEXT NOT NULL,
    cursor TEXT,
    state TEXT NOT NULL CHECK (state IN ('pending','running','complete','failed')),
    revision INTEGER NOT NULL DEFAULT 1,
    observed_count INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    PRIMARY KEY(snapshot_id,parent_id)
);
CREATE TABLE mw_snapshot_entries (
    snapshot_id TEXT NOT NULL REFERENCES mw_snapshots(snapshot_id),
    binding_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    metadata_json TEXT NOT NULL CHECK (json_valid(metadata_json)),
    PRIMARY KEY(snapshot_id,file_id),
    FOREIGN KEY(snapshot_id,binding_id) REFERENCES mw_snapshots(snapshot_id,binding_id),
    FOREIGN KEY(binding_id,file_id) REFERENCES mw_cloud_files(binding_id,file_id)
);
CREATE TABLE mw_strm_profiles (
    profile_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    binding_id TEXT NOT NULL REFERENCES mw_bindings(binding_id),
    cloud_root_id TEXT NOT NULL,
    output_root TEXT NOT NULL,
    mode TEXT NOT NULL CHECK (mode IN ('raw','organized')),
    -- options 保存 mapping_set_id、min_file_size_bytes、analysis_ref、时限与收尾开关。
    options_json TEXT NOT NULL CHECK (json_valid(options_json)),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
    revision INTEGER NOT NULL DEFAULT 1,
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL,
    archived_at_ms INTEGER,
    CHECK (archived_at_ms IS NULL OR enabled = 0),
    UNIQUE(profile_id,binding_id)
);
CREATE TABLE mw_artifacts (
    artifact_id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES mw_strm_profiles(profile_id),
    binding_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    absolute_path TEXT NOT NULL,
    path_key TEXT NOT NULL UNIQUE,
    content_sha256 TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('planned','writing','committed','missing','conflict','revoked')),
    operation_key TEXT NOT NULL REFERENCES mw_operation_receipts(operation_key),
    revision INTEGER NOT NULL DEFAULT 1,
    committed_at_ms INTEGER,
    UNIQUE(profile_id,binding_id,file_id),
    UNIQUE(profile_id,relative_path),
    FOREIGN KEY(profile_id,binding_id) REFERENCES mw_strm_profiles(profile_id,binding_id),
    FOREIGN KEY(binding_id,file_id) REFERENCES mw_cloud_files(binding_id,file_id)
);
CREATE TABLE mw_playback_grants (
    grant_id TEXT PRIMARY KEY,
    artifact_id TEXT NOT NULL REFERENCES mw_artifacts(artifact_id),
    token_hash TEXT NOT NULL UNIQUE,
    secret_ref TEXT NOT NULL REFERENCES mw_secrets(secret_ref),
    expires_at_ms INTEGER,
    revoked_at_ms INTEGER,
    created_at_ms INTEGER NOT NULL
);

-- 003_analysis_organization: T08/T09
CREATE TABLE mw_analyses (
    analysis_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES mw_jobs(job_id),
    snapshot_id TEXT NOT NULL REFERENCES mw_snapshots(snapshot_id),
    state TEXT NOT NULL CHECK (state IN ('pending','running','complete','failed')),
    revision INTEGER NOT NULL DEFAULT 1,
    confirmed_revision INTEGER CHECK (confirmed_revision IS NULL OR (state = 'complete' AND confirmed_revision = revision)),
    summary_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(summary_json)),
    created_at_ms INTEGER NOT NULL
);
CREATE TABLE mw_media_matches (
    match_id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL REFERENCES mw_analyses(analysis_id),
    binding_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    group_key TEXT NOT NULL,
    media_type TEXT CHECK (media_type IS NULL OR media_type IN ('movie','tv')),
    tmdb_id INTEGER CHECK (tmdb_id IS NULL OR tmdb_id > 0),
    episodes_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(episodes_json)),
    evidence_json TEXT NOT NULL CHECK (json_valid(evidence_json)),
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    decision TEXT NOT NULL CHECK (decision IN ('auto','manual','review','ignored')),
    revision INTEGER NOT NULL DEFAULT 1,
    UNIQUE(analysis_id,binding_id,file_id),
    FOREIGN KEY(binding_id,file_id) REFERENCES mw_cloud_files(binding_id,file_id)
);
CREATE INDEX mw_matches_group ON mw_media_matches(analysis_id,group_key,match_id);
CREATE TABLE mw_episode_files (
    binding_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    media_type TEXT NOT NULL CHECK (media_type IN ('movie','tv')),
    tmdb_id INTEGER NOT NULL CHECK (tmdb_id > 0),
    season INTEGER NOT NULL,
    episode INTEGER NOT NULL,
    match_id TEXT REFERENCES mw_media_matches(match_id),
    verified_at_ms INTEGER NOT NULL,
    CHECK ((media_type = 'movie' AND season = -1 AND episode = -1)
        OR (media_type = 'tv' AND season >= 0 AND episode >= 1)),
    PRIMARY KEY(binding_id,file_id,media_type,tmdb_id,season,episode),
    FOREIGN KEY(binding_id,file_id) REFERENCES mw_cloud_files(binding_id,file_id)
);
CREATE INDEX mw_episode_lookup ON mw_episode_files(binding_id,media_type,tmdb_id,season,episode);
CREATE TABLE mw_plans (
    plan_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('organize','strm','strm_cleanup','strm_adopt','share_receive')),
    job_id TEXT NOT NULL REFERENCES mw_jobs(job_id),
    analysis_id TEXT REFERENCES mw_analyses(analysis_id),
    snapshot_id TEXT REFERENCES mw_snapshots(snapshot_id),
    binding_id TEXT NOT NULL REFERENCES mw_bindings(binding_id),
    config_revision INTEGER NOT NULL REFERENCES mw_config_versions(revision),
    input_json TEXT NOT NULL CHECK (json_valid(input_json)),
    revision INTEGER NOT NULL DEFAULT 1,
    -- 分享清单引用 share.analyze 的 Job，不能把分享内 file_id 当自有盘外键。
    share_analysis_job_id TEXT REFERENCES mw_jobs(job_id),
    digest TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('building','ready','executing','complete','partial','stale','cancelled')),
    expires_at_ms INTEGER NOT NULL,
    created_at_ms INTEGER NOT NULL,
    CHECK ((kind = 'share_receive') = (share_analysis_job_id IS NOT NULL)),
    CHECK (kind <> 'share_receive' OR (snapshot_id IS NULL AND analysis_id IS NULL))
);
CREATE TABLE mw_plan_actions (
    plan_id TEXT NOT NULL REFERENCES mw_plans(plan_id),
    action_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('mkdir','rename','move','copy','receive','write_strm','relocate_strm','adopt_strm','remove_strm','skip')),
    depends_on_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(depends_on_json)),
    before_json TEXT NOT NULL CHECK (json_valid(before_json)),
    after_json TEXT NOT NULL CHECK (json_valid(after_json)),
    operation_key TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK (state IN ('pending','dispatched','confirmed','failed','unknown','skipped')),
    error_code TEXT,
    PRIMARY KEY(plan_id,action_id),
    UNIQUE(plan_id,ordinal)
);

-- 004_subscriptions_delivery: T10~T15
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

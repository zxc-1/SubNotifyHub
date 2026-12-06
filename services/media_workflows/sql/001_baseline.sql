-- 原生媒体库的基线结构：2026-12-06 由开发期的 001–019 合成，去掉了 MediaHelp 导入表和旧 STRM 接管的取值。
-- 已经发布的迁移文件不要再改：结构有变化就新增 002_*.sql，服务启动时会先备份再自动执行。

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
    provider_id TEXT NOT NULL CHECK (provider_id IN ('pan115','quark','uc','cloud189')),
    principal_digest TEXT NOT NULL,
    credential_ref TEXT NOT NULL,
    credential_revision INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL CHECK (state IN ('verified','unavailable','identity_changed','retired')),
    verified_at_ms INTEGER,
    created_at_ms INTEGER NOT NULL,
    UNIQUE(provider_id, principal_digest)
);

CREATE TABLE mw_secrets (
    secret_ref TEXT PRIMARY KEY,
    purpose TEXT NOT NULL CHECK (purpose IN ('share_access','playback_grant','legacy_strm_backup','search_credential','telegram_user_session','recycle_password')),
    ciphertext_json TEXT NOT NULL CHECK (json_valid(ciphertext_json)),
    key_id TEXT NOT NULL,
    owner_ref TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    expires_at_ms INTEGER
);

CREATE TABLE mw_jobs (
    job_id TEXT PRIMARY KEY,
    parent_job_id TEXT REFERENCES mw_jobs(job_id),
    kind TEXT NOT NULL,
    subject_ref TEXT NOT NULL,
    -- owner_key 是媒体库 scope；v1 由服务端赋 library:default，不是入口用户名。
    owner_key TEXT NOT NULL,
    actor_key TEXT NOT NULL CHECK (length(actor_key) > 0),
    origin TEXT NOT NULL CHECK (origin IN ('admin_api','tg','forward','rex','hotlist','scheduler','system')),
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
    origin TEXT NOT NULL CHECK (origin IN ('admin_api','tg','forward','rex','hotlist','scheduler','system')),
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

CREATE TABLE mw_cloud_accounts (
    binding_id TEXT PRIMARY KEY REFERENCES mw_bindings(binding_id),
    name TEXT NOT NULL CHECK (length(name)>0),
    credential_source TEXT NOT NULL CHECK (credential_source='settings:CLOUD115_COOKIE' OR credential_source GLOB 'netdisk:?*'),
    default_root_id TEXT NOT NULL DEFAULT '0',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision>0),
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL,
    deleted_at_ms INTEGER
);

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

CREATE TABLE mw_plans (
    plan_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('organize','strm','strm_cleanup','share_receive')),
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
    kind TEXT NOT NULL CHECK (kind IN ('mkdir','rename','move','copy','receive','write_strm','relocate_strm','remove_strm','skip')),
    depends_on_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(depends_on_json)),
    before_json TEXT NOT NULL CHECK (json_valid(before_json)),
    after_json TEXT NOT NULL CHECK (json_valid(after_json)),
    operation_key TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL CHECK (state IN ('pending','dispatched','confirmed','failed','unknown','skipped')),
    error_code TEXT,
    PRIMARY KEY(plan_id,action_id),
    UNIQUE(plan_id,ordinal)
);

CREATE TABLE mw_subscriptions (
    subscription_id TEXT PRIMARY KEY,
    owner_key TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_origin TEXT NOT NULL CHECK (created_origin IN ('admin_api','tg','forward','rex','hotlist','scheduler','system')),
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
    last_saved_at_ms INTEGER,
    poster_path TEXT CHECK (poster_path IS NULL OR (substr(poster_path,1,1)='/' AND length(poster_path) BETWEEN 2 AND 200)),
    backdrop_path TEXT CHECK (backdrop_path IS NULL OR (substr(backdrop_path,1,1)='/' AND length(backdrop_path) BETWEEN 2 AND 200)),
    year INTEGER CHECK (year IS NULL OR year BETWEEN 1800 AND 9999),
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

CREATE TABLE mw_schedules (
    schedule_id TEXT PRIMARY KEY,
    subject_type TEXT NOT NULL CHECK (subject_type IN ('subscription','strm_profile','telegram_command','automation','playback_cleanup','strm_task','maintenance_task')),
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

CREATE TABLE mw_telegram_command_tasks (
    task_id TEXT PRIMARY KEY,
    schedule_id TEXT NOT NULL UNIQUE REFERENCES mw_schedules(schedule_id),
    definition_json TEXT NOT NULL CHECK (json_valid(definition_json)),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1))
);

CREATE TABLE mw_automation_tasks (
    task_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('auto_save','organize')),
    schedule_id TEXT NOT NULL UNIQUE REFERENCES mw_schedules(schedule_id),
    definition_json TEXT NOT NULL CHECK (json_valid(definition_json)),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1))
);

CREATE TABLE mw_automation_files (
    task_id TEXT NOT NULL REFERENCES mw_automation_tasks(task_id),
    source_key TEXT NOT NULL,
    binding_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    metadata_json TEXT NOT NULL CHECK (json_valid(metadata_json)),
    PRIMARY KEY(task_id,source_key),
    FOREIGN KEY(binding_id,file_id) REFERENCES mw_cloud_files(binding_id,file_id)
);

CREATE TABLE mw_subscription_deliveries (
    subscription_id TEXT NOT NULL REFERENCES mw_subscriptions(subscription_id),
    season INTEGER NOT NULL,
    episode INTEGER NOT NULL,
    binding_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    identity_json TEXT NOT NULL CHECK(json_valid(identity_json)),
    artifact_id TEXT REFERENCES mw_artifacts(artifact_id),
    saved_at_ms INTEGER NOT NULL,
    PRIMARY KEY(subscription_id,season,episode,binding_id,file_id),
    FOREIGN KEY(binding_id,file_id) REFERENCES mw_cloud_files(binding_id,file_id)
);

CREATE TABLE mw_subscription_cleanup_previews (
    preview_id TEXT PRIMARY KEY,
    subscription_id TEXT NOT NULL REFERENCES mw_subscriptions(subscription_id),
    actor_key TEXT NOT NULL,
    revision INTEGER NOT NULL,
    manifest_json TEXT NOT NULL CHECK(json_valid(manifest_json)),
    expires_at_ms INTEGER NOT NULL
);

CREATE TABLE mw_share_play_sources (
    source_id TEXT PRIMARY KEY,
    binding_id TEXT NOT NULL REFERENCES mw_bindings(binding_id),
    target_root_id TEXT NOT NULL,
    share_secret_ref TEXT NOT NULL REFERENCES mw_secrets(secret_ref),
    leaf_json TEXT NOT NULL CHECK(json_valid(leaf_json)),
    grant_id TEXT NOT NULL UNIQUE,
    token_hash TEXT NOT NULL,
    token_ref TEXT NOT NULL REFERENCES mw_secrets(secret_ref),
    base_url TEXT NOT NULL,
    output_root TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    path_key TEXT NOT NULL UNIQUE,
    created_at_ms INTEGER NOT NULL,
    revoked_at_ms INTEGER
);

CREATE TABLE mw_play_copies (
    copy_id TEXT PRIMARY KEY,
    origin_key TEXT NOT NULL,
    binding_id TEXT NOT NULL REFERENCES mw_bindings(binding_id),
    target_root_id TEXT NOT NULL,
    job_id TEXT REFERENCES mw_jobs(job_id) ON DELETE SET NULL,
    state TEXT NOT NULL CHECK(state IN ('pending','ready','deleting','deleted')),
    stage_json TEXT CHECK(stage_json IS NULL OR json_valid(stage_json)),
    identity_json TEXT CHECK(identity_json IS NULL OR json_valid(identity_json)),
    touched_at_ms INTEGER NOT NULL
);

CREATE TABLE mw_play_leases (
    lease_id TEXT PRIMARY KEY,
    origin_key TEXT NOT NULL,
    session_key TEXT NOT NULL,
    copy_id TEXT REFERENCES mw_play_copies(copy_id),
    expires_at_ms INTEGER NOT NULL
);

CREATE TABLE mw_emby_servers (
    server_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    policy_json TEXT NOT NULL CHECK(json_valid(policy_json)),
    revision INTEGER NOT NULL DEFAULT 1,
    retired INTEGER NOT NULL DEFAULT 0 CHECK(retired IN (0,1) AND retired+enabled<=1)
);

CREATE TABLE mw_emby_items (
    server_id TEXT NOT NULL REFERENCES mw_emby_servers(server_id),
    item_id TEXT NOT NULL,
    artifact_id TEXT NOT NULL REFERENCES mw_artifacts(artifact_id),
    artifact_revision INTEGER NOT NULL,
    observation_revision INTEGER NOT NULL DEFAULT 1 CHECK(observation_revision>0),
    removed_at_ms INTEGER,
    PRIMARY KEY(server_id,item_id)
);

CREATE TABLE mw_cloud_defaults (
    provider_id TEXT PRIMARY KEY,
    binding_id TEXT NOT NULL UNIQUE REFERENCES mw_cloud_accounts(binding_id)
);

CREATE TABLE mw_rename_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_key TEXT NOT NULL,
    original TEXT NOT NULL,
    renamed TEXT NOT NULL,
    timestamp INTEGER NOT NULL,
    media_type TEXT NOT NULL,
    title TEXT,
    season INTEGER,
    episode INTEGER
);

CREATE TABLE mw_strm_tasks (
    task_id TEXT PRIMARY KEY,
    definition_json TEXT NOT NULL CHECK (json_valid(definition_json)),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision>0),
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1))
);

CREATE TABLE mw_strm_task_mappings (
    task_id TEXT NOT NULL REFERENCES mw_strm_tasks(task_id),
    mapping_id TEXT NOT NULL,
    profile_id TEXT NOT NULL UNIQUE REFERENCES mw_strm_profiles(profile_id),
    PRIMARY KEY(task_id,mapping_id)
);

CREATE TABLE mw_maintenance_tasks (
    task_id TEXT PRIMARY KEY,
    schedule_id TEXT NOT NULL UNIQUE REFERENCES mw_schedules(schedule_id),
    kind TEXT NOT NULL CHECK(kind IN ('library_poster_refresh','cloud_recycle_bin_clear')),
    definition_json TEXT NOT NULL CHECK(json_valid(definition_json)),
    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),
    archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1))
);

CREATE TABLE mw_maintenance_recycle_secrets (
    binding_id TEXT PRIMARY KEY REFERENCES mw_bindings(binding_id),
    secret_ref TEXT REFERENCES mw_secrets(secret_ref),
    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0)
);

CREATE TABLE mw_maintenance_assets (
    asset_id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES mw_jobs(job_id) ON DELETE CASCADE,
    content BLOB NOT NULL,
    content_sha256 TEXT NOT NULL
);

CREATE TABLE mw_emby_proxy_instances (
    instance_id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL REFERENCES mw_emby_servers(server_id),
    config_fingerprint TEXT NOT NULL,
    listen_host TEXT NOT NULL,
    listen_port INTEGER NOT NULL CHECK(listen_port BETWEEN 1024 AND 65535),
    started_at_ms INTEGER NOT NULL,
    heartbeat_at_ms INTEGER NOT NULL,
    stopped_at_ms INTEGER
);

CREATE TABLE mw_life_monitor_config (
    singleton INTEGER PRIMARY KEY CHECK (singleton=1),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision>0),
    definition_json TEXT NOT NULL CHECK (json_valid(definition_json))
);

CREATE TABLE mw_life_monitor_cursors (
    binding_id TEXT PRIMARY KEY REFERENCES mw_bindings(binding_id),
    event_time INTEGER NOT NULL CHECK (event_time>=0),
    event_id INTEGER NOT NULL CHECK (event_id>=0),
    last_poll_at_ms INTEGER,
    error_code TEXT
);

CREATE TABLE mw_life_monitor_pending (
    binding_id TEXT NOT NULL REFERENCES mw_life_monitor_cursors(binding_id),
    file_id TEXT NOT NULL,
    event_time INTEGER NOT NULL,
    event_id INTEGER NOT NULL,
    behavior_type INTEGER NOT NULL,
    parent_id TEXT,
    due_at_ms INTEGER NOT NULL,
    PRIMARY KEY (binding_id,file_id)
);

CREATE TABLE mw_life_monitor_dispatches (
    binding_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    task_id TEXT NOT NULL REFERENCES mw_strm_tasks(task_id),
    event_time INTEGER NOT NULL,
    event_id INTEGER NOT NULL,
    job_id TEXT NOT NULL REFERENCES mw_jobs(job_id),
    PRIMARY KEY (binding_id,file_id,task_id),
    FOREIGN KEY (binding_id,file_id) REFERENCES mw_life_monitor_pending(binding_id,file_id) ON DELETE CASCADE
);

CREATE INDEX mw_jobs_claim ON mw_jobs(state,available_at_ms,priority DESC,created_at_ms,job_id);

CREATE INDEX mw_jobs_owner ON mw_jobs(owner_key,created_at_ms DESC,job_id);

CREATE INDEX mw_jobs_trace ON mw_jobs(trace_id,job_id);

CREATE UNIQUE INDEX mw_one_active_subscription_run ON mw_jobs(subject_ref)
    WHERE kind = 'subscription.run'
      AND state IN ('queued','running','waiting_retry','waiting_external','waiting_review','reconciling','cancel_requested');

CREATE INDEX mw_job_events_job ON mw_job_events(job_id,event_id);

CREATE INDEX mw_job_events_filter ON mw_job_events(owner_key,level,code,event_id);

CREATE INDEX mw_job_events_trace ON mw_job_events(trace_id,event_id);

CREATE INDEX mw_cloud_parent ON mw_cloud_files(binding_id,parent_id,file_id);

CREATE INDEX mw_matches_group ON mw_media_matches(analysis_id,group_key,match_id);

CREATE INDEX mw_episode_lookup ON mw_episode_files(binding_id,media_type,tmdb_id,season,episode);

CREATE INDEX mw_outbox_pending ON mw_outbox(state,available_at_ms);

CREATE INDEX mw_subscriptions_last_saved ON mw_subscriptions(lifecycle,last_saved_at_ms);

CREATE INDEX mw_subscription_deliveries_file ON mw_subscription_deliveries(binding_id,file_id);

CREATE UNIQUE INDEX mw_play_copy_active ON mw_play_copies(origin_key) WHERE state<>'deleted';

CREATE INDEX mw_play_leases_source ON mw_play_leases(origin_key,expires_at_ms);

CREATE INDEX mw_rename_history_owner ON mw_rename_history(owner_key,id DESC);

CREATE INDEX mw_emby_live_artifact ON mw_emby_items(artifact_id) WHERE removed_at_ms IS NULL;

CREATE INDEX mw_emby_proxy_live ON mw_emby_proxy_instances(server_id,heartbeat_at_ms) WHERE stopped_at_ms IS NULL;

CREATE INDEX mw_life_monitor_due ON mw_life_monitor_pending(binding_id,due_at_ms);

CREATE UNIQUE INDEX mw_emby_current ON mw_emby_servers(retired) WHERE retired=0;

INSERT INTO mw_life_monitor_config(singleton,definition_json) VALUES (1,'{}');

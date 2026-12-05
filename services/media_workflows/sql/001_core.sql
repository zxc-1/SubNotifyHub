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

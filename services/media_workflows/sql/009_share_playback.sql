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
CREATE UNIQUE INDEX mw_play_copy_active ON mw_play_copies(origin_key) WHERE state<>'deleted';
CREATE TABLE mw_play_leases (
    lease_id TEXT PRIMARY KEY,
    origin_key TEXT NOT NULL,
    session_key TEXT NOT NULL,
    copy_id TEXT REFERENCES mw_play_copies(copy_id),
    expires_at_ms INTEGER NOT NULL
);
CREATE INDEX mw_play_leases_source ON mw_play_leases(origin_key,expires_at_ms);
CREATE TABLE mw_schedules_next (
    schedule_id TEXT PRIMARY KEY,
    subject_type TEXT NOT NULL CHECK(subject_type IN ('subscription','strm_profile','telegram_command','automation','playback_cleanup')),
    subject_id TEXT NOT NULL, cron TEXT NOT NULL, timezone TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)), next_run_at_ms INTEGER NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1, UNIQUE(subject_type,subject_id)
);
INSERT INTO mw_schedules_next SELECT * FROM mw_schedules;
DROP TABLE mw_schedules;
ALTER TABLE mw_schedules_next RENAME TO mw_schedules;

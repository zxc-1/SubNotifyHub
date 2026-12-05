CREATE TABLE mw_schedules_next (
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
INSERT INTO mw_schedules_next SELECT * FROM mw_schedules;
DROP TABLE mw_schedules;
ALTER TABLE mw_schedules_next RENAME TO mw_schedules;
CREATE TABLE mw_secrets_next (
    secret_ref TEXT PRIMARY KEY,
    purpose TEXT NOT NULL CHECK (purpose IN ('share_access','playback_grant','legacy_strm_backup','search_credential','telegram_user_session','cloud_credential','emby_api_key','recycle_password')),
    ciphertext_json TEXT NOT NULL CHECK (json_valid(ciphertext_json)),
    key_id TEXT NOT NULL,
    owner_ref TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    expires_at_ms INTEGER
);
INSERT INTO mw_secrets_next SELECT * FROM mw_secrets;
DROP TABLE mw_secrets;
ALTER TABLE mw_secrets_next RENAME TO mw_secrets;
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

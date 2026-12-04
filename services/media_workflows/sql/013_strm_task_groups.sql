CREATE TABLE mw_schedules_next (
    schedule_id TEXT PRIMARY KEY,
    subject_type TEXT NOT NULL CHECK (subject_type IN ('subscription','strm_profile','telegram_command','automation','playback_cleanup','strm_task')),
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

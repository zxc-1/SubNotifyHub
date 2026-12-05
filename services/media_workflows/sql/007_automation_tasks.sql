CREATE TABLE mw_schedules_next (
    schedule_id TEXT PRIMARY KEY,
    subject_type TEXT NOT NULL CHECK (subject_type IN ('subscription','strm_profile','telegram_command','automation')),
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

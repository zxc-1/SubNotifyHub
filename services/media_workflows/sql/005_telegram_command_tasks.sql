-- Rebuild both sides of the schedule foreign key in one migration transaction.
ALTER TABLE mw_schedule_occurrences RENAME TO mw_occurrences_v4;
ALTER TABLE mw_schedules RENAME TO mw_schedules_v4;
CREATE TABLE mw_schedules (
    schedule_id TEXT PRIMARY KEY,
    subject_type TEXT NOT NULL CHECK (subject_type IN ('subscription','strm_profile','telegram_command')),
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
INSERT INTO mw_schedules SELECT * FROM mw_schedules_v4;
INSERT INTO mw_schedule_occurrences SELECT * FROM mw_occurrences_v4;
DROP TABLE mw_occurrences_v4;
DROP TABLE mw_schedules_v4;
CREATE TABLE mw_telegram_command_tasks (
    task_id TEXT PRIMARY KEY,
    schedule_id TEXT NOT NULL UNIQUE REFERENCES mw_schedules(schedule_id),
    definition_json TEXT NOT NULL CHECK (json_valid(definition_json)),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1))
);

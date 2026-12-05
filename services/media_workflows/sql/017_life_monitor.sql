CREATE TABLE mw_life_monitor_config (
    singleton INTEGER PRIMARY KEY CHECK (singleton=1),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision>0),
    definition_json TEXT NOT NULL CHECK (json_valid(definition_json))
);
INSERT INTO mw_life_monitor_config(singleton,definition_json) VALUES (1,'{}');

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
CREATE INDEX mw_life_monitor_due ON mw_life_monitor_pending(binding_id,due_at_ms);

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

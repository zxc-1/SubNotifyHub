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

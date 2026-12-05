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

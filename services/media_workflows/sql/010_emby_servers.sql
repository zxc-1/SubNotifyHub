CREATE TABLE mw_secrets_next (
    secret_ref TEXT PRIMARY KEY,
    purpose TEXT NOT NULL CHECK (purpose IN ('share_access','playback_grant','legacy_strm_backup','search_credential','telegram_user_session','cloud_credential','emby_api_key')),
    ciphertext_json TEXT NOT NULL CHECK (json_valid(ciphertext_json)),
    key_id TEXT NOT NULL,
    owner_ref TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    expires_at_ms INTEGER
);
INSERT INTO mw_secrets_next SELECT * FROM mw_secrets;
DROP TABLE mw_secrets;
ALTER TABLE mw_secrets_next RENAME TO mw_secrets;

CREATE TABLE mw_emby_servers (
    server_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    secret_ref TEXT NOT NULL REFERENCES mw_secrets(secret_ref),
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    is_default INTEGER NOT NULL CHECK(is_default IN (0,1) AND is_default<=enabled),
    policy_json TEXT NOT NULL CHECK(json_valid(policy_json)),
    revision INTEGER NOT NULL DEFAULT 1,
    retired INTEGER NOT NULL DEFAULT 0 CHECK(retired IN (0,1) AND retired+enabled<=1)
);
CREATE UNIQUE INDEX mw_emby_default ON mw_emby_servers(is_default) WHERE is_default=1;
CREATE TABLE mw_emby_items (
    server_id TEXT NOT NULL REFERENCES mw_emby_servers(server_id),
    item_id TEXT NOT NULL,
    artifact_id TEXT NOT NULL REFERENCES mw_artifacts(artifact_id),
    artifact_revision INTEGER NOT NULL,
    PRIMARY KEY(server_id,item_id)
);

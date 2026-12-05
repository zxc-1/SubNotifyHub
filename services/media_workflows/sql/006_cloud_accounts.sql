CREATE TABLE mw_bindings_next (
    binding_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL CHECK (provider_id IN ('pan115','quark','uc','cloud189')),
    principal_digest TEXT NOT NULL,
    credential_ref TEXT NOT NULL,
    credential_revision INTEGER NOT NULL DEFAULT 1,
    state TEXT NOT NULL CHECK (state IN ('verified','unavailable','identity_changed','retired')),
    verified_at_ms INTEGER,
    created_at_ms INTEGER NOT NULL,
    UNIQUE(provider_id, principal_digest)
);
INSERT INTO mw_bindings_next SELECT * FROM mw_bindings;
DROP TABLE mw_bindings;
ALTER TABLE mw_bindings_next RENAME TO mw_bindings;

CREATE TABLE mw_secrets_next (
    secret_ref TEXT PRIMARY KEY,
    purpose TEXT NOT NULL CHECK (purpose IN ('share_access','playback_grant','legacy_strm_backup','search_credential','telegram_user_session','cloud_credential')),
    ciphertext_json TEXT NOT NULL CHECK (json_valid(ciphertext_json)),
    key_id TEXT NOT NULL,
    owner_ref TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    expires_at_ms INTEGER
);
INSERT INTO mw_secrets_next SELECT * FROM mw_secrets;
DROP TABLE mw_secrets;
ALTER TABLE mw_secrets_next RENAME TO mw_secrets;

CREATE TABLE mw_cloud_accounts (
    binding_id TEXT PRIMARY KEY REFERENCES mw_bindings(binding_id),
    name TEXT NOT NULL CHECK (length(name)>0),
    secret_ref TEXT NOT NULL REFERENCES mw_secrets(secret_ref),
    default_root_id TEXT NOT NULL DEFAULT '0',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision>0),
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL
);

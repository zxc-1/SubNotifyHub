UPDATE mw_emby_servers SET enabled=0,retired=1,revision=revision+1
WHERE retired=0 AND server_id<>coalesce(
    (SELECT server_id FROM mw_emby_servers WHERE retired=0 AND is_default=1),
    (SELECT server_id FROM mw_emby_servers WHERE retired=0 ORDER BY enabled DESC,name,server_id LIMIT 1)
);
DELETE FROM mw_emby_items WHERE server_id IN (SELECT server_id FROM mw_emby_servers WHERE retired=1);
CREATE TABLE mw_emby_servers_next (
    server_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    policy_json TEXT NOT NULL CHECK(json_valid(policy_json)),
    revision INTEGER NOT NULL DEFAULT 1,
    retired INTEGER NOT NULL DEFAULT 0 CHECK(retired IN (0,1) AND retired+enabled<=1)
);
INSERT INTO mw_emby_servers_next(server_id,name,enabled,policy_json,revision,retired)
SELECT server_id,name,enabled,policy_json,revision,retired FROM mw_emby_servers;
DROP TABLE mw_emby_servers;
ALTER TABLE mw_emby_servers_next RENAME TO mw_emby_servers;
CREATE UNIQUE INDEX mw_emby_current ON mw_emby_servers(retired) WHERE retired=0;

UPDATE mw_bindings SET state='unavailable'
WHERE state='verified' AND binding_id IN (SELECT binding_id FROM mw_cloud_accounts)
  AND NOT (provider_id='pan115' AND credential_ref GLOB 'settings:CLOUD115_COOKIE:*');
UPDATE mw_bindings SET credential_ref='netdisk:'||provider_id,credential_revision=credential_revision+1
WHERE provider_id<>'pan115' AND binding_id IN (SELECT binding_id FROM mw_cloud_accounts);
CREATE TABLE mw_cloud_accounts_next (
    binding_id TEXT PRIMARY KEY REFERENCES mw_bindings(binding_id),
    name TEXT NOT NULL CHECK (length(name)>0),
    credential_source TEXT NOT NULL CHECK (credential_source='settings:CLOUD115_COOKIE' OR credential_source GLOB 'netdisk:?*'),
    default_root_id TEXT NOT NULL DEFAULT '0',
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision>0),
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL,
    deleted_at_ms INTEGER
);
INSERT INTO mw_cloud_accounts_next(binding_id,name,credential_source,default_root_id,enabled,revision,created_at_ms,updated_at_ms,deleted_at_ms)
SELECT a.binding_id,a.name,CASE b.provider_id WHEN 'pan115' THEN 'settings:CLOUD115_COOKIE' ELSE 'netdisk:'||b.provider_id END,
       a.default_root_id,a.enabled,a.revision+1,a.created_at_ms,a.updated_at_ms,a.deleted_at_ms
FROM mw_cloud_accounts a JOIN mw_bindings b USING(binding_id);
DROP TABLE mw_cloud_accounts;
ALTER TABLE mw_cloud_accounts_next RENAME TO mw_cloud_accounts;

DELETE FROM mw_secrets WHERE purpose IN ('emby_api_key','cloud_credential');
CREATE TABLE mw_secrets_next (
    secret_ref TEXT PRIMARY KEY,
    purpose TEXT NOT NULL CHECK (purpose IN ('share_access','playback_grant','legacy_strm_backup','search_credential','telegram_user_session','recycle_password')),
    ciphertext_json TEXT NOT NULL CHECK (json_valid(ciphertext_json)),
    key_id TEXT NOT NULL,
    owner_ref TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL,
    expires_at_ms INTEGER
);
INSERT INTO mw_secrets_next SELECT * FROM mw_secrets;
DROP TABLE mw_secrets;
ALTER TABLE mw_secrets_next RENAME TO mw_secrets;

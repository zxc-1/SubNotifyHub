CREATE TABLE mw_emby_proxy_instances (
    instance_id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL REFERENCES mw_emby_servers(server_id),
    config_fingerprint TEXT NOT NULL,
    listen_host TEXT NOT NULL,
    listen_port INTEGER NOT NULL CHECK(listen_port BETWEEN 1024 AND 65535),
    started_at_ms INTEGER NOT NULL,
    heartbeat_at_ms INTEGER NOT NULL,
    stopped_at_ms INTEGER
);
CREATE INDEX mw_emby_proxy_live ON mw_emby_proxy_instances(server_id,heartbeat_at_ms) WHERE stopped_at_ms IS NULL;

ALTER TABLE mw_subscriptions ADD COLUMN last_saved_at_ms INTEGER;
CREATE INDEX mw_subscriptions_last_saved ON mw_subscriptions(lifecycle,last_saved_at_ms);

CREATE TABLE mw_subscription_deliveries (
    subscription_id TEXT NOT NULL REFERENCES mw_subscriptions(subscription_id),
    season INTEGER NOT NULL,
    episode INTEGER NOT NULL,
    binding_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    identity_json TEXT NOT NULL CHECK(json_valid(identity_json)),
    artifact_id TEXT REFERENCES mw_artifacts(artifact_id),
    saved_at_ms INTEGER NOT NULL,
    PRIMARY KEY(subscription_id,season,episode,binding_id,file_id),
    FOREIGN KEY(binding_id,file_id) REFERENCES mw_cloud_files(binding_id,file_id)
);
CREATE INDEX mw_subscription_deliveries_file ON mw_subscription_deliveries(binding_id,file_id);

CREATE TABLE mw_subscription_cleanup_previews (
    preview_id TEXT PRIMARY KEY,
    subscription_id TEXT NOT NULL REFERENCES mw_subscriptions(subscription_id),
    actor_key TEXT NOT NULL,
    revision INTEGER NOT NULL,
    manifest_json TEXT NOT NULL CHECK(json_valid(manifest_json)),
    expires_at_ms INTEGER NOT NULL
);

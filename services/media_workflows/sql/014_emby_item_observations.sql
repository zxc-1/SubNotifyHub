ALTER TABLE mw_emby_items ADD COLUMN observation_revision INTEGER NOT NULL DEFAULT 1 CHECK(observation_revision>0);
ALTER TABLE mw_emby_items ADD COLUMN removed_at_ms INTEGER;
CREATE INDEX mw_emby_live_artifact ON mw_emby_items(artifact_id) WHERE removed_at_ms IS NULL;

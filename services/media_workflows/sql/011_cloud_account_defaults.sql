ALTER TABLE mw_cloud_accounts ADD COLUMN deleted_at_ms INTEGER;
CREATE TABLE mw_cloud_defaults (
    provider_id TEXT PRIMARY KEY,
    binding_id TEXT NOT NULL UNIQUE REFERENCES mw_cloud_accounts(binding_id)
);
INSERT INTO mw_cloud_defaults(provider_id,binding_id)
SELECT provider_id,binding_id FROM (
    SELECT b.provider_id,a.binding_id,
           row_number() OVER (PARTITION BY b.provider_id ORDER BY a.created_at_ms,a.binding_id) AS position
    FROM mw_cloud_accounts a JOIN mw_bindings b USING(binding_id)
    WHERE a.enabled=1 AND b.state='verified'
) WHERE position=1;

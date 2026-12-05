CREATE TABLE mw_rename_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_key TEXT NOT NULL,
    original TEXT NOT NULL,
    renamed TEXT NOT NULL,
    timestamp INTEGER NOT NULL,
    media_type TEXT NOT NULL,
    title TEXT,
    season INTEGER,
    episode INTEGER
);
CREATE INDEX mw_rename_history_owner ON mw_rename_history(owner_key,id DESC);

CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    path TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    output_slug TEXT NOT NULL UNIQUE,
    trust TEXT NOT NULL DEFAULT 'restricted'
        CHECK (trust IN ('restricted', 'trusted', 'trusted_shell')),
    default_root_id TEXT REFERENCES root_files(id) ON DELETE SET NULL,
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    group_name TEXT,
    created_at TEXT NOT NULL,
    last_opened_at TEXT NOT NULL
);

CREATE TABLE root_files (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    profile_id TEXT,
    detected TEXT NOT NULL CHECK (detected IN ('auto', 'manual')),
    UNIQUE (project_id, rel_path)
);

CREATE TABLE settings (
    scope TEXT NOT NULL,
    key TEXT NOT NULL,
    value_json TEXT NOT NULL,
    PRIMARY KEY (scope, key)
);

CREATE TABLE history_entries (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    blob_path TEXT NOT NULL,
    size INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    reason TEXT NOT NULL
);

CREATE INDEX idx_history_project_path_created
    ON history_entries (project_id, rel_path, created_at);

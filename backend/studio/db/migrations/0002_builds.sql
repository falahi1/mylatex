CREATE TABLE builds (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    root TEXT NOT NULL,
    engine TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'queued', 'preparing', 'running', 'parsing', 'succeeded',
        'succeeded_with_warnings', 'failed', 'cancelled', 'timed_out')),
    failure_code TEXT,
    exit_code INTEGER,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    pdf_preview_path TEXT,
    error_count INTEGER NOT NULL DEFAULT 0,
    warning_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE problems (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    build_id TEXT NOT NULL REFERENCES builds(id) ON DELETE CASCADE,
    severity TEXT NOT NULL CHECK (severity IN ('error', 'warning', 'info')),
    category TEXT NOT NULL,
    file TEXT,
    line INTEGER,
    message TEXT NOT NULL,
    raw_excerpt TEXT NOT NULL DEFAULT '',
    detail_json TEXT
);

CREATE INDEX idx_builds_project_created ON builds (project_id, created_at);
CREATE INDEX idx_problems_build ON problems (build_id);
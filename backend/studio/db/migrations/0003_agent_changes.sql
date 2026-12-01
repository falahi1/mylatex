CREATE TABLE agent_changes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    session_id TEXT NOT NULL,
    label TEXT NOT NULL,
    colour TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    before_text TEXT NOT NULL,
    after_text TEXT NOT NULL,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    -- Undo finds the block again by after_text: how many whole-line copies the file held, and which one it was
    occurrences INTEGER NOT NULL,
    occurrence INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'kept', 'undone'))
);

CREATE INDEX idx_agent_changes_project_state ON agent_changes (project_id, state);

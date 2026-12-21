CREATE TABLE build_profiles (
    id TEXT PRIMARY KEY,
    root_id TEXT NOT NULL REFERENCES root_files(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 40),
    engine TEXT NOT NULL DEFAULT 'auto'
        CHECK (engine IN ('auto', 'pdflatex', 'xelatex', 'lualatex')),
    bib_mode TEXT NOT NULL DEFAULT 'auto'
        CHECK (bib_mode IN ('auto', 'bibtex', 'biber', 'none')),
    extra_args TEXT NOT NULL DEFAULT '[]',
    job_name TEXT,
    timeout_s INTEGER,
    memory_mb INTEGER,
    created_at TEXT NOT NULL,
    UNIQUE (root_id, name COLLATE NOCASE)
);

CREATE TABLE build_inputs (
    build_id TEXT NOT NULL REFERENCES builds(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    PRIMARY KEY (build_id, rel_path)
);

ALTER TABLE builds ADD COLUMN root_id TEXT REFERENCES root_files(id) ON DELETE SET NULL;
ALTER TABLE builds ADD COLUMN profile_id TEXT REFERENCES build_profiles(id) ON DELETE SET NULL;
ALTER TABLE builds ADD COLUMN profile_snapshot TEXT;
ALTER TABLE builds ADD COLUMN job_name TEXT NOT NULL DEFAULT '';

DELETE FROM root_files
WHERE detected = 'auto'
  AND id NOT IN (SELECT default_root_id FROM projects WHERE default_root_id IS NOT NULL)
  AND NOT EXISTS (SELECT 1 FROM builds b
                  WHERE b.project_id = root_files.project_id AND b.root = root_files.rel_path);

INSERT INTO build_profiles (id, root_id, name, engine, bib_mode, extra_args, created_at)
SELECT lower(hex(randomblob(16))), r.id, 'Default',
       coalesce((SELECT json_extract(s.value_json, '$') FROM settings s
                 WHERE s.scope = r.project_id AND s.key = 'compile.default_engine'
                   AND json_valid(s.value_json)
                   AND json_extract(s.value_json, '$') IN ('pdflatex', 'xelatex', 'lualatex')), 'auto'),
       'auto', '[]', strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now')
FROM root_files r;

UPDATE root_files
SET profile_id = (SELECT p.id FROM build_profiles p WHERE p.root_id = root_files.id);

UPDATE builds
SET job_name = (
    SELECT CASE WHEN instr(t.b, '.') > 0
                THEN substr(t.b, 1, length(rtrim(t.b, replace(t.b, '.', ''))) - 1)
                ELSE t.b END
    FROM (SELECT substr(builds.root, length(rtrim(builds.root, replace(builds.root, '/', ''))) + 1) AS b) t
);

UPDATE builds
SET root_id = (SELECT r.id FROM root_files r
               WHERE r.project_id = builds.project_id AND r.rel_path = builds.root);

UPDATE builds
SET profile_id = (SELECT profile_id FROM root_files WHERE id = builds.root_id)
WHERE root_id IS NOT NULL;

CREATE INDEX idx_build_profiles_root ON build_profiles (root_id);

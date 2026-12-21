-- latexmk cannot choose BibTeX or Biber (the document does), so the 'bibtex' and 'biber' modes both meant
-- "always run the bibliography tool". They become one mode, 'always'. SQLite cannot change a CHECK, so the
-- table is rebuilt. Dropping the old table sets builds.profile_id to NULL (ON DELETE SET NULL, with
-- foreign keys on), so the links are kept aside and put back.
CREATE TEMP TABLE _kept_build_profiles AS
SELECT id, profile_id FROM builds WHERE profile_id IS NOT NULL;

CREATE TABLE build_profiles_new (
    id TEXT PRIMARY KEY,
    root_id TEXT NOT NULL REFERENCES root_files(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 40),
    engine TEXT NOT NULL DEFAULT 'auto'
        CHECK (engine IN ('auto', 'pdflatex', 'xelatex', 'lualatex')),
    bib_mode TEXT NOT NULL DEFAULT 'auto'
        CHECK (bib_mode IN ('auto', 'always', 'none')),
    extra_args TEXT NOT NULL DEFAULT '[]',
    job_name TEXT,
    timeout_s INTEGER,
    memory_mb INTEGER,
    created_at TEXT NOT NULL,
    UNIQUE (root_id, name COLLATE NOCASE)
);

INSERT INTO build_profiles_new (id, root_id, name, engine, bib_mode, extra_args, job_name, timeout_s, memory_mb,
                                created_at)
SELECT id, root_id, name, engine,
       CASE WHEN bib_mode IN ('bibtex', 'biber') THEN 'always' ELSE bib_mode END,
       extra_args, job_name, timeout_s, memory_mb, created_at
FROM build_profiles;

DROP TABLE build_profiles;

ALTER TABLE build_profiles_new RENAME TO build_profiles;

CREATE INDEX idx_build_profiles_root ON build_profiles (root_id);

UPDATE builds
SET profile_id = (SELECT k.profile_id FROM _kept_build_profiles k WHERE k.id = builds.id)
WHERE id IN (SELECT id FROM _kept_build_profiles);

DROP TABLE _kept_build_profiles;

UPDATE builds
SET profile_snapshot = json_set(profile_snapshot, '$.bib_mode', 'always')
WHERE json_valid(profile_snapshot) AND json_extract(profile_snapshot, '$.bib_mode') IN ('bibtex', 'biber');

-- An edit that only adds lines now has no text before it, so an empty before_text no longer means "created the file".
ALTER TABLE agent_changes ADD COLUMN created INTEGER NOT NULL DEFAULT 0;
UPDATE agent_changes SET created = 1 WHERE before_text = '';

-- Contracts v2.1. Posts get a table of their own; an approval says why, how long it took and which words were shown.

CREATE TABLE publications (
  id TEXT PRIMARY KEY, clip_id TEXT NOT NULL REFERENCES clips(id), platform TEXT NOT NULL, account TEXT NOT NULL, state TEXT NOT NULL,
  render_sha256 TEXT NOT NULL, remote_id TEXT, posted_at TEXT,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE UNIQUE INDEX publications_once ON publications(clip_id, platform, account);
CREATE INDEX publications_platform ON publications(platform, account, state);
CREATE INDEX publications_remote ON publications(platform, remote_id);
CREATE TRIGGER publications_stay BEFORE DELETE ON publications BEGIN SELECT RAISE(ABORT, 'a record of a post is never removed'); END;

INSERT INTO publications
  SELECT json_extract(value, '$.id'), json_extract(value, '$.clip_id'), json_extract(value, '$.platform'), json_extract(value, '$.account'),
         json_extract(value, '$.state'), json_extract(value, '$.render_sha256'), json_extract(value, '$.remote_id'), json_extract(value, '$.posted_at'),
         json_set(value, '$.schema_version', '2.1'), updated_at, updated_at
  FROM settings WHERE substr(key, 1, 12) = 'publication:' AND json_extract(value, '$.clip_id') IN (SELECT id FROM clips);
DELETE FROM settings WHERE substr(key, 1, 12) = 'publication:' AND json_extract(value, '$.id') IN (SELECT id FROM publications);

ALTER TABLE approvals ADD COLUMN reasons TEXT NOT NULL DEFAULT '[]';
ALTER TABLE approvals ADD COLUMN seconds REAL;
ALTER TABLE approvals ADD COLUMN text_hashes TEXT NOT NULL DEFAULT '{}';

CREATE INDEX events_kind_subject ON events(kind, subject, id);

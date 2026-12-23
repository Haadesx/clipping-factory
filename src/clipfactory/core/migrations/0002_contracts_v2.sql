-- Contracts v2. Permission belongs to a use of a file, so one file can serve two campaigns.
-- sources.grant_id and sources.campaign_id are no longer written.

CREATE TABLE source_uses (
  id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id), grant_id TEXT REFERENCES grants(id), campaign_id TEXT,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE UNIQUE INDEX source_uses_once ON source_uses(source_id, coalesce(campaign_id, ''));
CREATE INDEX source_uses_grant ON source_uses(grant_id);

INSERT INTO source_uses
  SELECT 'use_' || id, id, grant_id, campaign_id,
         json_object('schema_version', '2.0', 'id', 'use_' || id, 'source_id', id, 'grant_id', grant_id, 'campaign_id', campaign_id,
                     'created_at', strftime('%Y-%m-%dT%H:%M:%SZ', created_at, 'unixepoch')),
         created_at, updated_at
  FROM sources WHERE grant_id IS NOT NULL OR campaign_id IS NOT NULL;
UPDATE sources SET json = json_remove(json, '$.grant_id', '$.campaign_id'), grant_id = NULL, campaign_id = NULL;

ALTER TABLE clips ADD COLUMN use_id TEXT REFERENCES source_uses(id);
CREATE INDEX clips_use ON clips(use_id);
ALTER TABLE qa_reports ADD COLUMN render_sha256 TEXT;

ALTER TABLE approvals ADD COLUMN actor_kind TEXT NOT NULL DEFAULT 'human' CHECK (actor_kind IN ('human', 'agent', 'system'));
ALTER TABLE approvals ADD COLUMN method TEXT NOT NULL DEFAULT 'unrecorded';
CREATE TRIGGER approvals_by_people BEFORE INSERT ON approvals WHEN NEW.outcome = 'approved' AND NEW.actor_kind <> 'human'
  BEGIN SELECT RAISE(ABORT, 'only a person can approve a clip'); END;

ALTER TABLE ledger ADD COLUMN earning_id TEXT;
ALTER TABLE ledger ADD COLUMN external_ref TEXT;
CREATE INDEX ledger_earning ON ledger(earning_id);
CREATE INDEX ledger_external ON ledger(external_ref);

ALTER TABLE llm_usage ADD COLUMN fallback_index INTEGER NOT NULL DEFAULT 0;
ALTER TABLE stage_runs ADD COLUMN degraded TEXT;

CREATE TABLE preferences (
  id TEXT PRIMARY KEY, winner TEXT NOT NULL REFERENCES clips(id), loser TEXT NOT NULL REFERENCES clips(id),
  rater TEXT NOT NULL, blind INTEGER NOT NULL,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE INDEX preferences_winner ON preferences(winner);
CREATE INDEX preferences_loser ON preferences(loser);

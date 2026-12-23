-- Times are unix seconds (REAL). Money is integer micro-USD. json holds the full pydantic object;
-- the other columns exist to be indexed and queried.

CREATE TABLE creators (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, niche TEXT,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;

CREATE TABLE campaigns (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, marketplace TEXT NOT NULL, creator_id TEXT, status TEXT NOT NULL,
  deadline TEXT, operator_accepted_terms INTEGER NOT NULL DEFAULT 0,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE INDEX campaigns_status ON campaigns(status, deadline);

CREATE TABLE grants (
  id TEXT PRIMARY KEY, creator_id TEXT NOT NULL REFERENCES creators(id), campaign_id TEXT, permission TEXT NOT NULL,
  expires_on TEXT, human_confirmed INTEGER NOT NULL DEFAULT 0,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE INDEX grants_creator ON grants(creator_id);
CREATE INDEX grants_expiry ON grants(expires_on);

CREATE TABLE sources (
  id TEXT PRIMARY KEY, creator_id TEXT NOT NULL REFERENCES creators(id), grant_id TEXT REFERENCES grants(id),
  campaign_id TEXT, sha256 TEXT NOT NULL UNIQUE,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE INDEX sources_creator ON sources(creator_id);
CREATE INDEX sources_grant ON sources(grant_id);

CREATE TABLE candidates (
  id TEXT PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id), start_s REAL NOT NULL, end_s REAL NOT NULL,
  score REAL NOT NULL, method TEXT NOT NULL,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE INDEX candidates_rank ON candidates(source_id, score DESC);

CREATE TABLE plans (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id),
  source_id TEXT NOT NULL REFERENCES sources(id), style TEXT NOT NULL, profile TEXT NOT NULL,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE INDEX plans_candidate ON plans(candidate_id);

CREATE TABLE renders (
  plan_id TEXT NOT NULL REFERENCES plans(id), sha256 TEXT NOT NULL, encoder TEXT NOT NULL, size_bytes INTEGER NOT NULL,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
  PRIMARY KEY (plan_id, sha256)
) STRICT;
CREATE INDEX renders_sha ON renders(sha256);

CREATE TABLE clips (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id), source_id TEXT NOT NULL REFERENCES sources(id),
  plan_id TEXT REFERENCES plans(id), campaign_id TEXT, render_sha256 TEXT, state TEXT NOT NULL,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE INDEX clips_state ON clips(state, updated_at);
CREATE INDEX clips_source ON clips(source_id);
CREATE INDEX clips_plan ON clips(plan_id);

CREATE TABLE qa_reports (
  clip_id TEXT NOT NULL REFERENCES clips(id), revision INTEGER NOT NULL, verdict TEXT NOT NULL, score REAL NOT NULL,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
  PRIMARY KEY (clip_id, revision)
) STRICT;

CREATE TABLE packages (
  clip_id TEXT NOT NULL REFERENCES clips(id), platform TEXT NOT NULL, scheduled_for TEXT,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL,
  PRIMARY KEY (clip_id, platform)
) STRICT;

CREATE TABLE submissions (
  id TEXT PRIMARY KEY, clip_id TEXT NOT NULL REFERENCES clips(id), campaign_id TEXT, platform TEXT NOT NULL,
  status TEXT NOT NULL, post_url TEXT,
  json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE INDEX submissions_clip ON submissions(clip_id);
CREATE INDEX submissions_status ON submissions(status);

CREATE TABLE metrics (
  clip_id TEXT NOT NULL REFERENCES clips(id), platform TEXT NOT NULL, captured_at REAL NOT NULL,
  views INTEGER, qualified_views INTEGER, json TEXT NOT NULL, created_at REAL NOT NULL,
  PRIMARY KEY (clip_id, platform, captured_at)
) STRICT;

-- An approval is for exact bytes. A re-render has another hash and needs another approval.
CREATE TABLE approvals (
  id INTEGER PRIMARY KEY AUTOINCREMENT, clip_id TEXT NOT NULL REFERENCES clips(id), render_sha256 TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('approved', 'rejected', 'revoked')),
  approver TEXT NOT NULL CHECK (length(trim(approver)) > 0), note TEXT, created_at REAL NOT NULL
) STRICT;
CREATE INDEX approvals_clip ON approvals(clip_id, id);

CREATE TABLE decisions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, subject TEXT NOT NULL, action TEXT NOT NULL, outcome TEXT NOT NULL,
  json TEXT NOT NULL, created_at REAL NOT NULL
) STRICT;
CREATE INDEX decisions_subject ON decisions(subject, id);

CREATE TABLE ledger (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, amount_micros INTEGER NOT NULL,
  clip_id TEXT, campaign_id TEXT, source TEXT NOT NULL, occurred_at REAL NOT NULL, evidence TEXT,
  json TEXT NOT NULL, created_at REAL NOT NULL,
  CHECK (kind <> 'received' OR length(trim(coalesce(evidence, ''))) > 0)
) STRICT;
CREATE INDEX ledger_kind ON ledger(kind, occurred_at);
CREATE INDEX ledger_clip ON ledger(clip_id);
CREATE INDEX ledger_campaign ON ledger(campaign_id);

CREATE TABLE llm_usage (
  id INTEGER PRIMARY KEY AUTOINCREMENT, call_id TEXT NOT NULL, task TEXT NOT NULL, route TEXT NOT NULL,
  provider TEXT NOT NULL, requested_model TEXT NOT NULL, reported_model TEXT, mismatch INTEGER NOT NULL DEFAULT 0,
  billing TEXT NOT NULL, prompt_tokens INTEGER NOT NULL, completion_tokens INTEGER NOT NULL,
  tokens_estimated INTEGER NOT NULL DEFAULT 0, cost_micros INTEGER NOT NULL, wall_s REAL NOT NULL,
  ok INTEGER NOT NULL, error TEXT, created_at REAL NOT NULL
) STRICT;
CREATE INDEX llm_usage_day ON llm_usage(billing, created_at, task);
CREATE INDEX llm_usage_call ON llm_usage(call_id);

-- Money set aside for calls in flight, so parallel workers cannot jointly overspend.
CREATE TABLE llm_holds (
  id TEXT PRIMARY KEY, task TEXT NOT NULL, micros INTEGER NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL
) STRICT;

CREATE TABLE events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, level TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT,
  json TEXT NOT NULL
) STRICT;
CREATE INDEX events_kind ON events(kind, id);
CREATE INDEX events_subject ON events(subject, id);

CREATE TABLE stage_runs (
  stage TEXT NOT NULL, key TEXT NOT NULL, subject TEXT, status TEXT NOT NULL CHECK (status IN ('running', 'done', 'failed')),
  token TEXT NOT NULL, attempt INTEGER NOT NULL, lease_until REAL NOT NULL, output TEXT, error TEXT,
  started_at REAL NOT NULL, finished_at REAL,
  PRIMARY KEY (stage, key)
) STRICT;
CREATE INDEX stage_runs_subject ON stage_runs(subject, stage);

CREATE TABLE jobs (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL CHECK (state IN ('queued', 'running', 'done', 'dead', 'cancelled')),
  paused INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL,
  run_after REAL NOT NULL, lease_owner TEXT, lease_token TEXT, lease_until REAL,
  dedupe_key TEXT, result TEXT, error TEXT, dead_reason TEXT,
  created_at REAL NOT NULL, updated_at REAL NOT NULL
) STRICT;
CREATE INDEX jobs_ready ON jobs(state, priority DESC, created_at);
CREATE INDEX jobs_lease ON jobs(state, lease_until);
CREATE UNIQUE INDEX jobs_dedupe ON jobs(dedupe_key) WHERE dedupe_key IS NOT NULL AND state IN ('queued', 'running');

CREATE TABLE job_deps (
  job_id TEXT NOT NULL REFERENCES jobs(id), depends_on TEXT NOT NULL REFERENCES jobs(id),
  PRIMARY KEY (job_id, depends_on)
) STRICT, WITHOUT ROWID;
CREATE INDEX job_deps_rev ON job_deps(depends_on);

CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL) STRICT;

-- Leases on things there are few of. Holders with the same grp may share (one loaded model, many callers).
CREATE TABLE permits (
  name TEXT NOT NULL, slot INTEGER NOT NULL, grp TEXT, holder TEXT NOT NULL, token TEXT NOT NULL UNIQUE,
  acquired_at REAL NOT NULL, expires_at REAL NOT NULL,
  PRIMARY KEY (name, slot)
) STRICT;
CREATE TABLE permit_waiters (
  name TEXT NOT NULL, holder TEXT NOT NULL, grp TEXT, since REAL NOT NULL, seen_at REAL NOT NULL,
  PRIMARY KEY (name, holder)
) STRICT;

CREATE TABLE permit_groups (                              -- what the shared thing is currently set up for
  name TEXT PRIMARY KEY, grp TEXT NOT NULL, since REAL NOT NULL, last_used REAL NOT NULL
) STRICT;

CREATE TABLE artifacts (
  sha256 TEXT PRIMARY KEY, size INTEGER NOT NULL, ext TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL,
  pinned INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL, used_at REAL NOT NULL
) STRICT;
CREATE INDEX artifacts_used ON artifacts(used_at);
CREATE TABLE artifact_refs (
  owner TEXT NOT NULL, role TEXT NOT NULL, sha256 TEXT NOT NULL REFERENCES artifacts(sha256), created_at REAL NOT NULL,
  PRIMARY KEY (owner, role, sha256)
) STRICT;
CREATE INDEX artifact_refs_sha ON artifact_refs(sha256);

-- Append only means append only, whoever holds the connection. The insert guards stop INSERT OR REPLACE.
CREATE TRIGGER ledger_no_update BEFORE UPDATE ON ledger BEGIN SELECT RAISE(ABORT, 'ledger is append only'); END;
CREATE TRIGGER ledger_no_delete BEFORE DELETE ON ledger BEGIN SELECT RAISE(ABORT, 'ledger is append only'); END;
CREATE TRIGGER ledger_no_replace BEFORE INSERT ON ledger WHEN EXISTS (SELECT 1 FROM ledger WHERE id = NEW.id OR seq = NEW.seq)
  BEGIN SELECT RAISE(ABORT, 'ledger is append only'); END;
CREATE TRIGGER decisions_no_update BEFORE UPDATE ON decisions BEGIN SELECT RAISE(ABORT, 'decisions are append only'); END;
CREATE TRIGGER decisions_no_delete BEFORE DELETE ON decisions BEGIN SELECT RAISE(ABORT, 'decisions are append only'); END;
CREATE TRIGGER decisions_no_replace BEFORE INSERT ON decisions WHEN EXISTS (SELECT 1 FROM decisions WHERE id = NEW.id)
  BEGIN SELECT RAISE(ABORT, 'decisions are append only'); END;
CREATE TRIGGER approvals_no_update BEFORE UPDATE ON approvals BEGIN SELECT RAISE(ABORT, 'approvals are append only'); END;
CREATE TRIGGER approvals_no_delete BEFORE DELETE ON approvals BEGIN SELECT RAISE(ABORT, 'approvals are append only'); END;
CREATE TRIGGER approvals_no_replace BEFORE INSERT ON approvals WHEN EXISTS (SELECT 1 FROM approvals WHERE id = NEW.id)
  BEGIN SELECT RAISE(ABORT, 'approvals are append only'); END;
CREATE TRIGGER events_no_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT, 'events are append only'); END;
CREATE TRIGGER events_no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT, 'events are append only'); END;
CREATE TRIGGER events_no_replace BEFORE INSERT ON events WHEN EXISTS (SELECT 1 FROM events WHERE id = NEW.id)
  BEGIN SELECT RAISE(ABORT, 'events are append only'); END;

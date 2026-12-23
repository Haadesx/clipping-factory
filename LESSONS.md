# LESSONS

Format: what happened / root cause / what we do now. Read before a major change.

## Carried in from earlier media pipelines
- **Deliverable before infrastructure.** Time went into gates and produced nothing to watch. -> Every milestone ends with clips someone can watch.
- **An over-strict gate yields zero output.** A gate that rejects everything looks safe and ships nothing. -> Each gate has a measured pass rate on known-good fixtures, and blocked work says what would unblock it.
- **Self-scored quality runs kind.** -> The QA scorer is never the generator; report who scored.
- **A plan score was reported as a film score.** -> Name what was measured and on which artifact.
- **Silent model swaps.** Work ran on a different model than asked. -> Every LLM call logs the model id the server returned.
- **No invented guidelines.** Quality rules need a published source or the label "house rule".
- **Secrets stay out of files.** -> Env vars or key commands only; a test scans the tree.
- **One LLM engine at a time.** Mixing model ids thrashes the GPU. -> Batches are grouped by model id.

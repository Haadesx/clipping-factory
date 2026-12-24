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

## From building this
- **The first full run found what 2,500 unit tests did not**: a title off the frame, a laugh failing the text check, a stopped game laid out as a slide. -> A change to selection, editing or checking ends with a run on whole videos and somebody looking at every contact sheet.
- **A fix that looked harmless made other clips worse.** Filling an empty strip pushed captions onto the face, and all tests passed. -> After a layout change, render the same moment in every style that shares the code and look.
- **A repair that changed nothing was tried twice.** The mover for captions could not help a line that was too wide. -> A repair has to answer the cause; the planner now makes the line fit.
- **The quality check passed dull clips with 94 points.** -> It answers "is it broken", never "is it good"; the choice of moment and a person answer that.
- **The quality check left 1.4 MB of sound behind per clip**, and only a test on a real run saw it. -> Whoever makes a scratch file deletes it, also after an error.
- **A test passed with the fix taken out.** -> Take the fix out once and see the test fail.
- **Looking at holdout results uses the holdout up.** -> Say so where the number stands, and make new videos.

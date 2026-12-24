# SPEC

Current requirements and contracts. When code and this file disagree, one of them is a bug: fix it in the same change.

## Product
A rights-first clipping engine that Hermes operates with cheap models on one Linux RTX 5090 box. It takes long-form video we are allowed to use, finds complete moments worth watching, edits them to a professional standard, checks them, queues them for a human, and accounts for every dollar. Publishing is off by default.

## Principles
1. **No grant, no work.** A source without a valid `RightsGrant` cannot be ingested past quarantine, rendered or packaged. Unknown is a block, not a pass. The grant belongs to a `SourceUse` (one file, one permission, one campaign or none), so one file can serve two campaigns.
2. **Deterministic first.** LLMs only do semantic selection, narrative judgement, hooks, categorisation and ambiguous QC. Everything else is code or a specialised model.
3. **Any model, or none.** Every LLM task has a schema, validation, a fallback chain and a deterministic last resort. The pipeline finishes with every provider down (lower quality, flagged).
4. **Files and SQLite.** One box, one database (WAL), content-addressed artifacts on disk. No broker, no Kubernetes.
5. **Resumable stages.** Each stage is a pure function of what its `Stage.key` holds: its version, the settings it declares, the meaning of its inputs (not paths or times) and the models it asks. Re-running a finished stage is a no-op; a crash loses at most one stage; a result marked `degraded` can be upgraded.
6. **Scores are ranks.** No "virality %". Predictions appear only after calibration on real outcomes, with intervals.
7. **Money is integer micro-USD.** Estimated, pending, approved and received are different columns. Received needs evidence.
8. **Isolation.** Own user, own directories, own database, own GPU lease. Cannot break the original-content factory.

## Pipeline
discover -> eligibility -> ingest -> transcribe -> analyse -> select -> plan -> render -> qa (-> revise) -> package -> approve -> export or publish(off) -> measure -> reconcile -> learn

| Stage | In | Out | Kind |
|---|---|---|---|
| ingest | file + creator/grant/campaign | Source, SourceUse | ffprobe, sha256, fingerprint, rights gate |
| transcribe | Source | Transcript | ASR + diarisation adapters |
| analyse | Source | Analysis | cuts by kind, shots, webcam, screen and game regions (with how much moves in them), speaker turns, loudness/energy, silence, faces, active speaker |
| select (propose and rank) | Transcript, Analysis | Candidate[], ranked, no two alike | `single_llm`: a model picks sentence numbers, code sets the times; `deterministic` when no model answers; `hybrid` on request |
| plan | Candidate, Analysis, style | EditPlan | deterministic, seeded |
| render | EditPlan | RenderResult | ffmpeg + libass, x264 or NVENC |
| qa | RenderResult + all above | QAReport | deterministic + optional LLM; verdict `revise` changes the plan and renders again, at most twice |
| package | clip + campaign + platform | PublishPackage | rules + LLM copy with validators |

Types: `src/clipfactory/core/models.py`. Stages talk only through these. Stored types carry `schema_version`; read them with `models.load`.

## Module ownership and public functions
- `core/` config, db, artifacts, events, ids. `Config.load(path)`; `Store` (sqlite); `Artifacts.put/get`.
- `providers/` `LLM.complete(task, variables) -> validated pydantic object + Usage`; adapters: `openai_compat`, `command`, `replay`, `none`.
- `media/` `probe`, `transcribe(source, cfg)`, `diarize`, `analyse(source, cfg)`, `render(plan, source, out_dir, cfg)`.
- `editing/` `build_plan(candidate, transcript, analysis, source, style, profile, seed, use=SourceUse | None, tweaks=None) -> EditPlan`; styles are JSON in `config/styles/`; `tweaks` are corrections to one clip and are kept in the plan, so `style_of(plan)` gives everybody the same look.
- `intelligence/` `select(transcript, analysis, source, cfg, llm, k) -> Candidate[]`; `evals.with_measured(cfg)` gives the router measured scores; `learning` turns answers into advice.
- `qa/` `run_qa(...) -> QAReport`.
- `rights/` `Registry`, `RuleEngine.decide(action, context) -> Decision`; rules are data in `config/rules/`.
- `finance/` `Ledger`, `payout(campaign, qualified_views, ...)`, `model` (scenario engine).
- `opportunities/`, `distribution/`, `analytics/`, `orchestrator/`, `api/`, `cli.py`, `hermes/`.

## Service object
`clipfactory.service.Factory(cfg)` is the only way in. The CLI, HTTP API, MCP server and dashboard call it and nothing below it. Every method returns plain JSON-able data shaped `{ok, state, data, blocked_by: [{what, why, fix, who}], next: [command]}` and none raises for an expected refusal.

- `add(path, *, creator_id, grant_id, campaign_id=None, title=None, niche=None, url=None, paid=False)` quarantine, probe, hash, rights gate, register `Source` + `SourceUse`
- `run(use_id, *, clips=3, style="auto", profile="shorts", selector="auto")` enqueue the pipeline; returns the job id at once. Selectors: auto (the configured one), deterministic, single_llm, hybrid, windows (for recordings without speech)
- `status(id=None)` everything, or one source, job or clip, with progress and paths to watch
- `review(clip_id=None)` the approval queue or one clip with its quality report
- `decide(clip_id, outcome, *, credential, reasons, note, render_sha256, seconds)` a person only. An approval covers the post text on file and writes the folder for posting by hand
- `revise(clip_id, changes, *, credential=None, reasons, note, seconds)` new plan and render of the same moment: style, profile, start, end, words, hook, title, seed, crop_side, tweaks. With a credential it is on record as a person's answer
- `export(clip_id, platform=None)`, `approve_text(clip_id, platform, *, credential, text_hash=None)`, `posted(clip_id, platform, url, *, credential, ...)`
- `import_metrics(path, format)`, `received(amount_usd, *, evidence, source, credential, ...)`, `reconcile(path, format, *, credential=None, record=False)`, `prefer(winner, loser, *, credential, reasons, blind)`
- `retry(id)`, `pause(kind)`, `resume(kind)`, `cancel(id)`
- `doctor()` what is missing or unhealthy, each with one fix
- `report(kind)` quality | costs | throughput | rights | money | models | learning
- `opportunities()` ranked campaigns and sources with what blocks them

## Hard gates
publish requires ALL of: global `publishing.enabled=true`, `RuleEngine` allow, QA pass, a human approval of these bytes and words, and `operator.commercial_activation=true` (set by the operator only) unless the footage is owned and no money is attached. Every default is false.

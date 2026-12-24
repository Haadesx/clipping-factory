# ADR 0002: what changed after two independent critiques and the commercial verdict

Status: accepted, 2026-12-23. Supersedes parts of ADR 0001.

| Topic | Decision | Why |
|---|---|---|
| Purpose | Clip engine for owned, public-domain and licensed footage first; campaign features stay as records | `docs/commercial/GO_NO_GO.md` |
| GPU | Never stop, start or swap another program's engine. ASR, vision and x264 run on CPU by default; NVENC only after a live encode probe, with x264 fallback; the loaded LLM is used as it is | A lock other programs ignore protects nothing, and swapping the engine can switch off the agent that is operating us |
| Work | One worker service does the work. Commands return a job id at once | An agent's shell times out mid-render |
| Agent surface | Six verbs: `add`, `run`, `status`, `review`, `retry`, `doctor`, each answering one small JSON object. HTTP and MCP wrap the same service object | Small models misuse wide APIs |
| Approval | Human only, through an authenticated path the agent's account cannot read; bound to the exact render hash; a re-render voids it | "Only a human can set this" was a comment, not a control |
| Stage keys | stage + version + the config it declares + meaning of its inputs + prompt fingerprint. Degraded results stay eligible for upgrade | A caption colour must not re-run transcription |
| Selection | The model picks sentence ids, code owns times, vetoes sit outside the score. **`single_llm` ships as the default** (revised 2026-12-24): on dev the hybrid with pairwise judgement did not clearly beat it at about seven times the calls (`docs/SELECTION.md`). Without a usable answer the deterministic selector runs. The hybrid stays as an option | Small models invent timestamps and cluster their scores; a dearer method has to earn its place |
| Diarisation, speaker | Unknown is an answer: fall back to a two-shot or split | A wrong face is worse than a wide shot |
| Rendering | ffmpeg + libass with a sub-pixel camera path. HyperFrames or Remotion only as optional alpha overlays | Measured: ffmpeg `crop`/`zoompan` step visibly on slow pushes |
| Revision | A failed check names its own repair. The factory applies it at most twice per round, never tries the same edit twice, keeps every attempt and ends on the best | An endless loop is worse than a held clip; most repairs are a number that code already knows |
| Money switches | A post with money attached needs `publishing.enabled` and `operator.commercial_activation`. An unpaid clip of footage we own needs only the first. Licensed and public-domain footage needs both | `GO_NO_GO.md` allows unpaid posts of our own footage; the second switch is about earning |
| Rights staleness | An old check blocks packaging, not rendering; one human step can confirm several grants; idle time with blocked work raises an alarm that names the blocker | Default-deny must not mean silent zero output |
| Order | Watchable clips before more infrastructure | `LESSONS.md` |

Rejected: Postgres, Redis or Celery, Temporal or Prefect (another service to keep alive for one box); a multimodal model watching whole videos (cost per source hour); adopting an open-source clipper (the strongest are AGPL or pull AGPL in; see `docs/research/oss_survey.md`).

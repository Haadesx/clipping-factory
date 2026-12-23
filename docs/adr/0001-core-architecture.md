# ADR 0001: core architecture (proposed; under independent critique)

**Context.** One operator, one RTX 5090 box shared with an LLM router (one engine at a time, ~31 of 32 GB used when loaded) and other GPU workloads. Volumes of 5-100 clips/day.

**Proposal**
1. Python 3.12 monolith package, stages as pure functions, SQLite WAL as queue + state, content-addressed artifacts.
2. Render with ffmpeg filtergraphs + libass captions, NVENC when present, x264 otherwise. Remotion stays possible behind the renderer interface.
3. LLM layer is an OpenAI-compatible HTTP client plus `command`, `replay`, `none` adapters; tasks declared in YAML; no agent framework.
4. Highlight selection is a hybrid: LLM proposes over transcript windows, deterministic features veto, snap and re-rank.
5. ASR faster-whisper on the rig; sherpa-onnx on CPU as the portable path. Diarisation sherpa-onnx.
6. Face tracking YuNet (OpenCV) + IoU tracker; active speaker from diarisation x mouth motion; heavier ASD model optional.
7. GPU lease: file-lock + VRAM probe + production windows. Clipping yields to anything of higher priority.
8. Dashboard: static ES modules served by FastAPI, SSE for live data, no build step.
9. Permission and campaign rules are data (YAML), evaluated by a small rule engine with default-deny.

**Alternatives to weigh**: Remotion-first rendering; Celery/Redis, Temporal or Prefect; a multimodal model watching the video; adopting an OSS clipper wholesale; Postgres; a React build.

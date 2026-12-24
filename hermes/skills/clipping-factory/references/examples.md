# Real answers

Recorded from the real service with made-up files. Empty fields and long lists are cut here; `ok`, `state`, `blocked_by` and `next` are always there.
Made by `tests/unit/hermes/exam_record.py --write`; do not edit by hand.

## Bringing a file in

`clipfactory add FILE --creator self --grant GRANT`
```json
{"ok": true, "state": "added", "data": {"use_id": "use_0003", "title": "interview", "seconds": 150.0, "size": "640x360", "sound": true}, "next": ["clipfactory run use_0003"]}
```

`clipfactory add FILE --creator self --grant GRANT`
```json
{"ok": false, "state": "blocked", "blocked_by": [{"what": "permission studio-footage", "why": "there is no permission called studio-footage on file, and without one nothing may be used", "fix": "Record who gave permission and for what: clipfactory operator import FILE.json", "who": "operator"}]}
```

`clipfactory add FILE --creator self --grant GRANT`
```json
{"ok": false, "state": "quarantined", "data": {"id": "use_0001", "file": "/srv/inbox/lecture.mp4"}, "blocked_by": [{"what": "file", "why": "the file stops after 20 of 60 seconds; it was probably cut off while copying", "fix": "Copy or download it again.", "who": "operator"}], "next": ["clipfactory retry use_0001"]}
```

## Starting work

`clipfactory run USE_ID`
```json
{"ok": true, "state": "queued", "data": {"job_id": "job_0001", "use_id": "use_0003"}, "next": ["clipfactory status job_0001"]}
```

`clipfactory run USE_ID`
```json
{"ok": true, "state": "queued", "data": {"job_id": "job_0001", "use_id": "use_0003"}, "blocked_by": [{"what": "worker", "why": "no worker is running, so nothing in the queue moves", "fix": "Start it: clipfactory worker --background", "who": "operator"}], "next": ["clipfactory status job_0001"]}
```

`clipfactory run USE_ID`
```json
{"ok": false, "state": "usage", "blocked_by": [{"what": "style", "why": "there is no style called cinematic", "fix": "Use one of: auto, classroom_cards, documentary_subtle, gaming_stack, kinetic_bold, podcast_clean.", "who": "operator"}]}
```

## Looking

`clipfactory status ID`
```json
{"ok": true, "state": "running", "data": {"job": {"job_id": "job_0001", "kind": "source", "state": "running", "stage": "transcribe", "percent": 40, "seconds": 95}}, "next": ["clipfactory status job_0001"]}
```

`clipfactory status ID`
```json
{"ok": true, "state": "waiting", "data": {"worker": {"running": true, "waiting": "only 900 MB of memory is available; 2000 MB are needed"}, "jobs": {"source": {"queued": 1}}, "sources": 2}, "next": ["clipfactory status"]}
```

`clipfactory status ID`
```json
{"ok": true, "state": "done", "data": {"job": {"job_id": "job_0001", "kind": "source", "state": "done", "degraded": ["chosen by the built-in rules, which do not understand what is said"]}, "clips": [{"clip_id": "clip_0001", "state": "awaiting_approval", "title": "Why does nobody talk about the first mistake?", "from": [112.4, 145.4], "seconds": 30.8, "style": "kinetic_bold", "watch": "/srv/clipfactory/data/artifacts/84/file.mp4"}, {"clip_id": "clip_0002", "state": "awaiting_approval", "title": "Why does nobody talk about the first mistake?", "from": [67.6, 105.0], "seconds": 34.7, "style": "kinetic_bold", "watch": "/srv/clipfactory/data/artifacts/90/file.mp4"}, "... 1 more"], "steps": [{"job_id": "job_0002", "kind": "clip", "state": "done", "clip_id": "clip_0001"}, {"job_id": "job_0003", "kind": "clip", "state": "done", "clip_id": "clip_0002"}, "... 4 more"]}, "next": ["clipfactory review"]}
```

`clipfactory status ID`
```json
{"ok": true, "state": "done_with_failures", "data": {"job": {"job_id": "job_0001", "kind": "source", "state": "done", "degraded": ["chosen by the built-in rules, which do not understand what is said"]}, "clips": [{"clip_id": "clip_0001", "state": "planned", "title": "Why does nobody talk about the first mistake?", "from": [112.4, 145.4]}], "steps": [{"job_id": "job_0002", "kind": "clip", "state": "failed", "clip_id": "clip_0001", "why": "ffmpeg ended with code 187 while writing the clip"}]}, "blocked_by": [{"what": "clip", "why": "ffmpeg ended with code 187 while writing the clip", "fix": "clipfactory retry clip_0001", "who": "agent"}]}
```

`clipfactory status ID`
```json
{"ok": true, "state": "blocked", "data": {"worker": {"running": true}, "jobs": {"clip": {"done": 1}, "package": {"queued": 1}, "source": {"done": 1}}, "clips": {"awaiting_approval": 1}, "sources": 1, "alarms": [{"what": "idle", "why": "nothing can be done: 1 jobs are blocked. The permission was last checked 31 days ago; it should be checked every 30 days."}], "blocked_jobs": [{"job_id": "job_0001", "kind": "package", "clip_id": "clip_0001", "use_id": "use_0001", "platform": "youtube", "blocked_by": [{"what": "permission series-licence", "why": "The permission was last checked 31 days ago; it should be checked every 30 days.", "fix": "Open the source again and record today's check.", "who": "operator", "rule": "rights.evidence.recheck_due"}]}], "look_soon": ["permission series-licence was last checked too long ago; packaging waits for a new check"]}, "blocked_by": [{"what": "permission series-licence", "why": "The permission was last checked 31 days ago; it should be checked every 30 days.", "fix": "Open the source again and record today's check.", "who": "operator", "rule": "rights.evidence.recheck_due"}], "next": ["clipfactory review"]}
```

## Trying again

`clipfactory retry CLIP_ID`
```json
{"ok": true, "state": "queued", "data": {"clip_id": "clip_0001", "jobs": ["job_0002"]}, "next": ["clipfactory status clip_0001"]}
```

`clipfactory retry CLIP_ID`
```json
{"ok": false, "state": "nothing_to_do", "blocked_by": [{"what": "clip", "why": "nothing failed and nothing is missing here", "fix": "To change it: clipfactory revise clip_0001", "who": "operator"}]}
```

## Clips for the person

`clipfactory review`
```json
{"ok": true, "state": "ready", "data": {"to_decide": [{"clip_id": "clip_0001", "state": "awaiting_approval", "title": "Why does nobody talk about the first mistake?", "from": [112.4, 145.4], "seconds": 30.8, "style": "kinetic_bold", "watch": "/srv/clipfactory/data/artifacts/84/file.mp4", "verdict": "pass", "score": 1.0, "scorer": "fake-1"}, {"clip_id": "clip_0002", "state": "awaiting_approval", "title": "Why does nobody talk about the first mistake?", "from": [67.6, 105.0], "seconds": 34.7, "style": "kinetic_bold", "watch": "/srv/clipfactory/data/artifacts/90/file.mp4", "verdict": "pass", "score": 1.0, "scorer": "fake-1"}, "... 1 more"]}, "next": ["clipfactory review clip_0001"]}
```

`clipfactory review` for a clip
```json
{"ok": true, "state": "qa_failed", "data": {"clip_id": "clip_0001", "state": "qa_failed", "title": "Why does nobody talk about the first mistake?", "from": [112.4, 145.4], "seconds": 30.8, "style": "kinetic_bold", "watch": "/srv/clipfactory/data/artifacts/84/file.mp4", "quality": {"clip_id": "clip_0001", "scorer": "fake-1", "checks": [{"name": "hook", "status": "fail", "hard": true, "detail": "the first line only makes sense with what came before"}], "score": 0.41, "verdict": "revise", "reasons": ["the first line only makes sense with what came before"], "revision": 0}, "words": "Why does nobody talk about the first mistake? It cost us three weeks and a customer. We shipped on a Friday evening without a test. On Saturday the phone rang a ...", "edits": [{"round": 0, "verdict": "revise", "score": 0.41, "failed": ["hook"], "at": 1798027200.0}]}, "next": ["clipfactory revise clip_0001 --style STYLE"]}
```

## Health

`clipfactory doctor`
```json
{"ok": false, "state": "unhealthy", "data": {"checks": [{"what": "speech recognition", "status": "bad", "why": "no speech engine is ready, so clips would have no captions", "fix": "Install sherpa-onnx and run: python scripts/fetch_models.py"}, {"what": "model files", "status": "note", "why": "missing: speech to text, English, CPU route, finding speech, diarisation: who-changes-when, diarisation: voice embeddings, face detection", "fix": "Run: python scripts/fetch_models.py"}]}, "blocked_by": [{"what": "speech recognition", "why": "no speech engine is ready, so clips would have no captions", "fix": "Install sherpa-onnx and run: python scripts/fetch_models.py", "who": "operator"}]}
```

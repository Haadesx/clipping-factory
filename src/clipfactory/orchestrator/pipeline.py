"""What each kind of job does. A job is a list of stages with a rights question before every one.

* ``ingest``  a big file is copied and checked
* ``source``  prepare, transcribe, analyse, select; then one ``clip`` job for each moment
* ``clip``    plan, render, quality check, and again when the check says what to change; then one ``package`` job for each platform
* ``package`` title, description and labels for one platform

Every clip is its own job, so one bad clip does not stop the others. All ids come from the content, so doing a job again
after a crash finds what is already there.
"""
from __future__ import annotations

import contextlib
import json
import logging
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from clipfactory.core.artifacts import ArtifactError, Artifacts
from clipfactory.core.config import Config
from clipfactory.core.db import Store
from clipfactory.core.events import Events
from clipfactory.core.ids import Stage, content_hash, meaning_hash
from clipfactory.core.models import (
    Analysis,
    Campaign,
    Candidate,
    Clip,
    ClipState,
    EditPlan,
    Job,
    PublishPackage,
    QAReport,
    RenderResult,
    Source,
    SourceUse,
    Transcript,
    load,
)
from clipfactory.core.platforms import canonical

from . import revise
from .gate import Blocked, Gate, blocker
from .ingest import Ingest
from .records import Provenance
from .stages import Progress, Runner, _nothing
from .tools import PREPARE, Tools, style_for

log = logging.getLogger(__name__)
HEAVY, LIGHT = ("source", "clip"), ("ingest", "package")
KINDS = (*HEAVY, *LIGHT)
S = ClipState
DECIDED = (S.APPROVED, S.REJECTED, S.PUBLISHED, S.SUBMITTED, S.RETIRED)
_PATHS = {                                               # the allowed moves that lead from one state to another
    (S.QA_FAILED, S.AWAITING_APPROVAL): (S.RENDERED, S.AWAITING_APPROVAL),
    (S.AWAITING_APPROVAL, S.RENDERED): (S.PLANNED, S.RENDERED),
    (S.AWAITING_APPROVAL, S.QA_FAILED): (S.PLANNED, S.RENDERED, S.QA_FAILED),
}


class Fatal(Exception):
    """Trying again cannot help."""


@dataclass(frozen=True)
class Stored[T: BaseModel]:
    """A big result that lives in a file, with the hash of what it means."""
    value: T
    meaning: str


class Pipeline:
    def __init__(self, cfg: Config, store: Store, artifacts: Artifacts, events: Events, *, tools: Tools | None = None, gate: Gate | None = None,
                 progress: Progress = _nothing, cancel: threading.Event | None = None) -> None:
        self.cfg, self.store, self.artifacts, self.events = cfg, store, artifacts, events
        self.cancel = cancel or threading.Event()
        self.gate = gate or Gate(cfg, store)
        self.tools = tools or Tools(cfg, cancel=self.cancel, store=store)
        self.progress = progress
        self.provenance = Provenance(store)

    def execute(self, job: Job) -> dict[str, Any]:
        """Do one job. Raises ``Blocked``, ``Busy``, ``Stopped``, ``Fatal`` or whatever a stage raised."""
        work: Callable[[Job], dict[str, Any]] = {"ingest": self._ingest, "source": self._source, "clip": self._clip, "package": self._package}[job.kind]
        return work(job)

    def _runner(self, job: Job, clip_id: str | None = None) -> Runner:
        return Runner(self.cfg, self.store, self.events, job.id, clip_id, bool(job.payload.get("upgrade")), self.progress, self.cancel)

    def _report(self, stage: str) -> Callable[[float], None]:
        return lambda f: self.progress(stage, f)

    # -------------------------------------------------------------- files behind stage results
    def _keep[T: BaseModel](self, obj: T, owner: str, role: str) -> dict[str, str]:
        text = obj.model_dump_json().encode()
        self.artifacts.unref(owner, role)
        return {"file": self.artifacts.put(text, kind=role, ext=".json", owner=owner, role=role).sha256, "meaning": meaning_hash(obj)}

    def _fetch[T: BaseModel](self, model: type[T], out: dict[str, str]) -> Stored[T]:
        return Stored(load(model, self.artifacts.get(out["file"], verify=True).read_bytes()), out["meaning"])

    def _there(self, *names: str) -> Callable[[Any], bool]:
        def ok(out: Any) -> bool:
            try:
                for n in names:
                    if out.get(n):
                        ref = self.artifacts.find(out[n])
                        self.artifacts.get(out[n], verify=ref is not None and ref.size < 200_000_000)
            except ArtifactError:
                for n in names:
                    self._drop_damaged(out.get(n))
                return False
            return True
        return ok

    def _drop_damaged(self, sha: str | None) -> None:
        """A damaged file of the right size would otherwise be taken for the good one when that is stored again."""
        ref = self.artifacts.find(sha) if sha else None
        if ref is None:
            return
        try:
            self.artifacts.get(ref, verify=True)
        except ArtifactError:
            (self.artifacts.objects / ref.sha256[:2] / f"{ref.sha256}{ref.ext}").unlink(missing_ok=True)

    # -------------------------------------------------------------- ingest
    def _ingest(self, job: Job) -> dict[str, Any]:
        self.progress("ingest", 0.0)
        done = Ingest(self.cfg, self.store, self.artifacts, self.events, self.gate).finish(job.payload)
        if wants := job.payload.get("then_run"):
            start(self.store, done["use_id"], **wants)
        return done

    # -------------------------------------------------------------- source
    def _load(self, use_id: str) -> tuple[Source, SourceUse]:
        use = self.store.get(SourceUse, self.store.get_setting(f"use:{use_id}", use_id))
        source = self.store.get(Source, use.source_id) if use else None
        if use is None or source is None:
            raise Fatal(f"nothing called {use_id} has been added")
        try:
            source.path = str(self.artifacts.get(source.sha256))
        except ArtifactError as e:
            raise Fatal(f"our copy of the video is gone or damaged ({e}); add the file again") from None
        return source, use

    def understand(self, run: Runner, source: Source, use: SourceUse) -> tuple[Source, Stored[Transcript], Stored[Analysis], dict[str, Any], list[str]]:
        """Everything known about a source. The clip job calls this too; there it only reads finished results."""
        owner, missing = f"source:{source.id}", []
        self.gate.require("process", use.id, source=source, use=use)

        def prepare() -> tuple[Any, str | None]:
            path, why = self.tools.prepare(source, self._report("prepare"))
            if path is None:
                return {"file": None}, None
            from clipfactory.media.probe import probe, source_facts
            self.artifacts.unref(owner, "working_copy")
            facts = source_facts(probe(path))
            return {"file": self.artifacts.put(path, kind="working_copy", owner=owner, role="working_copy", move=True).sha256, "facts": facts, "why": why}, None

        out = run.run(PREPARE, PREPARE.key({"source": source}), use.id, prepare, usable=self._there("file")).output
        if out["file"]:
            source = source.model_copy(update=out["facts"] | {"path": str(self.artifacts.get(out["file"]))})

        self.gate.require("process", use.id, source=source, use=use)

        def transcribe() -> tuple[Any, str | None]:
            transcript, why = self.tools.transcribe(source, self._report("transcribe"))
            return self._keep(transcript, owner, "transcript"), why

        stage, inputs = self._asr_stage()
        done = run.run(stage, stage.key({"source": source} | inputs, self.cfg), use.id, transcribe, usable=self._there("file"))
        transcript = self._fetch(Transcript, done.output)
        missing += [done.degraded] if done.degraded else []

        self.gate.require("process", use.id, source=source, use=use)

        def analyse() -> tuple[Any, str | None]:
            analysis, extra = self.tools.analyse(source, transcript.value, self._report("analyse"))
            return self._keep(analysis, owner, "analysis") | extra, extra.get("missing")

        stage = self._analyse_stage()
        done = run.run(stage, stage.key({"source": source, "transcript": transcript.meaning}, self.cfg), use.id, analyse, usable=self._there("file"))
        missing += [done.degraded] if done.degraded else []
        return source, transcript, self._fetch(Analysis, done.output), done.output, missing

    def _asr_stage(self) -> tuple[Stage, dict[str, Any]]:
        from clipfactory.core.ids import sha256_file
        from clipfactory.media.asr import STAGE
        sidecar = (self.cfg.stages.get("asr") or {}).get("sidecar")
        return STAGE, {"sidecar": sha256_file(sidecar)} if sidecar else {}

    @staticmethod
    def _analyse_stage() -> Stage:
        from clipfactory.media.analyse import STAGE
        return STAGE

    def _source(self, job: Job) -> dict[str, Any]:
        p = job.payload
        source, use = self._load(p["use_id"])
        run = self._runner(job)
        self.gate.require("render", use.id, source=source, use=use)      # before hours of listening for clips that nobody may make
        self._disk(source)
        source, transcript, analysis, facts, missing = self.understand(run, source, use)
        self._fingerprints(source, use, facts, accepted=bool(p.get("accept_duplicate")))

        self.gate.require("process", use.id, source=source, use=use)
        k, selector = int(p["clips"]), p["selector"]

        def select() -> tuple[Any, str | None]:
            found, why = self.tools.select(transcript.value, analysis.value, source, k, selector)
            return [c.model_dump(mode="json") for c in found], why

        stage, model = self.tools.select_stage(selector)
        done = run.run(stage, stage.key({"source": source, "transcript": transcript.meaning, "analysis": analysis.meaning, "k": k, "selector": selector}, self.cfg, model=model),
                       use.id, select)
        missing += [done.degraded] if done.degraded else []
        candidates = [load(Candidate, json.dumps(c)) for c in done.output]
        clips = self._clips(job, source, use, candidates, transcript.meaning)
        shutil.rmtree(self.tools.work / source.id, ignore_errors=True)   # decoded sound; every result is stored by now
        out: dict[str, Any] = {"state": "selected" if clips else "nothing_found", "clips": clips, "degraded": missing}
        if not clips:
            out["why"] = "nothing in this video was found worth a clip" if transcript.value.words else "no part of this video is long enough for a clip"
        return out

    def _disk(self, source: Source) -> None:
        from .resources import disk_need, disk_room
        room = disk_room(self.cfg, disk_need(Path(source.path).stat().st_size, source.duration_s))
        if not room.ok:
            raise Blocked([blocker("disk", room.why or "", room.fix or "")])

    def _fingerprints(self, source: Source, use: SourceUse, facts: dict[str, Any], accepted: bool) -> None:
        """The same recording in another file. Two uses for two campaigns are fine; the same one twice is not."""
        stored = self.store.get(Source, source.id)
        if stored and facts.get("audio_fingerprint") and stored.audio_fingerprint != facts["audio_fingerprint"]:
            stored.audio_fingerprint, stored.video_hash = facts["audio_fingerprint"], facts.get("video_hash")
            self.store.put(stored)
        if accepted or not facts.get("audio_fingerprint") or not facts.get("video_hash"):
            return
        from clipfactory.media.fingerprint import compare_audio, compare_video
        for other in self.store.list(Source, creator_id=source.creator_id, limit=10_000):
            if other.id == source.id or not other.audio_fingerprint or not other.video_hash or other.acquired_at > source.acquired_at:
                continue
            uses = self.store.list(SourceUse, source_id=other.id, campaign_id=use.campaign_id)
            if not uses:
                continue
            sound = compare_audio(other.audio_fingerprint, facts["audio_fingerprint"])
            if not sound or sound.overlap_s < 0.8 * source.duration_s:
                continue
            picture = compare_video(other.video_hash, facts["video_hash"])
            if picture and abs(picture.offset_s - sound.offset_s) <= 2:
                raise Blocked([blocker("duplicate", f"this is the same recording as '{other.title}', which was added before in another file",
                                       f"Use the earlier one: clipfactory run {uses[0].id}. To use this copy anyway: clipfactory retry {use.id}")], "duplicate")

    def _clips(self, job: Job, source: Source, use: SourceUse, candidates: list[Candidate], transcript: str) -> list[str]:
        """Records and jobs for the chosen moments, in one transaction."""
        p, ids = job.payload, []
        with self.store.tx():
            mine = [c for c in self.store.list(Clip, use_id=use.id) if c.state is not S.RETIRED]
            for c in candidates:
                self.store.put(c)
                self.provenance.add("candidate", f"{use.id}/{c.id}", {"source_sha256": source.sha256, "start": c.start, "end": c.end, "method": c.method, "model": c.model,
                                                                      "transcript": transcript}, use.id)
                clip = self._same_moment(mine, c, p) or Clip(id="clip_" + content_hash([use.id, c.id, p["style"], p["profile"]])[:16], candidate_id=c.id, source_id=source.id,
                                                             use_id=use.id, campaign_id=use.campaign_id)
                if self.store.get(Clip, clip.id) is None:
                    self.store.put(clip)
                    self.store.set_setting(f"clip:{clip.id}", {"style": p["style"], "profile": p["profile"], "seed": 0, "words": {}, "tweaks": {}, "round": 0})
                clip = self.store.get(Clip, clip.id) or clip
                ids.append(clip.id)
                if clip.state in (S.PLANNED, S.RENDERED) or (p.get("upgrade") and clip.state not in DECIDED):
                    enqueue_once(self.store, "clip", {"run": job.id, "clip_id": clip.id, "use_id": use.id, "upgrade": p.get("upgrade", False)}, f"clip:{clip.id}",
                                 run=job.id, priority=job.priority + 1)
        return ids

    def _same_moment(self, mine: list[Clip], c: Candidate, p: dict[str, Any]) -> Clip | None:
        """Another run or selector may pick nearly the same seconds. Then the clip that exists is that moment: the quality check
        would turn a second one down as a duplicate, whatever its style. Another style of it is a revision; another profile is another clip."""
        for clip in mine:
            wants = self.store.get_setting(f"clip:{clip.id}", {})
            old = self.store.get(Candidate, clip.candidate_id)
            if old is None or wants.get("profile") != p["profile"]:
                continue
            shared = min(old.end, c.end) - max(old.start, c.start)
            if shared > 0.6 * min(old.duration, c.duration):
                return clip
        return None

    # -------------------------------------------------------------- clip
    def _clip(self, job: Job) -> dict[str, Any]:
        clip = self.store.get(Clip, job.payload["clip_id"])
        if clip is None or clip.use_id is None:
            raise Fatal("this clip is not on record")
        if clip.state in DECIDED:
            return {"state": clip.state.value, "clip_id": clip.id}
        source, use = self._load(clip.use_id)
        run = self._runner(job, clip.id)
        reader = Runner(self.cfg, self.store, self.events, job.id, None, False, self.progress, self.cancel)   # an upgrade of a clip does not redo its source
        source, transcript, analysis, _, _ = self.understand(reader, source, use)
        for _ in range(2 * revise.MOST + 3):
            candidate, wants = self.store.get(Candidate, clip.candidate_id), revise.wants_of(self.store, clip.id)
            assert candidate is not None
            try:
                got = self._edit(run, clip, candidate, wants, transcript, analysis, source, use)
            except Fatal as e:
                if len(revise.history(self.store, clip.id)) == 0 or not self._earlier(clip, wants):
                    raise
                rows = revise.note(self.store, clip.id, wants, candidate.id, verdict="impossible", score=0.0, failed=[str(e)[:300]])
                changes: dict[str, Any] = {}
            else:
                if got is None:
                    return {"state": "decided_meanwhile", "clip_id": clip.id}
                clip, plan, result, report, missing = got
                rows = revise.note(self.store, clip.id, wants, candidate.id, verdict=report.verdict, score=report.score, scorer=report.scorer, plan=plan.id, render_sha256=result.sha256,
                                   failed=[c.name for c in report.checks if c.status == "fail"])
                self.events.emit("clip.judged", clip.id, verdict=report.verdict, score=report.score, scorer=report.scorer, render=report.render_sha256, attempt=len(rows))
                changes = revise.repairs(report, candidate, wants)[0] if report.verdict == "revise" and len(rows) <= revise.MOST else {}
            if changes and (changed := self._change(clip, candidate, wants, changes, transcript.value, source, rows)):
                clip = changed
                continue
            top = revise.best([r for r in rows if r["verdict"] not in ("pending", "impossible")])
            if top["key"] == revise.edit_key(wants, candidate.id):
                break
            clip = self._return_to(clip, top)
        clip = self._judged(clip, report)
        if report.verdict in ("pass", "human_review") and self.cfg.pipeline.mode == "production":
            self.package_jobs(clip, plan.profile, run=job.payload.get("run") or job.id, priority=job.priority + 1)
        return {"state": clip.state.value, "clip_id": clip.id, "render_sha256": result.sha256, "verdict": report.verdict, "edits": len(rows), "degraded": [missing] if missing else []}

    def _earlier(self, clip: Clip, wants: dict[str, Any]) -> bool:
        """Is there an edit of this round to go back to?"""
        return any(r["round"] == wants["round"] and r["verdict"] in revise.RANK for r in revise.history(self.store, clip.id))

    def _change(self, clip: Clip, candidate: Candidate, wants: dict[str, Any], changes: dict[str, Any], transcript: Transcript, source: Source,
                rows: list[dict[str, Any]]) -> Clip | None:
        """What the quality check asked for, put on record. None when that edit was tried before, or a person decided meanwhile."""
        new = revise.moved(candidate, changes, source.duration_s, transcript)
        if revise.edit_key(wants | {k: v for k, v in changes.items() if k == "tweaks"}, new.id) in {r["key"] for r in rows}:
            return None
        with self.store.tx():
            now = self.store.get(Clip, clip.id)
            if now is None or now.state in DECIDED:
                return None
            now, after = revise.apply(self.store, now, changes, new)
            revise.note(self.store, clip.id, after, new.id, verdict="pending", score=0.0, changes=changes, by="factory")
            self.events.emit("clip.revised", clip.id, changes=changes, by="factory")
        return now

    def _return_to(self, clip: Clip, row: Any) -> Clip:
        """No later edit was better, so the earlier one stands."""
        with self.store.tx():
            now = self.store.get(Clip, clip.id)
            assert now is not None
            now.candidate_id = row["candidate_id"]
            self.store.set_setting(f"clip:{clip.id}", row["wants"])
            return self.store.put(now)

    def _edit(self, run: Runner, clip: Clip, candidate: Candidate, wants: dict[str, Any], transcript: Stored[Transcript], analysis: Stored[Analysis], source: Source,
              use: SourceUse) -> tuple[Clip, EditPlan, RenderResult, QAReport, str | None] | None:
        """Plan, render and check once. None when a person decided about the clip while we worked."""
        words = respell(transcript.value, wants["words"]) if wants["words"] else transcript.value
        self.gate.require("render", clip.id, source=source, use=use, candidate=candidate)
        plan, style = self._plan(run, clip, candidate, transcript.meaning, words, analysis, source, use, wants)
        self.gate.require("render", clip.id, source=source, use=use, candidate=candidate)
        result = self._render(run, clip, plan, style, source)
        now = self._rendered(clip, plan, result)
        if now is None:
            return None
        self.provenance.add("clip", clip.id, {"render_sha256": result.sha256, "plan": plan.id, "encoder": result.encoder, "tools": result.tools}, f"{use.id}/{candidate.id}")
        report, missing = self._qa(run, now, result, plan, transcript.meaning, words, analysis, source, use)
        return now, plan, result, report, missing

    def _plan(self, run: Runner, clip: Clip, candidate: Candidate, transcript: str, words: Transcript, analysis: Stored[Analysis], source: Source, use: SourceUse,
              wants: dict[str, Any]) -> tuple[EditPlan, Any]:
        from clipfactory.editing import PlanError, load_profile, load_style
        profile, refused = load_profile(wants["profile"]), []
        first = style_for(analysis.value, source, candidate.start, candidate.end)
        # With "auto" a look that cannot show this moment (words too fast for its pages, say) gives way to the next one.
        for name in [wants["style"]] if wants["style"] != "auto" else dict.fromkeys([first, "podcast_clean", "documentary_subtle", "kinetic_bold"]):
            style = load_style(name, profile.aspect)
            try:
                return self._plan_as(run, clip, candidate, transcript, words, analysis, source, use, wants, name, style, profile), style
            except PlanError as e:
                refused.append(f"{name}: {e}")
        raise Fatal(f"no valid edit exists for this moment ({'; '.join(refused)})"[:1500])

    def _plan_as(self, run: Runner, clip: Clip, candidate: Candidate, transcript: str, words: Transcript, analysis: Stored[Analysis], source: Source, use: SourceUse,
                 wants: dict[str, Any], name: str, style: Any, profile: Any) -> EditPlan:
        from clipfactory.editing.plan import STAGE
        inputs = {"candidate": candidate, "transcript": transcript, "words": wants.get("words") or None, "analysis": analysis.meaning, "source": source, "use": use,
                  "style": style, "profile": profile, "seed": wants["seed"], "tweaks": wants["tweaks"]}

        def work() -> tuple[Any, str | None]:
            plan = self.tools.plan(candidate, words, analysis.value, source, use, name, wants["profile"], int(wants["seed"]), wants["tweaks"])
            return self.store.put(plan).model_dump(mode="json"), None

        return load(EditPlan, json.dumps(run.run(STAGE, STAGE.key(inputs), clip.id, work).output))

    def _render(self, run: Runner, clip: Clip, plan: EditPlan, style: Any, source: Source) -> RenderResult:
        from clipfactory.media.render import STAGE

        def work() -> tuple[Any, str | None]:
            out = self.tools.work / f"render-{plan.id}"
            shutil.rmtree(out, ignore_errors=True)       # whatever a killed render left
            try:
                r = self.tools.render(plan, source, out, self._report("render"))
                for role in ("video", "thumbnail", "captions"):
                    self.artifacts.unref(clip.id, role)
                files = {role: self.artifacts.put(Path(p), kind=kind, owner=clip.id, role=role, move=True).sha256
                         for role, kind, p in (("thumbnail", "thumbnail", r.thumbnail_path), ("captions", "captions", r.captions_path), ("video", "render", r.path)) if p}
                if files["video"] != r.sha256:
                    raise RuntimeError("the finished file changed before it was stored")
                r = r.model_copy(update={"path": str(self.artifacts.get(files["video"])), "thumbnail_path": str(self.artifacts.get(files["thumbnail"])) if "thumbnail" in files else None,
                                         "captions_path": str(self.artifacts.get(files["captions"])) if "captions" in files else None})
                self.store.put(r)
            finally:
                shutil.rmtree(out, ignore_errors=True)
            return {"render": r.model_dump(mode="json")} | files, None

        out = run.run(STAGE, STAGE.key({"plan": plan, "source": source, "style": style}, self.cfg), clip.id, work, usable=self._there("video", "thumbnail", "captions")).output
        with self.store.tx():
            for role in ("video", "thumbnail", "captions"):   # a reused render may be an earlier edit, or have been made for another clip
                if out.get(role):
                    self.artifacts.unref(clip.id, role)
                    self.artifacts.ref(out[role], clip.id, role)
        return load(RenderResult, json.dumps(out["render"]))

    def _rendered(self, clip: Clip, plan: EditPlan, result: RenderResult) -> Clip | None:
        with self.store.tx():
            now = self.store.get(Clip, clip.id)
            assert now is not None
            if now.state in DECIDED:                     # a person decided, or it was retired, while we worked
                return None
            if now.render_sha256 == result.sha256 and now.plan_id == plan.id and now.state is not S.PLANNED:
                return now
            if now.state is not S.PLANNED:
                now = self.store.set_clip_state(clip.id, S.PLANNED)
            now.plan_id = plan.id
            self.store.put(now)
            return self.store.set_clip_state(clip.id, S.RENDERED, render_sha256=result.sha256)

    def _qa(self, run: Runner, clip: Clip, result: RenderResult, plan: EditPlan, transcript: str, words: Transcript, analysis: Stored[Analysis], source: Source,
            use: SourceUse) -> tuple[QAReport, str | None]:
        stage, model = self.tools.qa_stage()

        def work() -> tuple[Any, str | None]:
            report, why = self.tools.qa(clip, result, plan, words, analysis.value, source, use)
            if report.render_sha256 != result.sha256:
                raise RuntimeError("the quality report is about another file")
            return report.model_dump(mode="json"), why

        done = run.run(stage, stage.key({"clip": clip.id, "render": result, "plan": plan, "use": use, "transcript": transcript, "analysis": analysis.meaning}, self.cfg, model=model), clip.id, work)
        with self.store.tx():                            # outside the stage: a crash in between must not leave the same report twice
            before = next(iter(self.store.list(QAReport, clip_id=clip.id, order="revision", desc=True, limit=1)), None)
            report = load(QAReport, json.dumps(done.output)).model_copy(update={"clip_id": clip.id, "revision": before.revision if before else 0})
            if before != report:
                report = self.store.put(report.model_copy(update={"revision": before.revision + 1 if before else 0}))
        with contextlib.suppress(Exception):
            self._sheet(clip, result, plan)
        return report, done.degraded

    def _sheet(self, clip: Clip, result: RenderResult, plan: EditPlan) -> None:
        """A contact sheet for whoever reviews. Nice to have: a failure is not an error."""
        from clipfactory.editing import load_profile
        from clipfactory.editing.sheet import contact_sheet
        role = f"sheet:{result.sha256[:12]}"
        if role in self.artifacts.refs(clip.id):
            return
        path = contact_sheet(result.path, self.tools.work / f"{clip.id}.jpg", profile=load_profile(plan.profile), title=clip.id)
        self.artifacts.put(path, kind="sheet", owner=clip.id, role=role, move=True)

    def _judged(self, clip: Clip, report: QAReport) -> Clip:
        want = S.AWAITING_APPROVAL if report.verdict in ("pass", "human_review") else S.QA_FAILED
        with self.store.tx():
            now = self.store.get(Clip, clip.id)
            assert now is not None
            if now.state is want or now.state in DECIDED or now.render_sha256 != report.render_sha256:
                return now
            for step in _PATHS.get((now.state, want), (want,)):
                now = self.store.set_clip_state(clip.id, step)
        return now

    # -------------------------------------------------------------- package
    def platforms(self, profile: str) -> list[str]:
        """The configured platforms, or the one the profile is made for."""
        from clipfactory.editing import load_profile
        return list(dict.fromkeys(canonical(p) for p in self.cfg.pipeline.platforms or [load_profile(profile).platform]))

    def package_jobs(self, clip: Clip, profile: str, *, run: str, priority: int = 0) -> None:
        for platform in self.platforms(profile):
            enqueue_once(self.store, "package", {"run": run, "clip_id": clip.id, "use_id": clip.use_id, "platform": platform, "render_sha256": clip.render_sha256},
                         f"package:{clip.id}:{platform}:{(clip.render_sha256 or '')[:16]}", run=run, priority=priority)

    def _package(self, job: Job) -> dict[str, Any]:
        from clipfactory.rights import ClipFacts
        clip, platform = self.store.get(Clip, job.payload["clip_id"]), job.payload["platform"]
        if clip is None or clip.use_id is None:
            raise Fatal("this clip is not on record")
        if clip.render_sha256 != job.payload["render_sha256"] or clip.state in (S.REJECTED, S.RETIRED):
            return {"state": "superseded", "clip_id": clip.id}
        source, use = self._load(clip.use_id)
        candidate = self.store.get(Candidate, clip.candidate_id)
        campaign = self.store.get(Campaign, use.campaign_id) if use.campaign_id else None
        render = next(iter(self.store.list(RenderResult, sha256=clip.render_sha256)), None)
        qa = self.store.list(QAReport, clip_id=clip.id, order="revision", desc=True, limit=1)
        assert candidate is not None and render is not None
        # ``add`` refuses paid work without a campaign, so a use without one is known to be unpaid.
        facts = ClipFacts(id=clip.id, duration_s=render.duration_s, paid=campaign is not None or bool(use.disclosure), qa_verdict=qa[0].verdict if qa else None,
                          human_approved=clip.state is S.APPROVED)
        ask = {"source": source, "use": use, "candidate": candidate, "clip": facts, "platform": platform}
        self.gate.require("package", f"{clip.id}/{platform}", **ask)
        stage = Stage("package", 1, ("stages.package", "stages.distribution"))
        registry = self.gate.registry.repo
        plan = self.store.get(EditPlan, clip.plan_id or "")

        def work() -> tuple[Any, str | None]:
            package, why = self.tools.package(clip, candidate, use, campaign, platform, grant=registry.get_grant(use.grant_id or ""), creator=registry.get_creator(source.creator_id),
                                              source=source, plan=plan)
            self.gate.require("package", f"{clip.id}/{platform}", package=package, **ask)
            return self.store.put(package.model_copy(update={"clip_id": clip.id, "platform": platform})).model_dump(mode="json"), why

        inputs = {"clip": clip.id, "render": clip.render_sha256, "candidate": candidate, "use": use, "campaign": campaign, "platform": platform}
        done = self._runner(job, clip.id).run(stage, stage.key(inputs, self.cfg), f"{clip.id}/{platform}", work)
        package = load(PublishPackage, json.dumps(done.output))
        self.provenance.add("package", f"{clip.id}/{platform}", {"render_sha256": clip.render_sha256, "package": content_hash(package)}, clip.id)
        return {"state": "packaged", "clip_id": clip.id, "platform": platform, "degraded": [done.degraded] if done.degraded else []}


# ---------------------------------------------------------------------- helpers
def enqueue_once(store: Store, kind: str, payload: dict[str, Any], key: str, *, run: str, priority: int = 0) -> str:
    """One job per key and run, whatever its state: a parent that is repeated after a crash adds no second one."""
    with store.tx() as c:
        row = c.execute("SELECT id FROM jobs WHERE dedupe_key=? AND json_extract(payload, '$.run')=? LIMIT 1", (key, run)).fetchone()
        return row["id"] if row else store.enqueue(kind, payload, dedupe_key=key, priority=priority)


def start(store: Store, use_id: str, *, clips: int, style: str, profile: str, selector: str, depends_on: tuple[str, ...] = (), **more: Any) -> str:
    """Queue a run. The same question while one is queued or running gives the same job."""
    wants = {"use_id": use_id, "clips": clips, "style": style, "profile": profile, "selector": selector} | more
    return store.enqueue("source", wants, dedupe_key="source:" + content_hash(wants)[:32], depends_on=depends_on)


def respell(transcript: Transcript, words: dict[str, str]) -> Transcript:
    """Caption corrections a person or model asked for: {"heard": "right"}. Times stay; case and punctuation around a word too."""
    table = {k.casefold().strip(".,!?;:\"'"): v for k, v in words.items()}
    out = transcript.model_copy(deep=True)
    for seg in out.segments:
        for w in seg.words:
            core = w.text.strip(".,!?;:\"'")
            if core and (new := table.get(core.casefold())) is not None:
                w.text = w.text.replace(core, new, 1)
        if seg.words:
            seg.text = " ".join(w.text for w in seg.words)
    return out


__all__ = ["DECIDED", "HEAVY", "KINDS", "LIGHT", "Fatal", "Pipeline", "enqueue_once", "respell", "start"]

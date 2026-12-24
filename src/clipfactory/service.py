"""The factory's one front door. CLI, HTTP API, MCP server and dashboard call this and nothing below it.

Every method answers plain JSON-able data: ``{ok, state, data, blocked_by: [{what, why, fix, who}], next: [command]}``.
A refusal that can be expected is an answer, not an exception.
"""
from __future__ import annotations

import functools
import json
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from clipfactory.core.artifacts import ArtifactError, ArtifactRef, Artifacts, QuotaExceeded
from clipfactory.core.config import Config, ConfigError
from clipfactory.core.db import ConflictError, Store
from clipfactory.core.events import Events
from clipfactory.core.ids import content_hash
from clipfactory.core.models import (
    Actor,
    Campaign,
    Candidate,
    Clip,
    ClipState,
    EditPlan,
    Job,
    LedgerKind,
    Preference,
    PublishPackage,
    QAReport,
    Source,
    SourceUse,
    Transcript,
    load,
)
from clipfactory.orchestrator import reports
from clipfactory.orchestrator import revise as edits
from clipfactory.orchestrator.alive import is_running, note_of
from clipfactory.orchestrator.approval import Authority, NotAuthorised
from clipfactory.orchestrator.gate import Blocked, Gate, blocker
from clipfactory.orchestrator.ingest import Ingest, Quarantined, StillChanging
from clipfactory.orchestrator.operator import Operator
from clipfactory.orchestrator.pipeline import DECIDED, KINDS, start
from clipfactory.orchestrator.records import SqliteLedger
from clipfactory.orchestrator.tools import OLD_NAMES, SELECTORS
from clipfactory.rights import RightsError

S = ClipState
Reply = dict[str, Any]
PAUSABLE = {"all": "*", "sources": "source", "clips": "clip", "packages": "package", "ingest": "ingest"} | {k: k for k in KINDS} | {"*": "*"}
REFUSED_ADDS = "adds.refused"                            # setting: files nobody could bring in, newest last
_CHANGES = {"style", "start", "end", "words", "hook", "title", "profile", "seed", "crop_side", "tweaks"}
_NO_WORKER = blocker("worker", "no worker is running, so nothing in the queue moves", "Start it: clipfactory worker --background")


def answer(ok: bool, state: str, data: Any = None, blocked_by: Sequence[Mapping[str, str]] = (), next: Sequence[str] = ()) -> Reply:  # noqa: A002
    return {"ok": ok, "state": state, "data": data if data is not None else {}, "blocked_by": [dict(b) for b in blocked_by], "next": list(next)}


def refuse(what: str, why: str, fix: str, *, state: str = "blocked", who: str = "operator", next: Sequence[str] = ()) -> Reply:  # noqa: A002
    return answer(False, state, blocked_by=[blocker(what, why, fix, who)], next=next)


def _polite[**P](fn: Callable[P, Reply]) -> Callable[P, Reply]:
    """Turn the refusals we know into answers."""
    @functools.wraps(fn)
    def call(*a: P.args, **k: P.kwargs) -> Reply:
        try:
            return fn(*a, **k)
        except Blocked as e:
            return answer(False, e.state, blocked_by=e.blocked_by)
        except NotAuthorised as e:
            return refuse("approval", e.why, e.fix, state="needs_person")
        except QuotaExceeded as e:
            return refuse("disk", str(e), "Free space, or raise artifacts.quota_gb.")
        except ConflictError as e:
            return refuse("record", str(e), "Look at it again: clipfactory status", state="changed")
        except RightsError as e:
            return refuse("permission", str(e), "See: clipfactory report rights")
        except ConfigError as e:
            return refuse("config", str(e), "Correct the config file, then run: clipfactory config check", state="bad_config")
    return call


class Factory:
    def __init__(self, cfg: Config, *, clock: Callable[[], float] = time.time) -> None:
        self.cfg = cfg
        self.store = Store.open(cfg, clock=clock)
        self.artifacts = Artifacts.open(cfg, self.store)
        self.events = Events(self.store, cfg.paths.resolved("events"))
        self.gate = Gate(cfg, self.store)
        self.authority = Authority(cfg, self.store)
        self.desk = Operator(self.store, self.gate, self.authority)
        self._ingest = Ingest(cfg, self.store, self.artifacts, self.events, self.gate)

    def close(self) -> None:
        self.store.close()

    def __enter__(self) -> Factory:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -------------------------------------------------------------- add
    @_polite
    def add(self, path: str | Path, *, creator_id: str, grant_id: str, campaign_id: str | None = None, title: str | None = None, niche: str | None = None,
            url: str | None = None, paid: bool = False) -> Reply:
        """Bring in a file. Small files are checked at once; bigger ones by the worker, under the id given back now.
        A refusal stays on the list of ``status`` until the file comes in or a person takes it off the list."""
        asked = {"creator_id": creator_id, "grant_id": grant_id, "campaign_id": campaign_id, "title": title, "niche": niche, "url": url, "paid": paid}
        reply = self._add(path, asked)
        if reply["ok"] or reply["state"] == "quarantined":   # a file in quarantine has a record of its own
            self._forget_adds(lambda r: r["path"] == str(Path(path).expanduser().resolve()))
        elif reply["blocked_by"]:
            self.note_refused(path, reply["blocked_by"], asked)
        return reply

    @_polite
    def _add(self, path: str | Path, asked: Mapping[str, Any]) -> Reply:
        if asked["paid"] and not asked["campaign_id"]:
            return refuse("campaign", "paid work needs the campaign that pays, because it decides the label viewers see", "Give the campaign with --campaign.")
        return self._bring_in(self._ingest.ticket(path, **{k: v for k, v in asked.items() if k != "paid"}))

    # -------------------------------------------------------------- files that were refused
    def note_refused(self, path: str | Path, blocked_by: Sequence[Mapping[str, str]], asked: Mapping[str, Any] | None = None) -> str:
        """Keep a refused file where a person will see it. Without ``asked`` it can be read and dismissed, but not tried again."""
        real = str(Path(path).expanduser().resolve())
        row = {"id": "add_" + content_hash([real, bool(asked), (asked or {}).get("campaign_id")])[:16], "path": real,
               "blocked_by": [{k: v.replace(real, Path(real).name) for k, v in b.items()} for b in blocked_by],     # pages show this, and a path says nothing there
               
               "asked": dict(asked) if asked else None, "at": round(self.store.clock(), 1)}
        with self.store.tx():
            rows = self.store.get_setting(REFUSED_ADDS, [])
            before = next((r for r in rows if r["id"] == row["id"]), None)
            self.store.set_setting(REFUSED_ADDS, [*(r for r in rows if r["id"] != row["id"]), row][-50:])
        if before is None or before["blocked_by"] != row["blocked_by"]:
            self.events.emit("ingest.refused", row["id"], level="warning", file=Path(real).name, why=row["blocked_by"][0]["why"])
        return row["id"]

    def _forget_adds(self, which: Callable[[dict[str, Any]], bool]) -> int:
        with self.store.tx():
            rows = self.store.get_setting(REFUSED_ADDS, [])
            left = [r for r in rows if not which(r)]
            if len(left) < len(rows):
                self.store.set_setting(REFUSED_ADDS, left)
        return len(rows) - len(left)

    def _refused_add(self, some_id: str) -> dict[str, Any] | None:
        return next((r for r in self.store.get_setting(REFUSED_ADDS, []) if r["id"] == some_id), None)

    @_polite
    def dismiss(self, id: str) -> Reply:  # noqa: A002
        """Take a file that was refused off the list. The event about it stays, and so does the file itself."""
        if self._refused_add(id):
            self._forget_adds(lambda r: r["id"] == id)
        elif self._ingest.ticket_of(id):
            self._ingest.forget(id)
        else:
            return self._unknown(id)
        self.events.emit("ingest.dismissed", id)
        return answer(True, "dismissed", {"id": id}, next=["clipfactory status"])

    def _bring_in(self, ticket: dict[str, Any]) -> Reply:
        if not self._ingest.inline(ticket):
            job_id = self.store.enqueue("ingest", ticket, dedupe_key=f"ingest:{ticket['path']}:{ticket['size']}:{ticket['mtime_ns']}:{ticket['campaign_id'] or ''}")
            job = self.store.job(job_id)
            assert job is not None
            use_id = job.payload["use_id"]
            return answer(True, "queued", {"use_id": use_id, "job_id": job_id, "why": "the file is big, so the worker copies and checks it"},
                          self._worker_note(), [f"clipfactory run {use_id}", f"clipfactory status {use_id}"])
        try:
            done = self._ingest.finish(ticket)
        except Quarantined as e:
            return answer(False, "quarantined", {"id": ticket["use_id"], "file": ticket["path"]}, [blocker("file", e.why, e.fix)], [f"clipfactory retry {ticket['use_id']}"])
        except StillChanging as e:
            return refuse("file", str(e), "Wait until the copy is finished, then add it again.", state="busy")
        source = self.store.get(Source, done["source_id"])
        assert source is not None
        return answer(True, done["state"], {"use_id": done["use_id"], "source_id": source.id, "title": source.title, "seconds": round(source.duration_s, 1),
                                            "size": f"{source.width}x{source.height}", "sound": source.has_audio}, next=[f"clipfactory run {done['use_id']}"])

    # -------------------------------------------------------------- run
    @_polite
    def run(self, use_id: str, *, clips: int = 3, style: str = "auto", profile: str = "shorts", selector: str = "auto") -> Reply:
        from clipfactory.editing.styles import names
        selector = OLD_NAMES.get(selector, selector)
        if not 1 <= clips <= 30:
            return refuse("clips", f"{clips} clips cannot be made in one run", "Ask for 1 to 30.", state="usage")
        for what, value, known in (("style", style, ["auto", *names("styles")]), ("profile", profile, names("profiles")), ("selector", selector, list(SELECTORS))):
            if value not in known:
                return refuse(what, f"there is no {what} called {value}", f"Use one of: {', '.join(known)}.", state="usage")
        use = self._use(use_id)
        waits: tuple[str, ...] = ()
        if use is None:
            pending = self._pending_ingest(use_id)
            if pending is None:
                return self._unknown(use_id)
            if pending.state != "queued" and pending.state != "running":
                return refuse("file", pending.error or "the file was not accepted", f"See: clipfactory status {use_id}", state="quarantined")
            waits = (pending.id,)
        else:
            use_id = use.id
            source = self.store.get(Source, use.source_id)
            for step in ("process", "render"):           # hours of listening are wasted when no clip may be made afterwards
                answered = self.gate.ask(step, self.gate.context(source=source, use=use))
                if not answered.ok:
                    return answer(False, "blocked", {"use_id": use_id}, answered.blocked_by)
        job_id = start(self.store, use_id, clips=clips, style=style, profile=profile, selector=selector, depends_on=waits)
        return answer(True, "queued", {"job_id": job_id, "use_id": use_id}, self._worker_note(), [f"clipfactory status {job_id}"])

    def _worker_note(self) -> list[dict[str, str]]:
        return [] if is_running(self.cfg) else [_NO_WORKER]

    # -------------------------------------------------------------- finding things
    def _use(self, some_id: str) -> SourceUse | None:
        if use := self.store.get(SourceUse, self.store.get_setting(f"use:{some_id}", some_id)):
            return use
        uses = self.store.list(SourceUse, source_id=some_id)
        return uses[0] if len(uses) == 1 else None

    def _pending_ingest(self, use_id: str) -> Job | None:
        row = self.store.conn.execute("SELECT id FROM jobs WHERE kind='ingest' AND json_extract(payload, '$.use_id')=? ORDER BY created_at DESC LIMIT 1", (use_id,)).fetchone()
        return self.store.job(row["id"]) if row else None

    def _jobs_of(self, field: Literal["use_id", "clip_id", "run"], value: str) -> list[Job]:
        rows = self.store.conn.execute(f"SELECT id FROM jobs WHERE json_extract(payload, '$.{field}')=? ORDER BY created_at, rowid", (value,)).fetchall()
        return [j for r in rows if (j := self.store.job(r["id"]))]

    @staticmethod
    def _unknown(some_id: str) -> Reply:
        return refuse("id", f"nothing here is called {some_id}", "See what there is: clipfactory status", state="not_found", next=["clipfactory status"])

    # -------------------------------------------------------------- status
    @_polite
    def status(self, id: str | None = None) -> Reply:  # noqa: A002
        if id is None:
            return self._overview()
        if job := self.store.job(id):
            return self._job_status(job)
        if clip := self.store.get(Clip, id):
            return self._clip_status(clip)
        if use := self._use(id):
            return self._use_status(use)
        if t := self._ingest.ticket_of(id):
            return answer(False, "quarantined", {"id": id, "file": t["path"], "at": t["at"]}, [blocker("file", t["why"], t["fix"])], [f"clipfactory retry {id}"])
        if job := self._pending_ingest(id):
            return self._job_status(job)
        if a := self._refused_add(id):
            return answer(False, "blocked", {"id": id, "file": a["path"], "at": a["at"]}, a["blocked_by"], [f"clipfactory retry {id}"] if a["asked"] else [])
        if uses := self.store.list(SourceUse, source_id=id):
            return answer(True, "several_uses", {"source_id": id, "uses": [{"use_id": u.id, "campaign_id": u.campaign_id, "grant_id": u.grant_id} for u in uses]},
                          next=[f"clipfactory status {uses[0].id}"])
        return self._unknown(id)

    def _worker_state(self) -> dict[str, Any]:
        seen = note_of(self.cfg)
        if seen is None:
            return {"running": False}
        busy = {r["id"] for r in self.store.conn.execute("SELECT id FROM jobs WHERE state='running'")}   # the file may be a second old
        return {"running": True, "doing": [d for d in seen["doing"] if d["job"] in busy], "waiting": seen["waiting"], "seconds_since_sign_of_life": round(seen["age_s"], 1)}

    def _overview(self) -> Reply:
        jobs = self.store.queue_counts()
        clips = {r["state"]: r["n"] for r in self.store.conn.execute("SELECT state, count(*) n FROM clips GROUP BY state")}
        blocked = self._blocked_jobs()
        failed = [{"job_id": j.id, "kind": j.kind, "clip_id": j.payload.get("clip_id"), "use_id": j.payload.get("use_id"), "why": (j.error or "")[:300], "tries": j.attempts}
                  for j in self.store.jobs(state="dead", dead_reason=("attempts", "fatal"), limit=20)]
        worker, reasons = self._worker_state(), _unique(b for j in blocked for b in j["blocked_by"])
        waiting_jobs = sum(v.get("queued", 0) for v in jobs.values()) - len(blocked)
        alarms = []
        if blocked and not waiting_jobs and not worker.get("doing"):
            alarms.append({"what": "idle", "why": f"nothing can be done: {len(blocked)} jobs are blocked. {reasons[0]['why']}" if reasons else "all jobs are blocked"})
        if worker["running"] and worker.get("seconds_since_sign_of_life", 0) > 120:
            alarms.append({"what": "worker", "why": "the worker has not reported for more than two minutes"})
        paused = self.store.get_setting("queue.paused", [])
        quarantined = self._ingest.quarantined()
        data = {"worker": worker, "jobs": jobs, "paused": ["everything" if p == "*" else p for p in paused], "clips": clips, "sources": len(self.store.list(SourceUse, limit=100_000)),
                "alarms": alarms, "failed": failed, "quarantined": quarantined[-20:],
                "refused_adds": [{"id": r["id"], "file": r["path"], "at": r["at"], "can_retry": bool(r["asked"]), "blocked_by": r["blocked_by"]} for r in self.store.get_setting(REFUSED_ADDS, [])[-20:]],
                "blocked_jobs": blocked[:20],
                "look_soon": [f"permission {g.id} was last checked too long ago; packaging waits for a new check" for g in self.gate.registry.revalidation_due(self._today())]}
        to_review = clips.get("awaiting_approval", 0)
        steps = (["clipfactory worker --background"] if waiting_jobs and not worker["running"] else []) + (["clipfactory review"] if to_review else []) + (
            [f"clipfactory status {failed[0]['clip_id'] or failed[0]['job_id']}"] if failed else [])
        state = "paused" if "*" in paused else "working" if worker.get("doing") else "stopped" if waiting_jobs and not worker["running"] else "blocked" if blocked and not waiting_jobs else \
            "waiting" if waiting_jobs else "idle"
        steps = steps or ["clipfactory status" if waiting_jobs or worker.get("doing") else "clipfactory add FILE --creator ID --grant ID"]
        return answer(True, state, data, reasons + ([_NO_WORKER] if waiting_jobs and not worker["running"] else []), steps)

    def _today(self) -> Any:
        from datetime import UTC, datetime
        return datetime.fromtimestamp(self.store.clock(), UTC).date()

    def _blocked_jobs(self, only: Sequence[Job] | None = None) -> list[dict[str, Any]]:
        if only is None:
            rows = self.store.conn.execute("SELECT id FROM jobs WHERE state='queued' AND error LIKE 'blocked:%' ORDER BY created_at").fetchall()
            only = [j for r in rows if (j := self.store.job(r["id"]))]
        return [{"job_id": j.id, "kind": j.kind, "clip_id": j.payload.get("clip_id"), "use_id": j.payload.get("use_id"), "platform": j.payload.get("platform"),
                 "blocked_by": self._why_blocked(j)} for j in only if _is_blocked(j)]

    def _why_blocked(self, job: Job) -> list[dict[str, str]]:
        last = self.store.conn.execute("SELECT json FROM events WHERE kind='job.blocked' AND subject=? ORDER BY id DESC LIMIT 1", (job.id,)).fetchone()
        return json.loads(last[0])["blocked_by"] if last else [blocker("job", (job.error or "").removeprefix("blocked: "), "See: clipfactory doctor")]

    def _job_row(self, job: Job) -> dict[str, Any]:
        row: dict[str, Any] = {"job_id": job.id, "kind": job.kind, "state": "blocked" if _is_blocked(job) else "failed" if job.state == "dead" else job.state}
        for k in ("clip_id", "platform"):
            if job.payload.get(k):
                row[k] = job.payload[k]
        if job.state == "running":
            for d in self._worker_state().get("doing", []):
                if d["job"] == job.id:
                    row |= {"stage": d["stage"], "percent": d["percent"], "seconds": d["seconds"]}
        if job.error:
            row["why"] = job.error.removeprefix("blocked: ")[:500]
        if isinstance(job.result, dict) and job.result.get("degraded"):
            row["degraded"] = job.result["degraded"]
        return row

    def _job_status(self, job: Job) -> Reply:
        family = [job]
        clips: list[str] = []
        if job.kind == "source":
            clips = (job.result or {}).get("clips", [])
            family += [j for j in self._jobs_of("run", job.id) if j.id != job.id]
            family += [j for c in clips for j in self._jobs_of("clip_id", c) if all(j.id != f.id for f in family)]
        elif job.payload.get("clip_id"):
            clips = [job.payload["clip_id"]]
        rows = [self._job_row(j) for j in family]
        # A clip's earlier, failed try does not matter once a later one went through.
        latest = {(r["kind"], r.get("clip_id"), r.get("platform")): r for r in rows}.values()
        states = {r["state"] for r in latest}
        state = ("running" if "running" in states else "queued" if "queued" in states else "failed" if job.state == "dead" else "cancelled" if job.state == "cancelled" else
                 "blocked" if "blocked" in states else "done_with_failures" if "failed" in states else "done")
        blocks = _unique(b for b in (x for j in self._blocked_jobs(family) for x in j["blocked_by"]))
        blocks += [blocker(r["kind"], r["why"], _way_out(r), "agent") for r in latest if r["state"] == "failed" and r.get("why")]
        data = {"job": rows[0], "clips": [self._clip_row(c) for i in clips if (c := self.store.get(Clip, i))], "steps": rows[1:]}
        if isinstance(job.result, dict) and job.result.get("why"):
            data["why"] = job.result["why"]
        steps = ["clipfactory review"] if any(c["state"] == "awaiting_approval" for c in data["clips"]) else [f"clipfactory status {job.id}"] if state in ("running", "queued") else []
        return answer(state not in ("failed", "cancelled"), state, data, blocks + (self._worker_note() if state == "queued" else []), steps)

    def _clip_row(self, clip: Clip) -> dict[str, Any]:
        files = self.artifacts.refs(clip.id)
        cand, plan = self.store.get(Candidate, clip.candidate_id), self.store.get(EditPlan, clip.plan_id) if clip.plan_id else None
        row: dict[str, Any] = {"clip_id": clip.id, "state": clip.state.value, "title": cand.title if cand else None,
                               "from": [round(cand.start, 1), round(cand.end, 1)] if cand else None}
        if clip.render_sha256 and plan:
            row |= {"seconds": round(plan.out_duration, 1), "style": plan.style, "watch": self._file(clip.render_sha256), "render_sha256": clip.render_sha256,
                    "sheet": self._file(files.get(f"sheet:{clip.render_sha256[:12]}")), "captions": self._file(files.get("captions"))}
        return row

    def _file(self, ref: ArtifactRef | str | None) -> str | None:
        try:
            return str(self.artifacts.get(ref)) if ref else None
        except ArtifactError:
            return None

    def _use_status(self, use: SourceUse) -> Reply:
        source = self.store.get(Source, use.source_id)
        assert source is not None
        now = self.gate.ask("process", self.gate.context(source=source, use=use))
        runs = [j for j in self._jobs_of("use_id", use.id) if j.kind == "source"]
        clips = self.store.list(Clip, use_id=use.id)
        data = {"use_id": use.id, "source_id": source.id, "title": source.title, "seconds": round(source.duration_s, 1), "grant_id": use.grant_id, "campaign_id": use.campaign_id,
                "look_soon": now.stale, "runs": [self._job_row(j) for j in runs[-5:]], "clips": [self._clip_row(c) for c in clips]}
        inner = self._job_status(runs[-1]) if runs else None
        state = "blocked" if not now.ok else inner["state"] if inner else "added"
        blocks = _unique([*now.blocked_by, *(inner["blocked_by"] if inner else [])])
        return answer(now.ok, state, data, blocks, inner["next"] if inner else [f"clipfactory run {use.id}"])

    def _clip_status(self, clip: Clip) -> Reply:
        jobs = self._jobs_of("clip_id", clip.id)
        rows = [self._job_row(j) for j in jobs]
        blocks = _unique(b for j in self._blocked_jobs(jobs) for b in j["blocked_by"])
        last = [r for r in rows if r["kind"] == "clip"][-1:]
        if last and last[0]["state"] == "failed" and clip.state in (S.PLANNED, S.RENDERED):
            blocks.append(blocker("clip", last[0].get("why", "it failed"), _way_out(last[0]), "agent"))
        return answer(True, clip.state.value, self._clip_row(clip) | {"use_id": clip.use_id, "jobs": rows[-8:], "packages": self._packages(clip), "edits": self._edits(clip)}, blocks,
                      [f"clipfactory review {clip.id}"] if clip.render_sha256 else [])

    def _packages(self, clip: Clip) -> list[dict[str, Any]]:
        from clipfactory.distribution import package_hash
        return [p.model_dump(mode="json", exclude_none=True, exclude={"schema_version", "clip_id"}) | {"text_hash": package_hash(p)} for p in self.store.list(PublishPackage, clip_id=clip.id)]

    def _edits(self, clip: Clip) -> list[dict[str, Any]]:
        """Each edit that was judged, oldest first, and what led to it."""
        keep = ("round", "render_sha256", "verdict", "score", "failed", "changes", "by", "at")
        return [{k: r[k] for k in keep if r.get(k) is not None} for r in edits.history(self.store, clip.id)]

    # -------------------------------------------------------------- review and decide
    @_polite
    def review(self, clip_id: str | None = None) -> Reply:
        if clip_id is None:
            ready = self.store.list(Clip, state=S.AWAITING_APPROVAL, limit=50)
            held = self.store.list(Clip, state=S.QA_FAILED, limit=50)
            rows = [self._clip_row(c) | self._verdict(c) for c in ready]
            data = {"to_decide": rows, "held_by_quality_check": [self._clip_row(c) | self._verdict(c) for c in held]}
            return answer(True, "ready" if ready else "empty", data, next=[f"clipfactory review {ready[0].id}"] if ready else ["clipfactory status"])
        clip = self.store.get(Clip, clip_id)
        if clip is None:
            return self._unknown(clip_id)
        report = self._report_of(clip)
        cand = self.store.get(Candidate, clip.candidate_id)
        last = self.store.approval(clip.id)
        data = self._clip_row(clip) | {
            "quality": report.model_dump(mode="json", exclude_none=True, exclude={"schema_version"}) if report else None, "packages": self._packages(clip),
            "words": cand.transcript_text[:2000] if cand else None, "why_this_moment": [p.model_dump(mode="json", exclude_none=True) for p in cand.parts] if cand else [],
            "edits": self._edits(clip), "posts": [p.public() for p in self._posts(clip.id)],
            "decision": {"outcome": last.outcome, "by": last.actor.name, "for_this_render": last.render_sha256 == clip.render_sha256,
                         "reasons": last.reasons, "note": last.note, "seconds": last.seconds, "at": last.created_at} if last else None}
        steps = {S.AWAITING_APPROVAL: [f"clipfactory decide {clip.id} approve", f"clipfactory decide {clip.id} reject --reason WHY"],
                 S.QA_FAILED: [f"clipfactory revise {clip.id} --style STYLE"]}.get(clip.state, [])
        return answer(True, clip.state.value, data, next=steps)

    def _report_of(self, clip: Clip) -> QAReport | None:
        rows = [q for q in self.store.list(QAReport, clip_id=clip.id, order="revision", desc=True, limit=20) if q.render_sha256 == clip.render_sha256]
        return rows[0] if rows else None

    def _verdict(self, clip: Clip) -> dict[str, Any]:
        q = self._report_of(clip)
        return {"verdict": q.verdict, "score": q.score, "scorer": q.scorer, "reasons": q.reasons[:4]} if q else {"verdict": None}

    @_polite
    def decide(self, clip_id: str, outcome: str, *, actor: Actor | None = None, reasons: Sequence[str] = (), note: str | None = None, credential: str | None = None,
               render_sha256: str | None = None, seconds: float | None = None) -> Reply:
        """A person's answer about one exact render. An approval covers the post text that is there, and puts the files a
        person needs to post by hand in the export folder.

        ``reasons`` are codes (``distribution.Reason``) or free words; ``seconds`` is how long the person looked.

        ``credential`` is what proves the person: the passphrase, or a token from ``authority.token``. ``actor`` alone proves
        nothing and may only name the same person. ``render_sha256`` is the file that was watched; when it is left out the
        current render is meant.
        """
        outcome = {"approve": "approved", "reject": "rejected", "revoke": "revoked"}.get(outcome, outcome)
        if outcome not in ("approved", "rejected", "revoked"):
            return refuse("outcome", f"'{outcome}' is not an answer", "Use approve, reject or revoke.", state="usage")
        if actor is not None and actor.kind != "human":
            return refuse("approval", f"only a person can decide about a clip, and {actor.name} is not one", "Ask the operator to run: clipfactory decide", state="needs_person")
        clip = self.store.get(Clip, clip_id)
        if clip is None:
            return self._unknown(clip_id)
        person, how = self.authority.person(credential)
        if clip.render_sha256 is None:
            return refuse("clip", "there is nothing to watch yet", f"Wait for it: clipfactory status {clip_id}")
        allowed = {"approved": (S.AWAITING_APPROVAL,), "revoked": (S.APPROVED,), "rejected": (S.PLANNED, S.RENDERED, S.QA_FAILED, S.AWAITING_APPROVAL, S.APPROVED)}[outcome]
        if clip.state not in allowed:
            return refuse("clip", f"this clip is {clip.state.value.replace('_', ' ')}, so it cannot be {outcome}", f"See: clipfactory review {clip_id}", state="changed")
        watched = render_sha256 or clip.render_sha256
        try:
            self.artifacts.get(clip.render_sha256, verify=True)
        except ArtifactError:
            return refuse("file", "the video file is missing or was changed after it was made", f"Make it again: clipfactory retry {clip_id}", state="changed")
        from clipfactory.distribution import review
        said, note = review.codes(reasons, note)
        warnings: list[str] = []
        if outcome == "revoked":
            clip = self.store.approve(clip_id, actor=person, method=how, render_sha256=watched, outcome=outcome, note="; ".join([*said, *([note] if note else [])]) or None, seconds=seconds)
        else:
            if outcome == "approved" and said:
                note, said = "; ".join([*said, *([note] if note else [])]), []
            elif outcome == "rejected" and not said:
                said = [review.Reason.OTHER]
            done = review.decide(self.store, clip_id, "approve" if outcome == "approved" else "reject", actor=person, method=how, render_sha256=watched, reasons=said, note=note, seconds=seconds)
            clip, warnings = self.store.get(Clip, clip_id) or clip, done.warnings
        self.events.emit(f"clip.{outcome}", clip_id, by=person.name, method=how, render=watched, reasons=[str(r) for r in said])
        for job in self._jobs_of("clip_id", clip_id) if outcome == "rejected" else []:
            self.store.cancel_job(job.id)
        data: dict[str, Any] = {"clip_id": clip_id, "by": person.name, "render_sha256": watched, "warnings": warnings}
        steps = ["clipfactory review"]
        if outcome == "approved":
            data["exports"] = self._exports(clip_id)
            steps = [f"clipfactory posted {clip_id} {x['platform']} LINK" for x in data["exports"] if x["ok"]] + steps
        return answer(True, clip.state.value, data, next=steps)

    # -------------------------------------------------------------- after the approval
    def _posts(self, clip_id: str) -> list[Any]:
        from clipfactory.distribution import publications
        return publications.everything(self.store, clip_id=clip_id)

    def _exports(self, clip_id: str, platform: str | None = None) -> list[dict[str, Any]]:
        """The hand-over folder for each platform that has post text, or what stops it."""
        from clipfactory.distribution import ManualExport, publish
        from clipfactory.distribution.export import ExportError
        out: list[dict[str, Any]] = []
        for p in self.store.list(PublishPackage, clip_id=clip_id):
            if platform not in (None, p.platform):
                continue
            try:
                got = publish(self.store, self.gate.engine, self.cfg, ManualExport(self.cfg.paths.data_dir / "export"), clip_id, p.platform,
                              clearances=self.gate.registry.repo.list_clearances()).as_dict()
            except (ConfigError, ExportError, OSError) as e:      # the approval stands; the folder can be made again
                out.append({"platform": p.platform, "ok": False, "state": "failed", "folder": None, "message": str(e),
                            "blocked_by": [blocker("export", str(e), f"Correct that, then: clipfactory export {clip_id}")]})
            else:
                out.append({"platform": p.platform, "ok": got["ok"], "state": got["state"], "folder": got["data"].get("folder"), "message": got["data"]["message"], "blocked_by": got["blocked_by"]})
        return out

    @_polite
    def export(self, clip_id: str, platform: str | None = None) -> Reply:
        """Write the folder a person posts from. Safe to repeat."""
        if self.store.get(Clip, clip_id) is None:
            return self._unknown(clip_id)
        rows = self._exports(clip_id, platform)
        if not rows:
            return refuse("text", f"there is no post text{f' for {platform}' if platform else ''} yet", f"See: clipfactory status {clip_id}")
        blocks = _unique(b for r in rows for b in r["blocked_by"])
        good = [r for r in rows if r["ok"]]
        return answer(bool(good), "exported" if good else "blocked", {"clip_id": clip_id, "exports": rows}, blocks, [f"clipfactory posted {clip_id} {r['platform']} LINK" for r in good])

    @_polite
    def approve_text(self, clip_id: str, platform: str, *, credential: str | None, text_hash: str | None = None, seconds: float | None = None) -> Reply:
        """For post text written or changed after the clip was approved. ``text_hash`` is the one ``review`` shows; left out, the present text is meant."""
        from clipfactory.distribution import package_hash, review
        package = self.store.get(PublishPackage, clip_id, platform)
        if package is None:
            return refuse("text", f"clip {clip_id} has no text for {platform}", f"See: clipfactory review {clip_id}", state="not_found")
        person, how = self.authority.person(credential)
        try:
            review.approve_text(self.store, clip_id, platform, text_hash=text_hash or package_hash(package), actor=person, method=how, seconds=seconds)
        except review.ReviewError as e:
            return refuse("text", str(e), f"See: clipfactory review {clip_id}", state="changed")
        return answer(True, "approved", {"clip_id": clip_id, "platform": platform, "exports": self._exports(clip_id, platform)}, next=[f"clipfactory export {clip_id}"])

    @_polite
    def posted(self, clip_id: str, platform: str, url: str, *, credential: str | None, account: str = "", posted_at: datetime | None = None,
               privacy: Literal["private", "unlisted", "public"] | None = None) -> Reply:
        """A person posted this clip by hand and says where. Views and money are matched by this link."""
        from clipfactory.distribution import record_post
        person, _ = self.authority.person(credential)
        try:
            done = record_post(self.store, clip_id, platform, url, actor=person, account=account, posted_at=posted_at, privacy=privacy)
        except ValueError as e:
            return refuse("post", str(e), "Give the clip, the platform and the https link of the post itself.", state="usage")
        return answer(done.ok, done.state, {"clip_id": clip_id, "message": done.message, "warnings": done.warnings, **done.data}, next=["clipfactory import-metrics FILE --format FORMAT"])

    # -------------------------------------------------------------- what came of it
    @_polite
    def import_metrics(self, path: str | Path, format: str | Path | Mapping[str, Any], *, captured_at: datetime | None = None) -> Reply:  # noqa: A002
        """Views and likes from an export of the platform or campaign. ``format`` says which column holds what (docs/LEARNING.md)."""
        from clipfactory.analytics.metrics import CsvFormat, import_batch, read_csv
        try:
            fmt = CsvFormat.model_validate(dict(format) if isinstance(format, Mapping) else json.loads(Path(format).read_text(encoding="utf-8")))
            done = import_batch(self.store, read_csv(Path(path), fmt, captured_at=captured_at))
        except (OSError, ValueError) as e:
            return refuse("file", f"the file cannot be used: {str(e)[:500]}", "docs/LEARNING.md shows the format file.", state="usage")
        data = done.model_dump(mode="json")
        return answer(not done.problems, "imported" if not done.problems else "partly_imported", data, [blocker(f"row {p.row}", p.message, "Correct it and import again; rows already in are skipped.") for p in done.problems[:20]],
                      ["clipfactory report learning"])

    @_polite
    def received(self, amount_usd: str, *, evidence: str, source: str, credential: str | None, clip_id: str | None = None, campaign_id: str | None = None,
                 earning_id: str | None = None, on: datetime | None = None, note: str | None = None) -> Reply:
        """Money that arrived, with what proves it (a payout id, a statement line). Nothing else ever counts as income."""
        from clipfactory.finance import Ledger
        from clipfactory.finance.money import parse_usd
        self.authority.person(credential)
        clip = self.store.get(Clip, clip_id) if clip_id else None
        if clip_id and clip is None:
            return self._unknown(clip_id)
        campaign_id = campaign_id or (clip.campaign_id if clip else None)
        ledger, earning = Ledger(SqliteLedger(self.store)), earning_id or f"{source}:{clip_id or campaign_id or evidence}"
        try:
            micros = parse_usd(amount_usd)
            with self.store.tx():
                if ledger.position(earning) is None:
                    ledger.claim(earning, micros, source, kind=LedgerKind.APPROVED, clip_id=clip_id, campaign_id=campaign_id, at=on, memo=note)
                entry = ledger.receive(earning, micros, evidence, at=on, memo=note)
        except ValueError as e:                          # LedgerError is one
            return refuse("money", str(e), "Give an amount such as 12.50 and what proves it.", state="usage")
        self.events.emit("money.received", clip_id or campaign_id or earning, earning=earning, micros=micros, evidence=evidence)
        return answer(True, "recorded", {"earning_id": earning, "entry": entry.model_dump(mode="json"), "received_micros": self.store.ledger_totals()["received"]}, next=["clipfactory report money"])

    @_polite
    def reconcile(self, path: str | Path, format: str | Path | Mapping[str, Any], *, credential: str | None = None, record: bool = False) -> Reply:  # noqa: A002
        """Compare a payout statement with what is on file. ``record`` puts the exact matches in the ledger, and needs a person."""
        from clipfactory import finance as rec
        if record:
            self.authority.person(credential)
        try:
            fmt = rec.StatementFormat.model_validate(dict(format) if isinstance(format, Mapping) else json.loads(Path(format).read_text(encoding="utf-8")))
            ledger = rec.Ledger(SqliteLedger(self.store))
            with self.store.tx():
                result = rec.reconcile(ledger, rec.read_statement(Path(path), fmt), on=datetime.fromtimestamp(self.store.clock(), UTC))
                posted = rec.post(ledger, result) if record else []
        except (OSError, ValueError) as e:              # LedgerError is a ValueError
            return refuse("file", f"the statement cannot be used: {str(e)[:500]}", "docs/OPERATIONS.md shows the format file.", state="usage")
        return answer(result.clean, "clean" if result.clean else "needs_attention", {"recorded": posted, "report": rec.report_markdown(result), "matches": [m.model_dump(mode="json") for m in result.matches]},
                      next=["clipfactory report money"])

    @_polite
    def prefer(self, winner: str, loser: str, *, credential: str | None, reasons: Sequence[str] = (), blind: bool = False) -> Reply:
        """A person likes one clip better than another. ``blind`` only when they could not tell which method made which."""
        person, _ = self.authority.person(credential)
        for c in (winner, loser):
            if self.store.get(Clip, c) is None:
                return self._unknown(c)
        if winner == loser:
            return refuse("clips", "a preference needs two different clips", "Name two clips.", state="usage")
        at = datetime.fromtimestamp(self.store.clock(), UTC)
        kept = self.store.put(Preference(id="pref_" + content_hash([winner, loser, person.name, at.isoformat()])[:16], winner=winner, loser=loser, rater=person, reasons=list(reasons), blind=blind, created_at=at))
        return answer(True, "recorded", {"preference_id": kept.id, "winner": winner, "loser": loser, "blind": blind}, next=["clipfactory report learning"])

    # -------------------------------------------------------------- the test with 100 clips (docs/commercial/VALIDATION_30_DAYS.md, E1)
    def rating_pool(self) -> dict[str, list[Any]]:
        """Clips that may go into the blind test: finished ones that reached a person, as the factory made them. What a
        person changed by hand is left out, because the test asks what the factory can do alone."""
        from clipfactory.analytics.validation import Item
        from clipfactory.orchestrator.windows import METHOD
        shown = (S.AWAITING_APPROVAL, S.APPROVED, S.REJECTED, S.PUBLISHED, S.SUBMITTED)
        pool: dict[str, list[Any]] = {"engine": [], "comparison": []}
        for clip in (c for state in shown for c in self.store.list(Clip, state=state, limit=10_000)):
            cand, path = self.store.get(Candidate, clip.candidate_id), self._file(clip.render_sha256)
            if cand is None or path is None or any(r.get("by") not in (None, "factory") for r in edits.history(self.store, clip.id)):
                continue
            plain = cand.method == METHOD                # picked by sound and picture alone; the nearest thing here to a random window
            pool["comparison" if plain else "engine"].append(Item(clip.id, Path(path), METHOD if plain else "engine", clip.source_id))
        return pool

    @property
    def rating_folder(self) -> Path:
        return self.cfg.paths.data_dir / "validation" / "e1"

    @_polite
    def rating_pack(self, *, credential: str | None) -> Reply:
        """Numbered copies and an empty sheet for two raters. Made once, so that nobody can deal again."""
        from random import SystemRandom

        from clipfactory.analytics import validation as v
        self.authority.person(credential)
        if (self.rating_folder / "clips").exists():
            return refuse("test", "the clips for the test are already dealt", "Use the sheet that is there. A second deal would let somebody choose the better one.", state="changed")
        pool, need = self.rating_pool(), {"engine": v.CLIPS, "comparison": v.BASELINE}
        if short := {k: n - len(pool[k]) for k, n in need.items() if len(pool[k]) < n}:
            kinds = {"engine": "chosen by the factory", "comparison": "picked by the simple rule, for comparison"}
            return refuse("clips", "the test needs " + " and ".join(f"{n} more clips {kinds[k]}" for k, n in short.items()),
                          "Make more clips first. For the second kind: clipfactory run USE_ID --selector windows", state="not_enough")
        dice = SystemRandom()
        chosen = [i for k, n in need.items() for i in dice.sample(pool[k], n)]
        try:
            v.make_pack(chosen, self.rating_folder, seed=dice.randrange(2**32))
            v.write_sheets(self.rating_folder.parent)
        except (v.SheetError, OSError) as e:
            return refuse("test", str(e), "Remove the folder validation/e1 from the data folder and try again.", state="failed")
        self.events.emit("validation.pack_made", "e1", clips=len(chosen))
        return answer(True, "made", {"clips": len(chosen), "recordings": len({i.source for i in chosen})})

    # -------------------------------------------------------------- revise
    @_polite
    def revise(self, clip_id: str, changes: Mapping[str, Any], *, credential: str | None = None, reasons: Sequence[str] = (), note: str | None = None,
               seconds: float | None = None) -> Reply:
        """The same moment, edited anew. ``changes``: style, profile, start, end, words ({"heard": "right"}), hook, title, seed,
        crop_side (left, right or None) and tweaks (``editing.tweaks.Tweaks``).

        Anybody may ask. With a ``credential`` it goes on record as a person's answer, and moved edges teach the selector.
        """
        from clipfactory.editing.styles import names
        clip = self.store.get(Clip, clip_id)
        if clip is None:
            return self._unknown(clip_id)
        if bad := set(changes) - _CHANGES or not changes:
            what = f"{', '.join(sorted(bad))} cannot be changed" if isinstance(bad, set) else "no change was given"
            return refuse("changes", what, f"Use: {', '.join(sorted(_CHANGES))}.", state="usage")
        if "style" in changes and changes["style"] not in ["auto", *names("styles")]:
            return refuse("style", f"there is no style called {changes['style']}", f"Use one of: {', '.join(names('styles'))}.", state="usage")
        if "profile" in changes and changes["profile"] not in names("profiles"):
            return refuse("profile", f"there is no profile called {changes['profile']}", f"Use one of: {', '.join(names('profiles'))}.", state="usage")
        if changes.get("crop_side") not in (None, "left", "right"):
            return refuse("crop_side", f"there is no side called {changes['crop_side']}", "Use left or right.", state="usage")
        from clipfactory.distribution import review
        person = self.authority.person(credential) if credential else None
        said, note = review.codes(reasons, note)
        if clip.state in (S.PUBLISHED, S.SUBMITTED, S.RETIRED):
            return refuse("clip", f"this clip is {clip.state.value}, so it stays as it is", "Start a new one from the source: clipfactory run")
        use, old = self.store.get(SourceUse, clip.use_id or ""), self.store.get(Candidate, clip.candidate_id)
        assert old is not None and use is not None
        try:
            if "tweaks" in changes:
                edits.Tweaks.model_validate(changes["tweaks"])
            source = self.store.get(Source, old.source_id)
            new = edits.moved(old, changes, source.duration_s if source else None, self._transcript(old.source_id))
        except ValueError as e:
            return refuse("changes", str(e)[:500], "Give a start before the end, both inside the video, and keep the opening line inside.", state="usage")
        with self.store.tx():
            clip = self.store.get(Clip, clip_id) or clip
            if person:
                review.revised(self.store, clip, old, new, actor=person[0], method=person[1], reasons=said, note=note, seconds=seconds)
            if clip.state is S.APPROVED:                 # the approval was for the old file
                self.store.approve(clip_id, actor=Actor(name="factory", kind="system"), method="cli", render_sha256=clip.render_sha256 or "", outcome="revoked", note="a new edit was asked for")
            clip = self.store.get(Clip, clip_id) or clip
            if clip.state is not S.PLANNED:
                clip = self.store.set_clip_state(clip_id, S.PLANNED)
            clip, wants = edits.apply(self.store, clip, changes, new)
            wants["round"] += 1                          # the factory may again try its own repairs on this edit
            self.store.set_setting(f"clip:{clip_id}", wants)
            by = person[0].name if person else "asked"
            edits.note(self.store, clip_id, wants, new.id, verdict="pending", score=0.0, changes=dict(changes), by=by)
            for job in self._jobs_of("clip_id", clip_id):
                self.store.cancel_job(job.id)
            job_id = self.store.enqueue("clip", {"clip_id": clip_id, "use_id": use.id}, dedupe_key=f"clip:{clip_id}", priority=5)
            self.events.emit("clip.revised", clip_id, changes=dict(changes), by=by)
        return answer(True, "queued", {"clip_id": clip_id, "job_id": job_id}, self._worker_note(), [f"clipfactory status {clip_id}"])

    def _transcript(self, source_id: str) -> Transcript | None:
        """What was heard in a source, once it is transcribed."""
        ref = self.artifacts.refs(f"source:{source_id}").get("transcript")
        try:
            return load(Transcript, self.artifacts.get(ref).read_bytes()) if ref else None
        except ArtifactError:
            return None

    # -------------------------------------------------------------- steering
    @_polite
    def retry(self, id: str) -> Reply:  # noqa: A002
        """Bring failed work back. When nothing failed, make again what was done with something missing."""
        if t := self._ingest.ticket_of(id):
            again = self._ingest.ticket(t["path"], **{k: t[k] for k in ("creator_id", "grant_id", "campaign_id", "title", "niche", "url")})
            reply = self._bring_in(again)
            if reply["state"] != "quarantined":
                self._ingest.forget(id)
            elif reply["data"].get("id"):
                self._ingest.forget(id)                  # the new try left its own record
            return reply
        if a := self._refused_add(id):
            if not a["asked"]:
                return refuse("file", "this file came from a folder that nobody opened to the factory, so it is not tried again", "Add it yourself under Videos, or name its folder under stages.api.agent_folders.", state="needs_person")
            return self.add(a["path"], **a["asked"])
        job = self.store.job(id)
        if job is not None:
            if self.store.retry_job(id) or self._wake([job]):
                return answer(True, "queued", {"job_id": id}, self._worker_note(), [f"clipfactory status {id}"])
            use = self._use(job.payload.get("use_id") or "")
            return self._upgrade(use) if job.kind == "source" and use else refuse("job", f"this job is {job.state}; there is nothing to retry", f"See: clipfactory status {id}", state="nothing_to_do")
        if clip := self.store.get(Clip, id):
            return self._retry_clip(clip)
        if use := self._use(id):
            jobs = self._jobs_of("use_id", use.id)
            back = [j.id for j in jobs if self.store.retry_job(j.id)]
            blocked = [j for j in jobs if _is_blocked(j)]
            duplicates = [j for j in blocked if j.kind == "source" and any(b["what"] == "duplicate" for b in self._why_blocked(j))]
            for j in duplicates:                         # "use this copy anyway"
                self.store.cancel_job(j.id)
                back.append(start(self.store, use.id, **{k: j.payload[k] for k in ("clips", "style", "profile", "selector")}, accept_duplicate=True))
            self._wake([j for j in blocked if j not in duplicates])
            if back or blocked:
                return answer(True, "queued", {"use_id": use.id, "jobs": back or [j.id for j in blocked]}, self._worker_note(), [f"clipfactory status {use.id}"])
            return self._upgrade(use)
        return self._unknown(id)

    def _wake(self, jobs: Sequence[Job]) -> bool:
        ids = [j.id for j in jobs if j.state == "queued" and not j.paused]
        with self.store.tx() as c:
            for i in ids:
                c.execute("UPDATE jobs SET run_after=? WHERE id=? AND state='queued'", (self.store.clock(), i))
        return bool(ids)

    def _retry_clip(self, clip: Clip) -> Reply:
        jobs = self._jobs_of("clip_id", clip.id)
        back = [j.id for j in jobs if j.dead_reason in ("attempts", "fatal") and self.store.retry_job(j.id)]
        back += [j.id for j in jobs if _is_blocked(j) and self._wake([j])]
        if back:
            return answer(True, "queued", {"clip_id": clip.id, "jobs": back}, self._worker_note(), [f"clipfactory status {clip.id}"])
        lacking = [r for s in ("qa", "render", "plan") for r in self.store.stage_runs(stage=s, subject=clip.id, degraded=True)]
        try:
            lost = clip.render_sha256 is not None and not self.artifacts.get(clip.render_sha256, verify=True)
        except ArtifactError:
            lost = True
        if clip.state in DECIDED or not (lacking or lost or clip.state in (S.PLANNED, S.RENDERED)):
            return refuse("clip", "nothing failed and nothing is missing here", f"To change it: clipfactory revise {clip.id}", state="nothing_to_do")
        job_id = self.store.enqueue("clip", {"clip_id": clip.id, "use_id": clip.use_id, "upgrade": True}, dedupe_key=f"clip:{clip.id}", priority=5)
        return answer(True, "queued", {"clip_id": clip.id, "jobs": [job_id], "why": "; ".join(r.degraded or "" for r in lacking) or None}, self._worker_note(), [f"clipfactory status {clip.id}"])

    def _upgrade(self, use: SourceUse) -> Reply:
        lacking = self.store.stage_runs(subject=use.id, degraded=True)
        runs = [j for j in self._jobs_of("use_id", use.id) if j.kind == "source"]
        if not lacking or not runs:
            return refuse("source", "nothing failed and nothing is missing here", f"To make more clips: clipfactory run {use.id} --clips 5", state="nothing_to_do")
        p = runs[-1].payload
        job_id = start(self.store, use.id, clips=p["clips"], style=p["style"], profile=p["profile"], selector=p["selector"], upgrade=True)
        return answer(True, "queued", {"use_id": use.id, "jobs": [job_id], "why": "; ".join(dict.fromkeys(r.degraded or "" for r in lacking))}, self._worker_note(), [f"clipfactory status {job_id}"])

    @_polite
    def pause(self, kind: str = "all") -> Reply:
        return self._pause(kind, True)

    @_polite
    def resume(self, kind: str = "all") -> Reply:
        return self._pause(kind, False)

    def _pause(self, kind: str, on: bool) -> Reply:
        if kind not in PAUSABLE:
            return refuse("kind", f"'{kind}' cannot be paused", "Use one of: all, ingest, sources, clips, packages.", state="usage")
        if not on and PAUSABLE[kind] == "*":
            for k in list(self.store.get_setting("queue.paused", [])):
                self.store.pause_queue(k, False)
        else:
            self.store.pause_queue(PAUSABLE[kind], on)
        self.events.emit("queue.paused" if on else "queue.resumed", kind)
        return answer(True, "paused" if on else "resumed", {"kind": kind, "note": "a job that is already running finishes first" if on else None},
                      next=[f"clipfactory resume {kind}"] if on else ["clipfactory status"])

    @_polite
    def cancel(self, id: str) -> Reply:  # noqa: A002
        jobs = [j] if (j := self.store.job(id)) else self._jobs_of("clip_id", id) if self.store.get(Clip, id) else self._jobs_of("use_id", u.id) if (u := self._use(id)) else None
        if jobs is None:
            return self._unknown(id)
        jobs += [x for j in list(jobs) if j.kind == "source" for x in self._jobs_of("run", j.id)]
        stopped = [j.id for j in {j.id: j for j in jobs}.values() if self.store.cancel_job(j.id)]
        if not stopped:
            return refuse("job", "nothing of this is queued or running", f"See: clipfactory status {id}", state="nothing_to_do")
        self.events.emit("jobs.cancelled", id, jobs=stopped)
        return answer(True, "cancelled", {"jobs": stopped}, next=[f"clipfactory retry {id}"])

    # -------------------------------------------------------------- the operator's desk
    @_polite
    def import_records(self, path: str | Path) -> Reply:
        """Creators, permissions or campaigns from a file. Anyone may; it counts only after a person confirmed it."""
        try:
            done = self.desk.import_file(path)
        except (OSError, ValueError) as e:
            return refuse("file", f"the file cannot be used: {e}", "Give a JSON file with a 'creators' or a 'campaigns' list; docs/OPERATIONS.md has an example.", state="usage")
        waiting = done["to_confirm"]
        return answer(not done["problems"], "imported" if not done["problems"] else "partly_imported", done, [blocker("file", p, "Correct it and import again.") for p in done["problems"]],
                      [f"clipfactory operator confirm {' '.join(waiting[:8])} --note WHAT_YOU_READ"] if waiting else [])

    @_polite
    def confirm_grants(self, grant_ids: Sequence[str], *, credential: str | None, note: str) -> Reply:
        return answer(True, "confirmed", {"permissions": self.desk.confirm(grant_ids, credential=credential, note=note)}, next=["clipfactory status"])

    @_polite
    def accept_exception(self, rule_id: str, subject_id: str, *, credential: str | None, reason: str) -> Reply:
        return answer(True, "accepted", self.desk.accept(rule_id, subject_id, credential=credential, reason=reason).model_dump(mode="json"), next=["clipfactory status"])

    @_polite
    def accept_terms(self, campaign_id: str, *, credential: str | None) -> Reply:
        return answer(True, "accepted", {"campaign_id": self.desk.accept_terms(campaign_id, credential=credential).id}, next=["clipfactory opportunities"])

    # -------------------------------------------------------------- looking at the whole
    @_polite
    def doctor(self) -> Reply:
        checks = reports.doctor(self)
        bad = [c for c in checks if c["status"] == "bad"]
        return answer(not bad, "unhealthy" if bad else "healthy", {"checks": checks}, [blocker(c["what"], c["why"], c["fix"]) for c in bad],
                      ["clipfactory status"] if not bad else [])

    @_polite
    def report(self, kind: str) -> Reply:
        if kind not in reports.KINDS:
            return refuse("report", f"there is no report called {kind}", f"Use one of: {', '.join(reports.KINDS)}.", state="usage")
        return answer(True, kind, reports.KINDS[kind](self))

    @_polite
    def opportunities(self) -> Reply:
        if not self.store.list(Campaign, limit=1) and not self.store.list(SourceUse, limit=1):
            return answer(True, "empty", {"campaigns": [], "sources": []}, [blocker("campaigns", "no campaign and no source is on file", "Import some: clipfactory operator import data/campaigns.json")])
        return answer(True, "ranked", reports.opportunities(self))


# ---------------------------------------------------------------------- helpers
def _is_blocked(job: Job) -> bool:
    return job.state == "queued" and (job.error or "").startswith("blocked:")


def _way_out(row: Mapping[str, Any]) -> str:
    """The command that has a chance. Trying again does not help a moment that no style can show."""
    if row.get("clip_id") and str(row.get("why", "")).startswith("no valid edit"):
        return f"Move its edges: clipfactory revise {row['clip_id']} --start SECONDS --end SECONDS"
    return f"clipfactory retry {row.get('clip_id') or row['job_id']}"


def _unique(rows: Any) -> list[dict[str, str]]:
    return list({(r["what"], r["why"]): r for r in rows}.values())

"""What each page of the dashboard shows, read from the service and, where it has no answer yet, with small read-only queries.

Every number here comes from the database, the disk or the config. When something is not known the value is ``None`` and
the page says what is missing; nothing is filled in.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from clipfactory.analytics.metrics import latest
from clipfactory.core.artifacts import ArtifactError
from clipfactory.core.ids import content_hash
from clipfactory.core.models import (
    Approval,
    Campaign,
    Candidate,
    Check,
    Clip,
    ClipState,
    Creator,
    Job,
    LedgerEntry,
    Preference,
    PublishPackage,
    RightsGrant,
    Source,
    SourceUse,
)
from clipfactory.distribution import package_hash, platform, publications
from clipfactory.distribution import settings as posting
from clipfactory.distribution.review import Reason
from clipfactory.editing.styles import names, root
from clipfactory.intelligence.evals import with_measured
from clipfactory.orchestrator import resources
from clipfactory.orchestrator import revise as edits
from clipfactory.orchestrator.alive import note_of
from clipfactory.qa.limits import fix_words, limit_source
from clipfactory.service import Factory

STAGES = {"ingest": ("ingest",), "source": ("prepare", "transcribe", "analyse", "select"), "clip": ("plan", "render", "qa"), "package": ("package",)}
SHOWN = ("render", "thumbnail", "sheet", "captions")     # kinds of file a browser may fetch; originals and transcripts are not among them
CONFIRMABLE = ("owned", "public_domain", "commercial_authorized", "campaign_conditional")
_SHA = re.compile(r"[0-9a-f]{64}")
_S = ClipState


# ------------------------------------------------------------------ small things
def web(url: str | None) -> str | None:
    """Only ordinary web links become links."""
    return url if url and re.match(r"https?://[^\s<>\"']+$", url) else None


def media(value: str | None) -> str | None:
    found = _SHA.search(Path(value).name) if value else None
    return f"/media/{found.group()}" if found else None


def clean(value: Any, data_dir: Path) -> Any:
    """Paths on this machine say nothing to a browser: files of ours become links by id, the rest of a path goes."""
    if isinstance(value, Mapping):
        return {k: media(v) if k in ("watch", "sheet", "captions", "thumbnail") and isinstance(v, str) and v.startswith("/") and not v.startswith("/media/")
                else Path(v).name if k == "file" and isinstance(v, str) else clean(v, data_dir) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v, data_dir) for v in value]
    if isinstance(value, str):
        for shape in {str(data_dir), str(data_dir.resolve())}:
            if len(shape) > 1:
                value = value.replace(shape, "<data folder>")
    return value


def worker_signs(f: Factory) -> dict[str, Any]:
    """The worker's own note, written every second. For a page that is live, half a minute without one means nobody is there."""
    seen = note_of(f.cfg)
    if seen is None or seen["age_s"] > 30:
        return {"running": False, "doing": [], "waiting": None}
    return {"running": True, "doing": seen["doing"], "waiting": seen.get("waiting"), "fix": seen.get("fix"), "age_s": round(seen["age_s"])}


class Kept:
    """The health check encodes a test picture and reads the whole database, so its answer is kept for a minute."""

    def __init__(self, seconds: float = 60.0) -> None:
        self.seconds, self._at, self._value, self._guard = seconds, 0.0, None, threading.Lock()

    def get(self, f: Factory, fresh: bool = False) -> dict[str, Any]:
        with self._guard:
            if fresh or self._value is None or time.monotonic() - self._at > self.seconds:
                self._value = {"checks": f.doctor()["data"]["checks"], "at": time.time()}
                self._at = time.monotonic()
            return self._value


class Views:
    def __init__(self, f: Factory) -> None:
        self.f, self.store, self.health = f, f.store, Kept()

    # -------------------------------------------------------------- names
    def _source_of(self, use_id: str | None) -> Source | None:
        use = self.f._use(use_id) if use_id else None
        return self.store.get(Source, use.source_id) if use else None

    def _title(self, job: Job) -> str:
        clip = self.store.get(Clip, job.payload["clip_id"]) if job.payload.get("clip_id") else None
        cand = self.store.get(Candidate, clip.candidate_id) if clip else None
        source = self._source_of(job.payload.get("use_id"))
        return (cand.title if cand and cand.title else None) or (source.title if source else None) or Path(str(job.payload.get("path") or "")).name or job.id

    def _card(self, row: Mapping[str, Any]) -> dict[str, Any]:
        """A clip as the pages draw it."""
        clip = self.store.get(Clip, row["clip_id"])
        assert clip is not None
        refs, source = self.f.artifacts.refs(clip.id), self.store.get(Source, clip.source_id)
        out = {k: row.get(k) for k in ("clip_id", "state", "title", "from", "seconds", "style", "render_sha256", "verdict", "score", "scorer", "reasons")}
        return out | {"watch": media(row.get("watch")), "sheet": media(row.get("sheet")), "captions": media(row.get("captions")),
                      "thumbnail": f"/media/{refs['thumbnail'].sha256}" if "thumbnail" in refs else None, "source": source.title if source else None,
                      "use_id": clip.use_id, "campaign_id": clip.campaign_id, "at": clip.created_at.timestamp()}

    def cards(self, state: ClipState, limit: int = 100) -> list[dict[str, Any]]:
        return [self._card(self.f._clip_row(c) | self.f._verdict(c)) for c in self.store.list(Clip, state=state, order="updated_at", desc=state is not _S.AWAITING_APPROVAL, limit=limit)]

    # -------------------------------------------------------------- what stands in the way, and the one thing to do
    def _step(self, block: Mapping[str, str], **about: Any) -> dict[str, Any]:
        """A blocker with the button that removes it, when there is one."""
        rule = block.get("rule") or ""
        out = {"what": block["what"], "why": block["why"], "fix": block["fix"], "who": block.get("who", "operator"), "rule": rule or None} | about
        subject = block["what"].split(" ", 1)[1] if " " in block["what"] else None
        if rule in ("rights.grant.unconfirmed_inside", "rights.grant.unconfirmed_outside", "rights.evidence.recheck_due") and subject:
            return out | {"act": {"do": "confirm", "ids": [subject]}}
        effect = {r.id: r.effect for r in self.f.gate.engine.rules.rules}.get(rule)
        if effect == "escalate" and subject:
            return out | {"act": {"do": "accept", "rule": rule, "subject": subject}}
        if rule == "campaign.terms_not_accepted" and subject:
            return out | {"act": {"do": "terms", "campaign": subject}}
        if block["fix"].startswith("clipfactory ") or "clipfactory " in block["fix"]:
            return out | {"act": {"do": "command", "line": "clipfactory " + block["fix"].split("clipfactory ", 1)[1].rstrip(".")}}
        return out

    def stuck(self) -> list[dict[str, Any]]:
        """Everything that will not go on by itself, most useful first. One entry for one cause."""
        seen = self.f.status()
        d, out = seen["data"], []
        waiting = sum(v.get("queued", 0) for v in d["jobs"].values()) - len(d["blocked_jobs"])
        if waiting > 0 and not d["worker"]["running"]:
            out.append({"kind": "worker", "title": f"Nothing is running, and {waiting} {'thing waits' if waiting == 1 else 'things wait'}", "why": "The factory is switched off, so nothing moves.",
                        "fix": "Start it in a terminal on the factory's machine.", "act": {"do": "command", "line": "clipfactory worker"}, "level": "stop"})
        for a in d["alarms"]:
            if a["what"] == "worker":
                out.append({"kind": "worker", "title": "The factory has gone quiet", "why": "It has not given a sign of life for more than two minutes.", "fix": "Stop it and start it again. The reason is in the newest file under run/logs in the data folder.", "act": None, "level": "stop"})
        groups: dict[tuple[str, str], dict[str, Any]] = {}
        for j in d["blocked_jobs"]:
            for b in j["blocked_by"]:
                g = groups.setdefault((b["what"], b["why"]), {"block": b, "jobs": []})
                g["jobs"].append(j)
        for g in groups.values():
            n = len(g["jobs"])
            step = self._step(g["block"], kind="blocked", level="stop")
            job = self.store.job(g["jobs"][0]["job_id"])
            title = f"“{self._title(job)}” cannot go on" if n == 1 and job else f"{n} things wait for one answer from you"
            out.append(step | {"title": title, "jobs": [j["job_id"] for j in g["jobs"]]})
        for x in d["failed"]:
            job = self.store.job(x["job_id"])
            fix = "Try it again. What was finished stays finished."
            if str(x["why"]).startswith("no valid edit"):
                fix = "Give the moment other edges, or leave it out. Trying again will not help."
            out.append({"kind": "failed", "level": "stop", "title": f"“{self._title(job)}” failed after {x['tries']} {'try' if x['tries'] == 1 else 'tries'}" if job else "Something failed", "why": x["why"], "fix": fix,
                        "act": {"do": "retry", "id": x["clip_id"] or x["job_id"]}, "clip_id": x["clip_id"]})
        for q in d["quarantined"]:
            out.append({"kind": "file", "level": "stop", "title": f"“{Path(q['file']).name}” cannot be used", "why": q["why"], "fix": q["fix"], "act": {"do": "retry", "id": q["id"], "dismiss": True}})
        return out + self.refused()

    def refused(self) -> list[dict[str, Any]]:
        """Files that somebody wanted to add and could not, each with what was in the way."""
        out = []
        for a in self.f.status()["data"]["refused_adds"]:
            first = a["blocked_by"][0]
            act = self._step(first).get("act") if first.get("rule") else None
            again = {"do": "retry", "id": a["id"], "dismiss": True} if a["can_retry"] else {"do": "dismiss", "id": a["id"]}
            out.append({"kind": "refused", "level": "stop", "title": f"“{Path(a['file']).name}” was not added", "why": first["why"], "fix": "" if "clipfactory " in first["fix"] else first["fix"], "at": a["at"],
                        "act": act or again, "also": again if act else None, "id": a["id"]})
        return out

    # -------------------------------------------------------------- now
    def now(self) -> dict[str, Any]:
        d = self.f.status()["data"]
        clips = d["clips"]
        waiting_grants = [g for g in self.f.gate.registry.needs_confirmation() if g.permission.value in CONFIRMABLE]
        return {"ready": self.cards(_S.AWAITING_APPROVAL, 50), "held": clips.get("qa_failed", 0), "stuck": self.stuck(), "worker": worker_signs(self.f), "paused": d["paused"],
                "running": self.running(), "queued": sum(v.get("queued", 0) for v in d["jobs"].values()), "clips": clips, "sources": d["sources"], "look_soon": d["look_soon"],
                "permissions_to_read": len(waiting_grants), "ready_to_post": clips.get("approved", 0), "last_finished": self._last_render(), "events_after": self.f.events.last_id()}

    def _last_render(self) -> float | None:
        return self.store.conn.execute("SELECT max(created_at) FROM renders").fetchone()[0]

    # -------------------------------------------------------------- queue
    def running(self) -> list[dict[str, Any]]:
        out = []
        for d in worker_signs(self.f)["doing"]:
            job = self.store.job(d["job"])
            if job and job.state == "running":
                out.append(self._job(job, d))
        return out

    def _job(self, job: Job, sign: Mapping[str, Any] | None = None, why: str | None = None) -> dict[str, Any]:
        blocked = job.state == "queued" and (job.error or "").startswith("blocked:")
        stages = STAGES.get(job.kind, ())
        return {"job_id": job.id, "kind": job.kind, "title": self._title(job), "state": "blocked" if blocked else "failed" if job.state == "dead" else job.state,
                "clip_id": job.payload.get("clip_id"), "use_id": job.payload.get("use_id"), "platform": job.payload.get("platform"), "clips": job.payload.get("clips"),
                "stages": list(stages), "stage": sign.get("stage") if sign else None, "percent": sign.get("percent") if sign else None, "seconds": sign.get("seconds") if sign else None,
                "tries": job.attempts, "why": why, "at": job.updated_at}

    def queue(self) -> dict[str, Any]:
        c, signs, paused = self.store.conn, worker_signs(self.f), set(self.store.get_setting("queue.paused", []))
        now, rows = self.store.clock(), []
        for r in c.execute("SELECT id FROM jobs WHERE state='queued' ORDER BY priority DESC, created_at").fetchall():
            job = self.store.job(r["id"])
            if job is None:
                continue
            first = c.execute("SELECT p.id FROM job_deps d JOIN jobs p ON p.id=d.depends_on WHERE d.job_id=? AND p.state<>'done' LIMIT 1", (job.id,)).fetchone()
            row = self._job(job)
            if row["state"] == "blocked":
                blocks = self.f._why_blocked(job)
                row |= {"why": blocks[0]["why"], "step": self._step(blocks[0]), "group": "blocked"}
            elif job.paused or paused & {"*", job.kind}:
                row |= {"why": "This kind of work is paused.", "group": "waiting"}
            elif first:
                other = self.store.job(first["id"])
                row |= {"why": f"Waits until “{self._title(other)}” is finished." if other else "Waits for something else to finish.", "group": "waiting"}
            elif not signs["running"]:
                row |= {"why": "The factory is switched off.", "group": "waiting"}
            elif job.run_after > now + 1:
                row |= {"why": f"{(job.error or 'It did not finish').rstrip('.')}. Next try in {_span(job.run_after - now)}.", "group": "waiting"}
            elif signs.get("waiting"):
                row |= {"why": f"{_cap(signs['waiting'])}. {signs.get('fix') or ''}".strip(), "group": "waiting"}
            else:
                row |= {"why": "Waits for its turn. One big piece of work runs at a time.", "group": "waiting"}
            rows.append(row)
        over = [self._job(j, why=(j.error or None) if j.state != "done" else None) for r in
                c.execute("SELECT id FROM jobs WHERE state IN ('done', 'dead', 'cancelled') ORDER BY updated_at DESC LIMIT 25") if (j := self.store.job(r["id"]))]
        for row in over:
            done = c.execute("SELECT json_extract(json, '$.seconds') s FROM events WHERE kind='job.done' AND subject=? ORDER BY id DESC LIMIT 1", (row["job_id"],)).fetchone()
            row["seconds"] = done["s"] if done else None
        return {"worker": signs, "running": self.running(), "waiting": [r for r in rows if r["group"] == "waiting"], "blocked": [r for r in rows if r["group"] == "blocked"], "over": over,
                "paused": ["all" if p == "*" else p for p in sorted(paused)]}

    # -------------------------------------------------------------- one clip
    def clip(self, clip_id: str) -> dict[str, Any] | None:
        seen = self.f.review(clip_id)
        clip = self.store.get(Clip, clip_id)
        if not seen["ok"] or clip is None:
            return None
        d = seen["data"]
        cand, source = self.store.get(Candidate, clip.candidate_id), self.store.get(Source, clip.source_id)
        quality = d.get("quality") or None
        jobs = [self._job(j) for j in self.f._jobs_of("clip_id", clip_id) if j.state in ("queued", "running")]
        return self._card(d | self.f._verdict(clip)) | {"changes": self.changes(clip), "posts": d.get("posts", []),
            "checks": [self._check(Check.model_validate(c)) for c in quality["checks"]] if quality else [], "words": d.get("words"), "why_this_moment": d.get("why_this_moment"), "hook": cand.hook if cand else None, "summary": cand.summary if cand else None,
            "risks": cand.risk_flags if cand else [], "decision": d.get("decision"), "packages": d.get("packages", []), "versions": self.versions(clip), "jobs": jobs,
            "source_seconds": source.duration_s if source else None, "wants": self.store.get_setting(f"clip:{clip_id}", {}), "blocked": [self._step(b) for b in self.f.status(clip_id)["blocked_by"]]}

    @staticmethod
    def _check(c: Check) -> dict[str, Any]:
        """The parts of a check that are for people."""
        detail = re.sub(r"\s*\[limit: [^\]]*\]$", "", c.detail or "") or None
        return {"name": c.name, "status": c.status, "hard": c.hard, "value": c.value, "limit": c.limit, "limit_from": limit_source(c), "detail": detail, "at": c.out_start, "until": c.out_end, "fix": fix_words(c)}

    def changes(self, clip: Clip) -> list[dict[str, Any]]:
        """Every edit of this clip that was judged or asked for, oldest first: who asked, what for, and what came of it."""
        out = []
        for r in edits.history(self.store, clip.id):
            sha = r.get("render_sha256")
            out.append({"at": r.get("at"), "by": r.get("by"), "changes": r.get("changes") or {}, "verdict": r.get("verdict"), "score": r.get("score"), "failed": r.get("failed") or [],
                        "style": (r.get("wants") or {}).get("style"), "current": bool(sha) and sha == clip.render_sha256, "watch": f"/media/{sha}" if sha and self.there(sha) else None})
        return out

    def versions(self, clip: Clip) -> list[dict[str, Any]]:
        """Every render of this clip in order. Older files may be gone: only the current one is protected from cleaning up."""
        out: dict[str, dict[str, Any]] = {}
        for r in self.store.conn.execute("SELECT at, json FROM events WHERE kind='provenance.record' AND subject=? ORDER BY id", (f"clip:{clip.id}",)):
            p = json.loads(r["json"])["payload"]
            sha = p.get("render_sha256")
            if not isinstance(sha, str) or not _SHA.fullmatch(sha):
                continue
            plan = self.store.conn.execute("SELECT style, json FROM plans WHERE id=?", (p.get("plan"),)).fetchone()
            q = self.store.conn.execute("SELECT verdict, score FROM qa_reports WHERE clip_id=? AND render_sha256=? ORDER BY revision DESC LIMIT 1", (clip.id, sha)).fetchone()
            out.pop(sha, None)
            out[sha] = {"render_sha256": sha, "at": r["at"], "style": plan["style"] if plan else None, "watch": f"/media/{sha}" if self.there(sha) else None,
                        "verdict": q["verdict"] if q else None, "score": q["score"] if q else None, "current": sha == clip.render_sha256}
        return list(out.values())

    def there(self, sha: str) -> bool:
        try:
            return bool(self.f.artifacts.get(sha))
        except ArtifactError:
            return False

    def review(self) -> dict[str, Any]:
        looks = []
        for name in names("styles"):
            try:
                looks.append({"id": name, "name": json.loads((root() / "config" / "styles" / f"{name}.json").read_text(encoding="utf-8")).get("name", name)})
            except (OSError, ValueError):
                looks.append({"id": name, "name": name})
        return {"ready": self.cards(_S.AWAITING_APPROVAL), "held": self.cards(_S.QA_FAILED), "styles": looks, "reasons": [r.value for r in Reason]}

    # -------------------------------------------------------------- posting by hand
    def post(self, clip_id: str) -> dict[str, Any] | None:
        """All that a person needs to post one clip: the words, the files, the checklist, and what is still in the way."""
        clip = self.store.get(Clip, clip_id)
        if clip is None:
            return None
        refs, approval = self.f.artifacts.refs(clip.id), self.store.approval(clip.id)
        posts = {p.platform: p for p in publications.everything(self.store, clip_id=clip_id) if p.state != "failed"}
        kits = []
        for p in self.store.list(PublishPackage, clip_id=clip_id):
            spec = platform(p.platform, posting(self.f.cfg).platforms_dir)
            kits.append(self._kit(clip, p, spec) | {"platform": p.platform, "name": spec.name, "post": self._post(posts[p.platform]) if p.platform in posts else None})
        return self._card(self.f._clip_row(clip) | self.f._verdict(clip)) | {
            "srt": f"/media/{refs['captions'].sha256}" if "captions" in refs else None, "kits": kits,
            "other_posts": [self._post(p) for k, p in posts.items() if k not in {x["platform"] for x in kits}],
            "approved_by": approval.actor.name if approval and approval.outcome == "approved" else None}

    @staticmethod
    def _post(p: Any) -> dict[str, Any]:
        return {"platform": p.platform, "state": p.state, "url": web(p.url), "at": p.posted_at.timestamp() if p.posted_at else None, "by": p.recorded_by, "privacy": p.privacy}

    def _kit(self, clip: Clip, p: PublishPackage, spec: Any) -> dict[str, Any]:
        """The words as they are now, and the folder when it was made for exactly these words and this video."""
        from clipfactory.distribution import post_text
        from clipfactory.distribution.review import text_approved
        approval = self.store.approval(clip.id)
        name = f"{clip.id}-{(clip.render_sha256 or '')[:8]}/{p.platform}"
        folder, facts, steps = self.f.cfg.paths.data_dir / "export" / name, {}, ""
        try:
            facts, steps = json.loads((folder / "post.json").read_text(encoding="utf-8")), (folder / "CHECKLIST.md").read_text(encoding="utf-8")
        except (OSError, ValueError):
            pass
        fresh = facts.get("text_hash") == package_hash(p) and facts.get("render_sha256") == clip.render_sha256
        good = approval is not None and approval.outcome == "approved" and approval.render_sha256 == clip.render_sha256
        return {"title": None if spec.one_text else p.title, "text": post_text(p, spec), "text_hash": package_hash(p), "text_approved": bool(good and approval and text_approved(self.store, p, approval)),
                "clip_approved": good, "folder": f"export/{name}" if fresh else None, "stale": bool(facts) and not fresh, "checklist": checklist(steps) if fresh else [], "missing": facts.get("missing_files", []) if fresh else [],
                "paid": p.paid_label, "ad_label": p.disclosure, "privacy": p.privacy, "notes": p.notes}

    # -------------------------------------------------------------- which of two
    def rated(self, name: str) -> list[Preference]:
        return [p for p in self.store.list(Preference, limit=100_000) if p.rater.name == name]

    def answered(self, name: str) -> set[str]:
        """Clips this person already said something about. About those the next answer is not a blind one."""
        return {r[0] for r in self.store.conn.execute("SELECT DISTINCT clip_id FROM approvals WHERE approver=?", (name,))}

    def compare(self, name: str, skip: Sequence[str] = ()) -> dict[str, Any]:
        """Two clips side by side and nothing about how they were made. Clips of one recording first, since only the
        moment and the edit differ there; then those seen least."""
        done = {frozenset((p.winner, p.loser)) for p in self.rated(name)}
        shown = (_S.AWAITING_APPROVAL, _S.APPROVED, _S.REJECTED, _S.PUBLISHED, _S.SUBMITTED, _S.QA_FAILED)
        clips = [c for s in shown for c in self.store.list(Clip, state=s, limit=300) if c.render_sha256 and self.there(c.render_sha256)]
        times = {c.id: sum(c.id in pair for pair in done) for c in clips}
        pairs = [(a, b) for i, a in enumerate(clips) for b in clips[i + 1:] if frozenset((a.id, b.id)) not in done]
        left = [x for x in pairs if pair_id(x[0].id, x[1].id) not in skip]
        out: dict[str, Any] = {"answers": len(done), "left": len(left), "clips": len(clips), "pair": None, "test": self.rating_test()}
        if left:
            a, b = min(left, key=lambda x: (x[0].source_id != x[1].source_id, times[x[0].id] + times[x[1].id], pair_id(x[0].id, x[1].id)))
            if int(pair_id(a.id, b.id)[:2], 16) % 2:     # the side says nothing about age or method, and stays the same on a refresh
                a, b = b, a
            seconds, still = {c.id: self.f._clip_row(c).get("seconds") for c in (a, b)}, {c.id: self.f.artifacts.refs(c.id).get("thumbnail") for c in (a, b)}
            out |= {"pair": [{"clip_id": c.id, "watch": f"/media/{c.render_sha256}", "seconds": seconds[c.id],
                              "thumbnail": f"/media/{still[c.id].sha256}" if still[c.id] else None} for c in (a, b)], "id": pair_id(a.id, b.id), "blind": not {a.id, b.id} & self.answered(name)}
        return out

    def rating_test(self) -> dict[str, Any]:
        """The test with 100 clips: how far we are, or that the clips are dealt."""
        from clipfactory.analytics.validation import BASELINE, CLIPS
        dealt = (self.f.rating_folder / "rating_sheet.csv").is_file()
        pool = {} if dealt else self.f.rating_pool()
        return {"dealt": dealt, "folder": "validation/e1" if dealt else None, "have": len(pool.get("engine", [])), "need": CLIPS, "have_plain": len(pool.get("comparison", [])), "need_plain": BASELINE,
                "recordings": len({i.source for i in pool.get("engine", [])})}

    # -------------------------------------------------------------- sources and rights
    def sources(self) -> dict[str, Any]:
        registry, today = self.f.gate.registry, self.f._today()
        due = {g.id for g in registry.revalidation_due(today)}
        people = {c.id: c for c in self.store.list(Creator, limit=100_000)}
        uses = self.store.list(SourceUse, order="created_at", desc=True, limit=500)
        used = {u.grant_id for u in uses}
        rows = []
        for u in uses:
            source, grant = self.store.get(Source, u.source_id), self.store.get(RightsGrant, u.grant_id or "")
            if source is None:
                continue
            platform = (self.f.cfg.pipeline.platforms or ["youtube"])[0]
            study, make, post = (self.f.gate.ask(a, self.f.gate.context(source=source, use=u, platform=p)) for a, p in (("process", None), ("render", None), ("package", platform)))
            counts = {r["state"]: r["n"] for r in self.store.conn.execute("SELECT state, count(*) n FROM clips WHERE use_id=? GROUP BY state", (u.id,))}
            rows.append({"use_id": u.id, "title": source.title, "seconds": source.duration_s, "at": u.created_at.timestamp(), "owner": people[source.creator_id].name if source.creator_id in people else source.creator_id,
                         "url": web(source.url), "campaign_id": u.campaign_id, "clips": counts, "grant": self._grant(grant, due) if grant else None, "can_make": study.ok and make.ok, "can_post": post.ok, "platform": platform,
                         "blocks": [self._step(b) for b in (study.blocked_by or make.blocked_by or post.blocked_by)], "soon": study.stale})
        grants = [self._grant(g, due) | {"owner": people[g.creator_id].name if g.creator_id in people else g.creator_id, "used": g.id in used} for g in registry.repo.list_grants()]
        grants.sort(key=lambda g: (not g["used"], g["confirmed"], g["permission"] not in CONFIRMABLE, g["owner"].lower()))
        return {"sources": rows, "permissions": grants, "refused": [
            {"title": f"“{Path(q['file']).name}” cannot be used", "why": q["why"], "fix": q["fix"], "act": {"do": "retry", "id": q["id"], "dismiss": True}} for q in self.f.status()["data"]["quarantined"]] + self.refused()}

    @staticmethod
    def _grant(g: RightsGrant, due: set[str]) -> dict[str, Any]:
        return {"id": g.id, "creator_id": g.creator_id, "permission": g.permission.value, "confirmed": g.human_confirmed, "confirmable": not g.human_confirmed and g.permission.value in CONFIRMABLE and bool(g.evidence or g.permission.value == "owned"),
                "check_due": g.id in due, "expires_on": g.expires_on.isoformat() if g.expires_on else None, "platforms": g.platforms, "money": g.allows_monetization, "third_party": g.third_party_content,
                "restrictions": g.restrictions, "evidence": [{"url": web(e.url), "quote": e.quote, "note": e.note, "kind": e.kind, "on": e.verified_on.isoformat(), "confidence": e.confidence} for e in g.evidence]}

    # -------------------------------------------------------------- library
    def library(self) -> dict[str, Any]:
        posts: dict[str, list[dict[str, Any]]] = {}
        for p in publications.everything(self.store):
            posts.setdefault(p.clip_id, []).append({"platform": p.platform, "state": p.state, "url": web(p.url), "at": p.posted_at.timestamp() if p.posted_at else None, "error": p.error})
        folders: dict[str, list[str]] = {}
        for r in self.store.conn.execute("SELECT subject, json_extract(json, '$.platform') p FROM events WHERE kind='distribution.exported' ORDER BY id"):
            folders.setdefault(r["subject"], []).append(r["p"])
        rows = []
        for state in (_S.APPROVED, _S.PUBLISHED, _S.SUBMITTED, _S.RETIRED):
            for card in self.cards(state, 500):
                numbers = []
                for p in posts.get(card["clip_id"], []):
                    seen = latest(self.store, card["clip_id"], p["platform"])
                    if seen:
                        snap = self.store.metrics(card["clip_id"], p["platform"])[-1]
                        numbers.append({"platform": p["platform"], "views": snap.views, "qualified_views": snap.qualified_views, "at": snap.captured_at.timestamp(), "from": snap.source})
                last = self.store.approval(card["clip_id"])
                rows.append(card | {"posts": posts.get(card["clip_id"], []), "folders": list(dict.fromkeys(folders.get(card["clip_id"], []))), "numbers": numbers,
                                    "approved_at": last.created_at if last and last.outcome == "approved" else None, "approved_by": last.actor.name if last and last.outcome == "approved" else None})
        no = []
        for card in self.cards(_S.REJECTED, 100):
            last = self.store.approval(card["clip_id"])
            no.append(card | said_no(last) | { "rejected_by": last.actor.name if last else None, "rejected_at": last.created_at if last else None})
        posted = sum(any(p["state"] == "posted" for p in r["posts"]) for r in rows)
        return {"clips": rows, "rejected": no, "posted": posted}

    # -------------------------------------------------------------- money
    def money(self) -> dict[str, Any]:
        rows = self.store.conn.execute("SELECT json FROM ledger ORDER BY seq DESC LIMIT 60").fetchall()
        entries = [LedgerEntry.model_validate_json(r[0]) for r in rows]
        by_source = {r["source"]: r["m"] for r in self.store.conn.execute("SELECT source, sum(amount_micros) m FROM ledger WHERE kind='cost' GROUP BY source ORDER BY m DESC")}
        count = {r["kind"]: r["n"] for r in self.store.conn.execute("SELECT kind, count(*) n FROM ledger GROUP BY kind")}
        shown = [c for s in (_S.PUBLISHED, _S.SUBMITTED, _S.APPROVED) for c in self.cards(s, 100)]
        return {"clips": [{"clip_id": c["clip_id"], "title": c["title"]} for c in shown], "micros": self.f.report("money")["data"]["micros"], "entries_per_kind": count, "costs": self.f.report("costs")["data"], "cost_by_source": by_source,
                "entries": [{"kind": e.kind.value, "micros": e.amount_micros, "source": e.source, "at": e.occurred_at.timestamp(), "memo": e.memo, "clip_id": e.clip_id, "evidence": e.evidence} for e in entries if e.kind != "cost"],
                "approved_clips": self.store.conn.execute("SELECT count(DISTINCT clip_id) FROM approvals WHERE outcome='approved'").fetchone()[0], "switch": self.f.cfg.operator.commercial_activation}

    # -------------------------------------------------------------- opportunities
    def opportunities(self) -> dict[str, Any]:
        seen = self.f.opportunities()["data"]
        out = []
        for r in seen["campaigns"]:
            c = self.store.get(Campaign, r["id"])
            if c is None:
                continue
            out.append(r | {"name": c.name, "market": c.marketplace, "url": web(c.url), "campaign_status": c.status, "rate_micros": c.rate_per_1k_micros, "deadline": c.deadline.isoformat() if c.deadline else None,
                            "platforms": c.platforms, "read_on": max((e.verified_on.isoformat() for e in c.evidence), default=None)})
        sources = [s | {"blocked_by": [self._step(b) for b in s["blocked_by"]]} for s in seen["sources"]]
        return {"campaigns": out, "campaigns_on_file": self.store.conn.execute("SELECT count(*) FROM campaigns").fetchone()[0], "sources": sources, "note": seen.get("note")}

    # -------------------------------------------------------------- engine
    def engine(self) -> dict[str, Any]:
        f, cfg = self.f, self.f.cfg
        c = self.store.conn
        troubles = [{"at": r["at"], "kind": r["kind"], "level": r["level"], "subject": r["subject"], "data": json.loads(r["json"])} for r in c.execute(
            "SELECT * FROM events WHERE kind IN ('job.failed', 'job.died', 'worker.started', 'worker.stopped', 'worker.swept', 'worker.waiting', 'alarm.idle_blocked') ORDER BY id DESC LIMIT 25")]
        for t in troubles:
            job = self.store.job(t["subject"]) if t["subject"] else None
            t["title"] = self._title(job) if job else None
        use = f.report("models")["data"]
        known = with_measured(cfg).llm.models
        models = [m | {"measured": known[m["alias"]].evals} for m in use["set_up"]]
        r = cfg.resources
        room, disk = f.artifacts.usage(), shutil.disk_usage(cfg.paths.data_dir)
        cpu = resources.cpu_busy(0.2)
        settings = {"mode": cfg.pipeline.mode, "publishing": cfg.publishing.enabled, "money": cfg.operator.commercial_activation, "gpu": r.gpu, "threads": resources.threads(r), "windows": r.windows,
                    "yields": [*r.yield_to_programs, *(p.name for p in r.yield_to_files)], "watch": len(cfg.pipeline.watch), "budget_usd": str(cfg.llm.budget.daily_usd), "watts": cfg.pipeline.watts,
                    "platforms": cfg.pipeline.platforms, "session_minutes": cfg.approval.session_minutes, "tries": cfg.queue.max_attempts}
        order = [s for group in ("ingest", "source", "clip", "package") for s in STAGES[group]]
        times = f.report("throughput")["data"]
        times["stages"] = [{"stage": s} | times["stages"][s] for s in sorted(times["stages"], key=lambda s: order.index(s) if s in order else 99)]
        spent = c.execute("SELECT coalesce(sum(cost_micros), 0) FROM llm_usage WHERE billing='api' AND created_at>=?",
                          (datetime.fromtimestamp(time.time(), UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp(),)).fetchone()[0]
        return {"models": models, "model_use": use["use"], "api_spent_today_micros": spent, "speed": times, "quality": f.report("quality")["data"], "troubles": troubles, "settings": settings,
                "paused": ["all" if p == "*" else p for p in self.store.get_setting("queue.paused", [])], "worker": worker_signs(f),
                "machine": {"cpu_percent": cpu, "cores": os.cpu_count(), "ram_free_mb": resources.ram_free_mb(), "gpus": [{"name": g.name, "free_mb": g.free_mb, "busy_percent": g.busy_percent} for g in resources.gpus()],
                            "disk_free_bytes": disk.free, "disk_total_bytes": disk.total, "kept_free_bytes": int(cfg.artifacts.min_free_gb * 1e9), "ours_bytes": room["bytes"], "quota_bytes": room["quota_bytes"], "can_clean_bytes": room["reclaimable_bytes"]}}


# ------------------------------------------------------------------ words
def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _span(seconds: float) -> str:
    return f"{round(seconds)} seconds" if seconds < 90 else f"{round(seconds / 60)} minutes" if seconds < 5400 else f"{seconds / 3600:.1f} hours"


def to_vtt(srt: str) -> str:
    """The captions file in the form browsers read."""
    body = re.sub(r"(\d\d:\d\d:\d\d),(\d\d\d)", r"\1.\2", srt.replace("\r\n", "\n").lstrip("\ufeff"))
    return "WEBVTT\n\n" + body


def said_no(last: Approval | None) -> dict[str, Any]:
    """Why a clip was turned down. Answers from before the reasons had a place of their own kept them in the note."""
    if last is None:
        return {"why_not": [], "note": None}
    parts, known = (last.note or "").split("; "), {r.value for r in Reason}
    if last.reasons or not any(p in known for p in parts):
        return {"why_not": last.reasons, "note": last.note}
    return {"why_not": [p for p in parts if p in known], "note": "; ".join(p for p in parts if p not in known) or None}


def pair_id(a: str, b: str) -> str:
    return content_hash(sorted((a, b)))[:12]


def checklist(text: str) -> list[dict[str, Any]]:
    """The checklist of an export folder as steps with a heading each. Beside the page's own buttons the files have other names."""
    for file, here in (("from `post.txt`", "from this page"), ("`thumbnail.jpg` is a finished picture", "“Save the picture” gives you a finished one"), ("`clip.mp4`", "the video")):
        text = text.replace(file, here)
    out: list[dict[str, Any]] = []
    part = ""
    for line in text.splitlines():
        if line.startswith("## "):
            part = line[3:].strip()
        elif line.startswith("- [ ] "):
            out.append({"part": part, "text": re.sub(r"[`*]", "", line[6:])})
        elif line.startswith("      ") and out:
            out[-1]["text"] += " " + line.strip()
    return out


def visible(kinds: Sequence[str], sha: str, f: Factory) -> Path | None:
    """The file behind an id, when it is one a browser may have."""
    if not _SHA.fullmatch(sha):
        return None
    ref = f.artifacts.find(sha)
    if ref is None or ref.kind not in kinds:
        return None
    try:
        return f.artifacts.get(ref)
    except ArtifactError:
        return None

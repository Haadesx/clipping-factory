"""Looking at the whole: health, quality, speed, costs, permissions, money, models, opportunities. Reads only."""
from __future__ import annotations

import json
import math
import os
import shutil
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from clipfactory.core import host
from clipfactory.core.models import (
    Campaign,
    Candidate,
    Clip,
    LedgerKind,
    Preference,
    QAReport,
    Source,
    SourceUse,
)

from . import resources
from .records import Provenance
from .revise import history
from .worker import is_running

if TYPE_CHECKING:
    from clipfactory.service import Factory


INSTALL_FFMPEG = ("brew install ffmpeg-full, then ./deploy/install.sh once more, which finds it (Homebrew's plain ffmpeg has no libass)" if host.MAC
                  else "Install ffmpeg 6 or newer with libx264, libass and libzimg: sudo apt install ffmpeg")


# -------------------------------------------------------------- doctor
def doctor(f: Factory) -> list[dict[str, str]]:
    """Each line: what, status (good | note | bad), why, and one fix when there is something to fix."""
    from clipfactory.editing.styles import root
    from clipfactory.media import encoders  # not ``media.asr``: it brings scipy, which takes a second to load

    out: list[dict[str, str]] = []

    def say(what: str, ok: bool, why: str, fix: str = "", bad: bool = True) -> None:
        out.append({"what": what, "status": "good" if ok else "bad" if bad else "note", "why": why} | ({"fix": fix} if not ok else {}))

    tools = [t for t in ("ffmpeg", "ffprobe") if not (os.environ.get(f"CLIPFACTORY_{t.upper()}") or shutil.which(t))]
    say("ffmpeg", not tools, "ffmpeg and ffprobe are installed" if not tools else f"{' and '.join(tools)} not found", INSTALL_FFMPEG)
    if not tools:
        x264 = encoders.works("libx264")
        say("video encoder", x264, "x264 works" if x264 else "ffmpeg cannot encode with x264", INSTALL_FFMPEG)
        mute = encoders.captions_problem(root() / "assets/fonts/anton/Anton-Regular.ttf", "Anton")
        say("captions", not mute, mute or "ffmpeg draws captions in our own fonts", INSTALL_FFMPEG)
        if "zscale" not in encoders.filters():
            say("HDR video", False, "this ffmpeg cannot convert HDR footage, which phones often record", INSTALL_FFMPEG, bad=False)
        name, why = resources.pick_encoder(f.cfg.resources)
        say("gpu", True, f"clips are encoded with {name}: {why}")
    lock = json.loads((root() / "config" / "models.lock.json").read_text(encoding="utf-8"))["models"]
    home = Path((f.cfg.stages.get("asr") or {}).get("models_dir") or os.environ.get("CLIPFACTORY_MODELS") or root() / "models")
    absent = [m for m in lock if m["group"] == "core" and not all((home / name).is_file() for name in m["files"] if name.endswith((".onnx", ".txt")))]
    import importlib.util as iu
    own = (f.cfg.stages.get("asr") or {}).get("engine", "auto") not in ("auto", "sherpa_onnx") or iu.find_spec("faster_whisper") is not None
    deaf = not own and (iu.find_spec("sherpa_onnx") is None or any("speech to text" in m["use"] for m in absent))
    say("speech recognition", not deaf, "a speech engine is installed" if not deaf else "no speech engine is ready, so clips would have no captions", "Install sherpa-onnx and run: python scripts/fetch_models.py")
    say("model files", not absent, "all model files are there" if not absent else f"missing: {', '.join(m['use'] for m in absent)}", "Run: python scripts/fetch_models.py", bad=False)
    say("rules", (root() / "config" / "rules" / "rights.yaml").is_file(), "the permission rules can be read", "Set CLIPFACTORY_ROOT to the project folder.")
    room = resources.disk_room(f.cfg)
    say("disk", room.ok, room.why or f"{shutil.disk_usage(f.cfg.paths.data_dir).free / 1e9:.0f} GB free", room.fix or "")
    problems = [r[0] for r in f.store.conn.execute("PRAGMA quick_check") if r[0] != "ok"]
    say("database", not problems, "the database is sound" if not problems else f"the database is damaged: {problems[0]}", "Stop the worker and restore the newest file from the backups folder.")
    broken = Provenance(f.store).chain.verify()
    say("provenance", not broken, "every clip can be traced to its source" if not broken else broken[0], "Restore the newest backup; someone changed the record.")
    running = is_running(f.cfg)
    say("worker", running, "a worker is running" if running else "no worker is running", "Start it: clipfactory worker --background", bad=False)
    weak = f.authority.weaknesses()
    say("approval", not weak, "the approval file is out of this account's reach" if not weak else "; ".join(weak),
        "At a terminal: clipfactory operator setup" if not f.authority.is_set else "Use separate accounts: docs/OPERATIONS.md, 'Who can approve'.", bad=False)
    open_grants = [g.id for g in f.gate.registry.needs_confirmation()]
    say("permissions", not open_grants, "every permission was read by a person" if not open_grants else f"nobody has confirmed: {', '.join(open_grants[:8])}",
        f"Read the proof, then: clipfactory operator confirm {' '.join(open_grants[:8])}", bad=False)
    due = f.gate.registry.revalidation_due(f._today())
    say("permission checks", not due, "no permission needs a new check" if not due else f"checked too long ago: {', '.join(g.id for g in due[:8])}",
        f"Read the proof again, then: clipfactory operator confirm {' '.join(g.id for g in due[:8])}", bad=False)
    ready = _model_status(f)
    lacking = [m for m in ready if not m["ready"]]
    say("language models", not lacking, f"{len(ready)} models are set up" if ready else "no language model is set up; the built-in rules choose the moments",
        f"{lacking[0]['alias']}: {lacking[0]['why']}" if lacking else "", bad=False)
    copies = sorted(f.cfg.paths.resolved("backups").glob("clipfactory-*.db"))
    say("backup", bool(copies) or not f.store.schema_version, f"the newest copy of the database is {copies[-1].name}" if copies else "there is no copy of the database yet",
        "The worker makes one a day: clipfactory worker --background", bad=False)
    say("publishing", True, "publishing is " + ("on in the config; it still needs an approved clip" if f.cfg.publishing.enabled else "off"))
    return out


def _model_status(f: Factory) -> list[dict[str, Any]]:
    if not f.cfg.llm.models:
        return []
    from clipfactory.intelligence.evals import with_measured
    from clipfactory.providers import LLM
    with LLM(with_measured(f.cfg), f.store) as llm:
        return llm.status()


# -------------------------------------------------------------- reports
def quality(f: Factory) -> dict[str, Any]:
    latest: dict[str, QAReport] = {}
    for q in f.store.list(QAReport, order="created_at", desc=True, limit=5000):
        latest.setdefault(q.clip_id, q)
    failed = Counter(c.name for q in latest.values() for c in q.checks if c.status == "fail")
    answers = Counter(r["outcome"] for r in f.store.conn.execute("SELECT outcome FROM approvals"))
    n = len(latest)
    verdicts = Counter(q.verdict for q in latest.values())
    return {"clips_checked": n, "verdicts": dict(verdicts), "share_that_reaches_a_person": round((verdicts["pass"] + verdicts["human_review"]) / n, 3) if n else None,
            "checked_by": dict(Counter(q.scorer for q in latest.values())), "failed_checks": dict(failed.most_common(12)), "answers_by_people": dict(answers),
            "degraded_results": len(f.store.stage_runs(degraded=True, limit=5000))}


def _stage_events(f: Factory) -> list[dict[str, Any]]:
    return [json.loads(r["json"]) | {"at": r["at"], "subject": r["subject"]} for r in f.store.conn.execute("SELECT at, subject, json FROM events WHERE kind='stage.done' ORDER BY id DESC LIMIT 20000")]


def _spent(rows: list[dict[str, Any]]) -> dict[str, Any]:
    s = sorted(r["seconds"] for r in rows)
    cpu, peak = [r["cpu_s"] for r in rows if "cpu_s" in r], [r["peak_mb"] for r in rows if "peak_mb" in r]
    return {"times": len(s), "median_s": round(s[len(s) // 2], 1), "longest_s": round(s[-1], 1), "total_s": round(sum(s), 1), "cpu_s": round(sum(cpu), 1) if cpu else None,
            "peak_mb": max(peak) if peak else None}


def throughput(f: Factory) -> dict[str, Any]:
    rows, stages = _stage_events(f), {}
    for r in rows:
        stages.setdefault(r["stage"], []).append(r)
    day = f.store.clock() - 86400
    made = f.store.conn.execute("SELECT count(*) FROM renders").fetchone()[0]
    return {"stages": {k: _spent(v) for k, v in stages.items()},
            "renders": made, "renders_last_24h": f.store.conn.execute("SELECT count(*) FROM renders WHERE created_at>=?", (day,)).fetchone()[0],
            "source_hours": round(sum(s.duration_s for s in f.store.list(Source, limit=100_000)) / 3600, 2), "queue": f.store.queue_counts()}


def costs(f: Factory) -> dict[str, Any]:
    from clipfactory.finance import CostRates, WorkDone, cost_of
    seconds = sum(r["seconds"] for r in _stage_events(f))
    api = f.store.conn.execute("SELECT coalesce(sum(cost_micros), 0) FROM llm_usage WHERE billing='api'").fetchone()[0]
    clips = f.store.conn.execute("SELECT count(*) FROM renders").fetchone()[0]
    watts = f.cfg.pipeline.watts
    out: dict[str, Any] = {"work_hours": round(seconds / 3600, 3), "api_micros": api, "renders": clips, "stored_gb": round(f.artifacts.total_bytes() / 1e9, 2)}
    if watts is None:
        return out | {"electricity_micros": None, "note": "electricity is unknown until pipeline.watts holds a measured number"}
    kwh = round(float(f.cfg.llm.electricity_usd_per_kwh) * 1_000_000)
    c = cost_of(WorkDone(gpu_hours=seconds / 3600, api_micros=api), CostRates(watts=watts, electricity_micros_per_kwh=kwh, storage_micros_per_gb_month=0, human_micros_per_hour=0))
    return out | {"electricity_micros": c.electricity_micros, "cash_micros": c.cash_micros, "cash_micros_per_render": round(c.cash_micros / clips) if clips else None,
                  "assumes": {"watts": watts, "usd_per_kwh": str(f.cfg.llm.electricity_usd_per_kwh)}}


def rights(f: Factory) -> dict[str, Any]:
    registry, today = f.gate.registry, f._today()
    due = {g.id for g in registry.revalidation_due(today)}
    used = Counter(u.grant_id for u in f.store.list(SourceUse, limit=100_000))
    grants = [{"id": g.id, "creator_id": g.creator_id, "permission": g.permission.value, "confirmed": g.human_confirmed, "check_due": g.id in due,
               "expires_on": g.expires_on.isoformat() if g.expires_on else None, "files": used[g.id]} for g in registry.repo.list_grants()]
    gates = Counter((r["action"], r["outcome"]) for r in f.store.conn.execute("SELECT action, outcome FROM decisions"))
    problems = Provenance(f.store).chain.verify()
    return {"grants": grants, "answers": {f"{a}: {o}": n for (a, o), n in sorted(gates.items())}, "provenance_problems": problems}


def money(f: Factory) -> dict[str, Any]:
    totals = f.store.ledger_totals()
    return {"micros": totals, "note": "estimated, pending and approved money is not income; only received money is", "has_income": totals[LedgerKind.RECEIVED.value] > 0}


def learning(f: Factory) -> dict[str, Any]:
    """What people's answers teach so far. It changes nothing; a person puts a result into the config."""
    from dataclasses import asdict

    from clipfactory.distribution import review
    from clipfactory.intelligence import learning as ml
    from clipfactory.intelligence.config import SelectConfig

    seen: dict[str, Candidate | None] = {}

    def candidate(clip_id: str, candidate_id: str | None, render: str | None) -> Candidate | None:
        """The moment as it was when the person looked."""
        key = candidate_id or next((r["candidate_id"] for r in history(f.store, clip_id) if r.get("render_sha256") == render), None)
        clip = None if key else f.store.get(Clip, clip_id)
        key = key or (clip.candidate_id if clip else "")
        if key not in seen:
            seen[key] = f.store.get(Candidate, key)
        return seen[key]

    last: dict[str, dict[str, Any]] = {}
    trims, answers = [], review.decisions(f.store)
    for d in answers:
        if (c := candidate(d["clip_id"], d.get("candidate_id"), d.get("render_sha256"))) is None:
            continue
        if d["outcome"] == "revise" and d.get("moved"):
            trims.append(ml.Review(c, "approved", start_moved=d["moved"][0] or None, end_moved=d["moved"][1] or None))
        elif d["outcome"] in ("approve", "reject"):
            last[d["clip_id"]] = {"review": ml.Review(c, "approved" if d["outcome"] == "approve" else "rejected", tuple(d.get("reasons", [])))}
    prefs = f.store.list(Preference, limit=100_000)
    clips = {i: c for p in prefs for i in (p.winner, p.loser) if (c := candidate(i, None, None))}
    cfg = SelectConfig.of(f.cfg)
    pairs = ml.from_preferences(prefs, clips) + ml.from_reviews([r["review"] for r in last.values()])
    update = ml.learn(pairs)
    return {"reviews": review.summary(f.store), "preferences": len(prefs), "pairs": len(pairs), "weights": asdict(update) | {"changes": ml.learned_signals(update)},
            "edges": asdict(ml.edges_from_trims(trims, cfg.lead_s, cfg.tail_s)), "posts": f.store.conn.execute("SELECT count(*) FROM publications WHERE state='posted'").fetchone()[0],
            "readings": f.store.conn.execute("SELECT count(*) FROM metrics").fetchone()[0],
            "note": "To use new weights, put them under stages.select.weights in the config file. Reports about views: docs/LEARNING.md."}


def models(f: Factory) -> dict[str, Any]:
    rows = f.store.conn.execute("SELECT task, route, provider, requested_model, reported_model, count(*) calls, sum(ok) ok, sum(mismatch) other_model_answered, sum(cost_micros) cost_micros, "
                                "round(avg(wall_s), 2) mean_s FROM llm_usage GROUP BY task, route, provider, requested_model, reported_model ORDER BY calls DESC LIMIT 100")
    return {"use": [dict(r) for r in rows], "set_up": _model_status(f)}


KINDS: dict[str, Callable[[Factory], dict[str, Any]]] = {"quality": quality, "costs": costs, "throughput": throughput, "rights": rights, "money": money, "models": models, "learning": learning}


# -------------------------------------------------------------- opportunities
def _priors() -> Any:
    """Starting beliefs, from data/financial_assumptions.json. The weights are house rules."""
    from clipfactory.editing.styles import root
    from clipfactory.opportunities import Priors
    d = json.loads(Path(root() / "data" / "financial_assumptions.json").read_text(encoding="utf-8"))
    v, b = d["views"], d["streams"]["B"]
    m = v["median_per_clip"]
    return Priors(median_views=m["mode"], sigma_log=v["sigma_log"]["mode"], median_uncertainty_log=math.log(m["high"] / m["low"]) / 2.563, acceptance_mean=b["acceptance"]["mode"],
                  acceptance_weight=5, reliability_mean=b["reliability"]["mode"], reliability_weight=5, published_rate_weight=5)


def opportunities(f: Factory) -> dict[str, Any]:
    from clipfactory.opportunities import Opportunity, rank
    items = []
    for c in f.store.list(Campaign, limit=2000):
        ctx = f.gate.context(source=None, use=None)
        ctx.campaign, ctx.platform = c, c.platforms[0] if c.platforms else None
        ctx.grant = f.gate.registry.find_grant(c.creator_id, campaign_id=c.id, on=ctx.today) if c.creator_id else None
        items.append(Opportunity(id=c.id, context=ctx, clips_planned=10, cost_per_clip_micros=0))
    campaigns = [r.model_dump(mode="json") for r in rank(items, f.gate.engine, _priors())]
    sources = []
    for u in f.store.list(SourceUse, limit=2000):
        source = f.store.get(Source, u.source_id)
        a = f.gate.ask("package", f.gate.context(source=source, use=u, platform=(f.cfg.pipeline.platforms or ["youtube"])[0]))
        clips = f.store.conn.execute("SELECT count(*) FROM clips WHERE use_id=?", (u.id,)).fetchone()[0]
        sources.append({"use_id": u.id, "title": source.title if source else None, "clips": clips, "can_be_packaged": a.ok, "blocked_by": a.blocked_by})
    sources.sort(key=lambda s: (not s["can_be_packaged"], s["clips"]))
    return {"campaigns": campaigns[:50], "sources": sources[:50], "note": "Pay is an estimate from public figures and leaves out the cost of your time. It is not a promise."}

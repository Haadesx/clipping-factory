"""What we learn from our own posts, and what we may not conclude.

Two kinds of evidence, never mixed. A **test** was written down first, changed one thing, and let chance decide which
clip got which version. A **pattern** is anything else in past posts; it suggests what to test and nothing more. Only a
finished test can move a default, and by itself only by a few percentage points from what a person set.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any, Literal

import numpy as np
from pydantic import Field, model_validator

from ..core.db import ConflictError, Store
from ..core.events import Events
from ..core.models import Actor, Candidate, Clip, EditPlan, M, Source
from ..distribution.publications import everything, out_there
from .metrics import at_age
from .stats import compare_logs, cramers_v, shrink

FACTORS = ("style", "hook_type", "length", "niche")
MIN_ARM = 20                                             # house rule: clips per version before a test may say anything
MIN_CLIPS, MIN_SOURCES = 20, 5                           # house rule: the same for a pattern, from at least five recordings
MAX_AUTO = 0.05                                          # house rule: share points a result may move by itself, in total
Metric = Literal["views", "qualified_views", "engaged_views", "avg_watch_s"]


class LearningError(ValueError):
    pass


# ---------------------------------------------------------------- what a clip was
def hook_type(text: str) -> str:
    """How the first sentence opens, by simple rules."""
    first = re.split(r"(?<=[.!?])\s+", text.strip(), maxsplit=1)[0]
    if first.endswith("?") or re.match(r"(?i)(what|why|how|who|when|where|which|do|does|did|is|are|can|have you)\b", first):
        return "question"
    if re.search(r"\d|\b(half|double|twice|hundred|thousand|million|billion|percent)\b", first, re.I):
        return "number"
    if re.match(r"(?i)(i|we|my|our)\b", first):
        return "personal"
    return "statement" if first else "none"


def length_band(seconds: float) -> str:
    return "under 20 s" if seconds < 20 else "20-40 s" if seconds < 40 else "40-60 s" if seconds < 60 else "60 s or more"


class Observation(M):
    clip_id: str
    source_id: str
    platform: str
    posted_at: datetime
    outcome: float
    factors: dict[str, str]


def observations(store: Store, metric: Metric = "views", *, platform: str, days: float = 7) -> list[Observation]:
    """One row per public post with a reading near the same age. Everything else is left out rather than guessed."""
    out = []
    for p in everything(store, platform=platform, state="posted"):
        clip = store.get(Clip, p.clip_id)
        if clip is None or p.posted_at is None or p.privacy in ("private", "unlisted"):
            continue
        seen = at_age(store.metrics(clip.id, platform), p.posted_at, days, metric)
        if seen is None:
            continue
        cand, plan, source = store.get(Candidate, clip.candidate_id), store.get(EditPlan, clip.plan_id or ""), store.get(Source, clip.source_id)
        factors = {"style": plan.style if plan else None, "length": length_band(plan.out_duration) if plan else None,
                   "hook_type": hook_type(cand.transcript_text) if cand else None, "niche": source.niche if source else None}
        out.append(Observation(clip_id=clip.id, source_id=clip.source_id, platform=platform, posted_at=p.posted_at, outcome=seen.value,
                               factors={k: v for k, v in factors.items() if v}))
    return out


# ---------------------------------------------------------------- patterns
class Level(M):
    value: str
    clips: int
    sources: int
    median: float
    enough: bool
    raw_ratio: float | None = None
    ratio: float | None = None                           # shrunk; against the average level
    low: float | None = None
    high: float | None = None


class Pattern(M):
    factor: str
    levels: list[Level]
    tangled_with: list[str] = Field(default_factory=list)
    kind: Literal["pattern"] = "pattern"                 # never "test"


def pattern(rows: Sequence[Observation], factor: str, *, seed: int = 0) -> Pattern:
    """Clips cut from one recording share its luck, so each recording counts once per level."""
    groups: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if factor in r.factors:
            groups[r.factors[factor]][r.source_id].append(r.outcome)
    units = {k: [math.expm1(float(np.mean(np.log1p(v)))) for v in by.values()] for k, by in groups.items()}
    usable = {k: v for k, v in units.items() if len(v) >= 2}
    est = shrink(usable, seed=seed) if len(usable) >= 2 else {}
    levels = []
    for k, by in sorted(groups.items(), key=lambda x: -sum(map(len, x[1].values()))):
        flat = [x for v in by.values() for x in v]
        ok = len(flat) >= MIN_CLIPS and len(by) >= MIN_SOURCES
        e = est.get(k) if ok else None
        levels.append(Level(value=k, clips=len(flat), sources=len(by), median=float(np.median(flat)), enough=ok, raw_ratio=e.raw_ratio if e else None,
                            ratio=e.ratio if e else None, low=e.low if e else None, high=e.high if e else None))
    tangled = []
    for other in FACTORS:
        both = [(r.factors[factor], r.factors[other]) for r in rows if factor in r.factors and other in r.factors]
        if other != factor and len(both) >= 10 and cramers_v([a for a, _ in both], [b for _, b in both]) > 0.5:
            tangled.append(other)
    return Pattern(factor=factor, levels=levels, tangled_with=tangled)


# ---------------------------------------------------------------- tests
class Experiment(M):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,40}$")
    hypothesis: str = Field(min_length=20)               # "Showing the title for 2 s raises views at 7 days, because ..."
    variable: Literal["style", "hook_type", "length", "niche", "selector", "caption_style", "title", "thumbnail", "post_time"]
    arms: list[str] = Field(min_length=2, max_length=4)  # the first is what we do today
    platform: str
    metric: Metric = "views"
    days: float = Field(default=7, gt=0, le=90)          # age of a post when it is measured
    min_per_arm: int = Field(default=30, ge=MIN_ARM)
    stop_on: date
    created_by: str
    created_at: datetime
    assigned: dict[str, str] = Field(default_factory=dict)
    closed: bool = False

    @model_validator(mode="after")
    def _one_change(self) -> Experiment:
        if len({a.strip().casefold() for a in self.arms}) != len(self.arms) or not all(a.strip() for a in self.arms):
            raise ValueError("every version needs its own name")
        if self.stop_on <= self.created_at.date():
            raise ValueError("the stop date must lie in the future")
        return self

    @property
    def detectable(self) -> float:
        return detectable_ratio(self.min_per_arm)


def detectable_ratio(per_arm: int, spread: float = 1.3) -> float:
    """The smallest true difference this size of test would usually (80%) notice, as a ratio. ``spread`` is the standard
    deviation of log views; 1.3 is an assumption until we have our own posts to measure it on."""
    return math.exp((1.96 + 0.84) * spread * math.sqrt(2 / per_arm))


_PREFIX = "experiment:"


def experiments(store: Store) -> list[Experiment]:
    import json
    rows = store.conn.execute("SELECT value FROM settings WHERE substr(key, 1, ?)=? ORDER BY key", (len(_PREFIX), _PREFIX))
    return [Experiment.model_validate(json.loads(r[0])) for r in rows]


def experiment(store: Store, exp_id: str) -> Experiment:
    row = store.get_setting(_PREFIX + exp_id)
    if row is None:
        raise LearningError(f"no test called '{exp_id}'")
    return Experiment.model_validate(row)


def _save(store: Store, exp: Experiment) -> Experiment:
    store.set_setting(_PREFIX + exp.id, exp.model_dump(mode="json"))
    return exp


def register(store: Store, **plan: Any) -> Experiment:
    """Write the test down before anything is posted. It cannot be changed afterwards, only closed."""
    exp = Experiment(**({"created_at": datetime.fromtimestamp(store.clock(), UTC)} | plan))
    with store.tx():
        if store.get_setting(_PREFIX + exp.id) is not None:
            raise ConflictError(f"the test '{exp.id}' exists; a changed plan is a new test with a new name")
        if exp.assigned or exp.closed:
            raise LearningError("a new test starts empty")
        _save(store, exp)
        Events(store).emit("experiment.registered", exp.id, hypothesis=exp.hypothesis, variable=exp.variable, arms=exp.arms, stop_on=exp.stop_on.isoformat(), by=exp.created_by)
    return exp


def assign(store: Store, exp_id: str, clip_id: str) -> str:
    """Which version this clip gets, by chance in balanced blocks. The same clip always gets the same answer."""
    with store.tx():
        exp = experiment(store, exp_id)
        if clip_id in exp.assigned:
            return exp.assigned[clip_id]
        if exp.closed or datetime.fromtimestamp(store.clock(), UTC).date() > exp.stop_on:
            raise LearningError("this test takes no more clips")
        clip = store.get(Clip, clip_id)
        if clip is None:
            raise LearningError(f"no clip {clip_id}")
        if clip.state.value in ("published", "submitted", "retired", "rejected") or out_there(store, clip_id):
            raise LearningError("this clip is already out or dropped; a version has to be drawn before posting")
        if other := next((e.id for e in experiments(store) if e.id != exp_id and not e.closed and clip_id in e.assigned), None):
            raise LearningError(f"this clip is already in the test '{other}'; two changes at once cannot be told apart")
        n = len(exp.assigned)
        block, place = divmod(n, len(exp.arms))
        seed = int.from_bytes(hashlib.sha256(f"{exp.id}:{block}:{exp.created_at.isoformat()}".encode()).digest()[:8])
        arm = exp.arms[int(np.random.default_rng(seed).permutation(len(exp.arms))[place])]
        exp.assigned = exp.assigned | {clip_id: arm}
        _save(store, exp)
        Events(store).emit("experiment.assigned", clip_id, experiment=exp.id, arm=arm)
    return arm


class ArmResult(M):
    arm: str
    assigned: int
    measured: int
    median: float | None = None
    ratio: float | None = None                           # against the first arm
    low: float | None = None
    high: float | None = None


class TestResult(M):
    __test__ = False                                     # not a pytest class
    id: str
    state: Literal["running", "too_few", "finished"]
    arms: list[ArmResult]
    winner: str | None = None
    message: str
    warnings: list[str] = Field(default_factory=list)


def result(store: Store, exp_id: str) -> TestResult:
    """Counts while it runs; numbers only at the end. Looking early and stopping on a good day is how chance wins."""
    exp = experiment(store, exp_id)
    today = datetime.fromtimestamp(store.clock(), UTC).date()
    posts = {p.clip_id: p for p in everything(store, platform=exp.platform, state="posted")}
    by: dict[str, list[float]] = {a: [] for a in exp.arms}
    changed = 0
    for clip_id, arm in exp.assigned.items():
        p = posts.get(clip_id)
        seen = at_age(store.metrics(clip_id, exp.platform), p.posted_at, exp.days, exp.metric) if p and p.posted_at and p.privacy not in ("private", "unlisted") else None
        if seen:
            by[arm].append(seen.value)
        if exp.variable == "style" and (clip := store.get(Clip, clip_id)) and (plan := store.get(EditPlan, clip.plan_id or "")) and plan.style != arm:
            changed += 1
    given = Counter(exp.assigned.values())
    arms = [ArmResult(arm=a, assigned=given[a], measured=len(by[a])) for a in exp.arms]
    least = min(len(v) for v in by.values())
    warnings = [f"{changed} clips did not get the version drawn for them. They still count for the version drawn."] if changed else []
    shares = [len(by[a]) / given[a] for a in exp.arms if given[a]]
    if shares and max(shares) - min(shares) > 0.2:
        warnings.append("Many more clips of one version were lost before they could be measured. That alone can make a difference.")
    if least < exp.min_per_arm:
        if today <= exp.stop_on and not exp.closed:
            return TestResult(id=exp.id, state="running", arms=arms, warnings=warnings,
                              message=f"Running: {least} of {exp.min_per_arm} clips measured in the smallest group. No numbers before the end.")
        return TestResult(id=exp.id, state="too_few", arms=arms, warnings=warnings,
                          message=f"Stopped with {least} of the {exp.min_per_arm} clips it needed in each group. It says nothing either way.")
    level = 1 - 0.05 / (len(exp.arms) - 1)               # more versions, more chances to be fooled: a stricter bar for each
    for a in arms:
        a.median = float(np.median(by[a.arm]))
        if a.arm != exp.arms[0]:
            e = compare_logs(by[a.arm], by[exp.arms[0]], level)
            a.ratio, a.low, a.high = e.ratio, e.low, e.high
    better = [a for a in arms[1:] if (a.low or 0) > 1]
    if better:
        best = max(better, key=lambda a: a.low or 0)
        return TestResult(id=exp.id, state="finished", arms=arms, winner=best.arm, warnings=warnings,
                          message=f"'{best.arm}' did better than '{exp.arms[0]}': {best.ratio:.2f} times as many, somewhere between {best.low:.2f} and {best.high:.2f}.")
    if all((a.high or 9) < 1 for a in arms[1:]):
        return TestResult(id=exp.id, state="finished", arms=arms, winner=exp.arms[0], warnings=warnings, message=f"What we do today, '{exp.arms[0]}', did better.")
    return TestResult(id=exp.id, state="finished", arms=arms, warnings=warnings,
                      message=f"No clear difference. A test of this size usually misses anything smaller than {detectable_ratio(least):.1f} times.")


def close(store: Store, exp_id: str, *, actor: Actor, reason: str) -> Experiment:
    if actor.kind != "human" or not reason.strip():
        raise LearningError("a person closes a test early, and says why")
    with store.tx():
        exp = experiment(store, exp_id)
        exp.closed = True
        Events(store).emit("experiment.closed", exp_id, by=actor.name, reason=reason)
        return _save(store, exp)


# ---------------------------------------------------------------- acting on it
class Advice(M):
    """``do`` is None when nothing may be recommended, and ``why`` says so."""
    do: str | None
    why: str
    basis: Literal["test", "none"]


def advise(store: Store, exp_id: str) -> Advice:
    r = result(store, exp_id)
    exp = experiment(store, exp_id)
    if r.state != "finished" or r.winner is None:
        return Advice(do=None, why=r.message, basis="none")
    if r.winner == exp.arms[0]:
        return Advice(do=f"Keep {exp.variable} as it is ('{r.winner}').", why=r.message, basis="test")
    return Advice(do=f"Use '{r.winner}' for {exp.variable} on {exp.platform}.", why=r.message, basis="test")


def advise_from_pattern(p: Pattern) -> Advice:
    """A pattern never recommends a default. It can propose the next test."""
    ready = [x for x in p.levels if x.enough and x.low is not None]
    thin = [x.value for x in p.levels if not x.enough]
    if len(ready) < 2:
        return Advice(do=None, why=f"Too few posts to compare {p.factor}: at least {MIN_CLIPS} clips from {MIN_SOURCES} recordings are needed for two values"
                                   f"{' (short: ' + ', '.join(thin) + ')' if thin else ''}.", basis="none")
    best = max(ready, key=lambda x: x.low or 0)
    if (best.low or 0) <= 1:
        return Advice(do=None, why=f"No value of {p.factor} stands out from the rest.", basis="none")
    return Advice(do=None, why=f"'{best.value}' went with more views in past posts. That is not proof; it is worth a test.", basis="none")


class Shares(M):
    """How often each value is used. ``baseline`` is what a person set; ``current`` may drift from it by MAX_AUTO at most."""
    variable: str
    baseline: dict[str, float]
    current: dict[str, float]
    set_by: str
    results_used: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _sums(self) -> Shares:
        for s in (self.baseline, self.current):
            if not s or any(v < 0 for v in s.values()) or abs(sum(s.values()) - 1) > 1e-6:
                raise ValueError("shares must be zero or more and add up to 1")
        if self.baseline.keys() != self.current.keys() or any(abs(self.baseline[k] - self.current[k]) > MAX_AUTO + 1e-9 for k in self.baseline):
            raise ValueError(f"the shares in use may differ from what a person set by {MAX_AUTO:.0%} at most")
        return self


def set_shares(store: Store, variable: str, shares: Mapping[str, float], *, actor: Actor) -> Shares:
    if actor.kind != "human":
        raise LearningError("only a person can set the defaults")
    s = Shares(variable=variable, baseline=dict(shares), current=dict(shares), set_by=actor.name)
    with store.tx():
        store.set_setting(f"shares:{variable}", s.model_dump(mode="json"))
        Events(store).emit("learning.shares_set", variable, shares=dict(shares), by=actor.name)
    return s


def get_shares(store: Store, variable: str) -> Shares | None:
    row = store.get_setting(f"shares:{variable}")
    return Shares.model_validate(row) if row else None


def nudge(store: Store, exp_id: str) -> tuple[Shares, str]:
    """The only change this program makes by itself: a finished test moves the winner's share up a little.

    The limit is on the total distance from what a person set, so ten good tests move it no further than one.
    """
    advice, exp = advise(store, exp_id), experiment(store, exp_id)
    with store.tx():
        s = get_shares(store, exp.variable)
        if s is None:
            raise LearningError(f"no shares are set for {exp.variable}; a person does that first")
        winner = result(store, exp_id).winner
        if advice.basis != "test" or winner is None or exp_id in s.results_used:
            return s, "Nothing changed. " + ("This result was used before." if exp_id in s.results_used else advice.why)
        if winner not in s.baseline:
            return s, f"Nothing changed. '{winner}' is not among the values in use; a person has to add it."
        room = min(s.baseline[winner] + MAX_AUTO, 1.0) - s.current[winner]
        others = {k: v - max(0.0, s.baseline[k] - MAX_AUTO) for k, v in s.current.items() if k != winner}
        step = max(0.0, min(room, sum(others.values())))
        take = step / sum(others.values()) if step else 0.0
        current = {k: v + step if k == winner else v - others[k] * take for k, v in s.current.items()}
        s = Shares(variable=s.variable, baseline=s.baseline, current=current, set_by=s.set_by, results_used=[*s.results_used, exp_id])
        store.set_setting(f"shares:{exp.variable}", s.model_dump(mode="json"))
        Events(store).emit("learning.nudged", exp.variable, experiment=exp_id, winner=winner, by_points=round(step, 4), current=current)
    return s, (f"'{winner}' is now used for {s.current[winner]:.0%} of clips instead of {s.current[winner] - step:.0%}. "
               f"A larger change is yours to make: {advice.do}" if step else f"Nothing changed: the limit of {MAX_AUTO:.0%} is used up. {advice.do}")


# ---------------------------------------------------------------- the report
def report(store: Store, *, platform: str, metric: Metric = "views", days: float = 7) -> str:
    rows = observations(store, metric, platform=platform, days=days)
    name = metric.replace("_", " ")
    lines = [f"# What our posts on {platform} say", "", f"{len(rows)} public posts have {name} at about {days:g} days. "
             f"{'Raw views are plays that started; they are not what a payer counts.' if metric == 'views' else ''}".strip(), "", "## Tests", ""]
    mine = [e for e in experiments(store) if e.platform == platform]
    for e in mine:
        r = result(store, e.id)
        lines += [f"**{e.id}** ({e.variable}: {' or '.join(e.arms)}; ends {e.stop_on}). {e.hypothesis}", "", r.message, *r.warnings, ""]
    if not mine:
        lines += ["No test has been written down. Without one, nothing below can be more than a hint.", ""]
    lines += ["## Patterns in past posts (not proof)", "",
              "These clips were not chosen by chance: good footage may simply have got a certain style. The ranges are pulled together where there are few posts.", ""]
    for f in FACTORS:
        p = pattern(rows, f)
        if not p.levels:
            continue
        lines += [f"### {f.replace('_', ' ').capitalize()}", "", "| Value | Clips | Recordings | Middle post | Against the average |", "|---|---|---|---|---|"]
        for x in p.levels:
            against = f"{x.ratio:.2f} times ({x.low:.2f} to {x.high:.2f})" if x.ratio is not None and x.low is not None and x.high is not None else "too few to say"
            lines.append(f"| {_cell(x.value)} | {x.clips} | {x.sources} | {x.median:,.0f} | {against} |")
        lines += ["", advise_from_pattern(p).why]
        if p.tangled_with:
            lines.append(f"It changes together with {' and '.join(t.replace('_', ' ') for t in p.tangled_with)}, so the two cannot be told apart.")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _cell(x: str) -> str:
    return " ".join(x.split()).replace("|", "\\|")



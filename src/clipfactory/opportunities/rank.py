"""Which campaigns are worth the next clips.

Expected net profit = pay for the views we expect x chance of acceptance x chance of really being paid - costs.
Items are sorted by a cautious version of that figure, where everything we have not seen for ourselves is
pulled down, so a campaign cannot win by being unknown. The rule engine decides what may be worked on at
all; items a person could unblock stay visible with the steps, instead of quietly disappearing.
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from statistics import NormalDist
from typing import Literal

from pydantic import Field

from clipfactory.core.models import Campaign, M
from clipfactory.finance.money import fee_ceil, usd
from clipfactory.finance.payout import payout
from clipfactory.rights import RuleContext, RuleEngine, Step

_POINTS = 200
_CHECKED_ACTIONS = ("ingest", "process", "render", "package", "publish", "submit")
_CHECKED_SCOPES = ("rights", "campaign", "platform")     # clip and operator questions come later


class TrackRecord(M):
    """What happened to us so far, e.g. 7 of 10 submissions accepted."""
    good: int = Field(default=0, ge=0)
    total: int = Field(default=0, ge=0)


class ViewRecord(M):
    """Qualified views per clip on comparable posts of ours."""
    median: float | None = Field(default=None, gt=0)
    sigma_log: float | None = Field(default=None, ge=0, le=5)
    clips: int = Field(default=0, ge=0)


class Priors(M):
    """What to believe before we have our own numbers. Comes from configuration, never from code."""
    median_views: float = Field(gt=0)
    sigma_log: float = Field(ge=0, le=5)
    median_uncertainty_log: float = Field(gt=0)          # how wrong the median could be, in log units
    acceptance_mean: float = Field(ge=0, le=1)
    acceptance_weight: float = Field(gt=0)               # worth this many observations
    reliability_mean: float = Field(ge=0, le=1)
    reliability_weight: float = Field(gt=0)
    published_rate_weight: float = Field(default=0, ge=0)   # most trust in an acceptance rate the campaign states
    caution: float = Field(default=1.0, ge=0)            # standard errors taken off for the cautious figure
    unknown_budget_factor: float = Field(default=0.5, ge=0, le=1)


class Opportunity(M):
    id: str
    context: RuleContext                                 # campaign, permission, platform and account
    clips_planned: int = Field(gt=0)
    cost_per_clip_micros: int = Field(ge=0)              # including the operator's time
    fixed_cost_micros: int = Field(default=0, ge=0)
    views: ViewRecord = Field(default_factory=ViewRecord)
    acceptance: TrackRecord = Field(default_factory=TrackRecord)
    reliability: TrackRecord = Field(default_factory=TrackRecord)
    already_earned_micros: int = Field(default=0, ge=0)


Status = Literal["ready", "needs_action", "not_worth_it", "pay_unknown", "blocked"]
_ORDER: dict[str, int] = {"ready": 0, "needs_action": 1, "not_worth_it": 2, "pay_unknown": 3, "blocked": 4}


class Estimate(M):
    cautious: float
    expected: float
    hopeful: float


class Ranked(M):
    rank: int
    id: str
    status: Status
    net_cautious_micros: int | None
    net_expected_micros: int | None
    net_hopeful_micros: int | None
    explanation: list[str]
    next_steps: list[Step] = Field(default_factory=list)


def rate_estimate(record: TrackRecord, mean: float, weight: float, caution: float) -> Estimate:
    """A share learned from few cases stays near the starting belief and keeps a wide margin."""
    if record.good > record.total:
        raise ValueError("more good outcomes than cases")
    n = record.total + weight
    m = (record.good + mean * weight) / n
    margin = caution * math.sqrt(m * (1 - m) / (n + 1))
    return Estimate(cautious=max(0.0, m - margin), expected=m, hopeful=min(1.0, m + margin))


def view_estimate(record: ViewRecord, priors: Priors) -> tuple[Estimate, float]:
    """The typical clip's views, and how unevenly clips are spread around it."""
    sigma = record.sigma_log if record.sigma_log is not None else priors.sigma_log
    mu, precision = math.log(priors.median_views), priors.median_uncertainty_log ** -2
    if record.median and record.clips:
        seen = record.clips / max(sigma, 0.1) ** 2
        mu = (mu * precision + math.log(record.median) * seen) / (precision + seen)
        precision += seen
    margin = priors.caution / math.sqrt(precision)
    return Estimate(cautious=math.exp(mu - margin), expected=math.exp(mu), hopeful=math.exp(mu + margin)), sigma


def expected_gross(campaign: Campaign, median_views: float, sigma_log: float, already_earned_micros: int = 0) -> float:
    """Average pay for one clip across the whole spread of views, so minimum views and caps count properly.
    The top 0.25% of clips is left out, which errs on the low side."""
    normal = NormalDist()
    total = 0
    for i in range(_POINTS):
        views = median_views * math.exp(sigma_log * normal.inv_cdf((i + 0.5) / _POINTS))
        total += payout(campaign, int(views), participant_paid_micros=already_earned_micros).gross_micros
    return total / _POINTS


def _net(o: Opportunity, campaign: Campaign, median: float, sigma: float, accepted: float, paid: float, budget_factor: float) -> int:
    gross = o.clips_planned * accepted * expected_gross(campaign, median, sigma, o.already_earned_micros)
    limits = [campaign.budget_remaining_micros,
              None if campaign.max_payout_per_participant_micros is None else campaign.max_payout_per_participant_micros - o.already_earned_micros]
    gross = min([gross, *(max(0, x) for x in limits if x is not None)])
    whole = int(gross)
    return int((whole - fee_ceil(whole, campaign.platform_fee_bps)) * paid * budget_factor) - o.clips_planned * o.cost_per_clip_micros - o.fixed_cost_micros


def check(engine: RuleEngine, ctx: RuleContext) -> tuple[bool, list[Step], list[str]]:
    """Would the permission, campaign and platform rules allow this all the way to submission?"""
    ok, steps, reasons = True, {}, []
    for action in _CHECKED_ACTIONS:
        ruling = engine.evaluate(action, ctx, scopes=_CHECKED_SCOPES)
        ok &= ruling.decision.outcome == "allow"
        for f in ruling.findings:
            if f.effect != "allow" and not f.cleared_by and f.reason not in reasons:
                reasons.append(f.reason)
        for s in engine.steps(ruling):
            old = steps.get(s.do)
            if old is None or (old.human_can_clear and not s.human_can_clear):
                steps[s.do] = s
    return ok, sorted(steps.values(), key=lambda s: (not s.dead_end, s.human_can_clear)), reasons


def assess(o: Opportunity, engine: RuleEngine, priors: Priors) -> Ranked:
    campaign = o.context.campaign
    ok, steps, reasons = check(engine, o.context)
    dead = any(s.dead_end for s in steps)
    lines: list[str] = []
    net: dict[str, int] | None = None
    if campaign is None or (campaign.rate_per_1k_micros is None and campaign.flat_fee_micros is None):
        lines.append("The pay is not known, so this cannot be compared with the others.")
    else:
        views, sigma = view_estimate(o.views, priors)
        mean, weight = priors.acceptance_mean, priors.acceptance_weight
        if campaign.acceptance_rate is not None and priors.published_rate_weight:
            stated = priors.published_rate_weight        # a rate from three submissions is worth three, not more
            if campaign.acceptance_samples is not None:
                stated = min(stated, campaign.acceptance_samples)
            both = weight + stated
            mean, weight = (mean * weight + campaign.acceptance_rate * stated) / both, both
        accepted = rate_estimate(o.acceptance, mean, weight, priors.caution)
        paid = rate_estimate(o.reliability, priors.reliability_mean, priors.reliability_weight, priors.caution)
        budget = priors.unknown_budget_factor if campaign.budget_remaining_micros is None else 1.0
        net = {k: _net(o, campaign, getattr(views, k), sigma, getattr(accepted, k), getattr(paid, k), budget if k == "cautious" else 1.0)
               for k in ("cautious", "expected", "hopeful")}
        costs = o.clips_planned * o.cost_per_clip_micros + o.fixed_cost_micros
        pay = " plus ".join(x for x in (f"{usd(campaign.rate_per_1k_micros)} per 1,000 views" if campaign.rate_per_1k_micros is not None else "",
                                        f"{usd(campaign.flat_fee_micros)} per clip" if campaign.flat_fee_micros is not None else "") if x)
        lines += [
            f"Net for {o.clips_planned} clips: {usd(net['expected'])} expected, {usd(net['cautious'])} if we are cautious, {usd(net['hopeful'])} if it goes well.",
            f"Pay: {pay}. Costs: {usd(costs)}.",
            f"A typical clip gets about {views.expected:,.0f} counted views ({views.cautious:,.0f} to {views.hopeful:,.0f}), "
            + (f"from {o.views.clips} of our own clips." if o.views.median and o.views.clips else "a starting guess; we have no clips of our own to go by."),
            f"Chance of acceptance {accepted.expected:.0%} ({_seen(o.acceptance, 'submissions')}); chance of being paid {paid.expected:.0%} ({_seen(o.reliability, 'payouts')}).",
        ]
        unknown = [u for u in payout(campaign, 0).unknown_terms if u in ("minimum views", "budget left")]
        if unknown:
            lines.append(f"The campaign does not state its {' or its '.join(unknown)}, so the cautious figure may still be too high.")
    status: Status = ("blocked" if dead else "pay_unknown" if net is None else "not_worth_it" if net["expected"] <= 0
                      else "ready" if ok else "needs_action")
    return Ranked(rank=0, id=o.id, status=status, net_cautious_micros=net["cautious"] if net else None, net_expected_micros=net["expected"] if net else None,
                  net_hopeful_micros=net["hopeful"] if net else None, explanation=lines + reasons, next_steps=steps)


def _seen(r: TrackRecord, what: str) -> str:
    return f"{r.good} of {r.total} {what} so far" if r.total else f"no {what} yet"


def rank(items: Iterable[Opportunity], engine: RuleEngine, priors: Priors) -> list[Ranked]:
    """Best first within each group: ready, one step away, not worth it, pay unknown, blocked."""
    done = [assess(o, engine, priors) for o in items]
    if len({r.id for r in done}) != len(done):
        raise ValueError("opportunity ids repeat")
    done.sort(key=lambda r: (_ORDER[r.status], -(r.net_cautious_micros or 0), -(r.net_expected_micros or 0), r.id))
    return [r.model_copy(update={"rank": i}) for i, r in enumerate(done, 1)]


def markdown(ranked: list[Ranked]) -> str:
    titles = {"ready": "Ready to work on", "needs_action": "Worth it once these steps are done", "not_worth_it": "Expected to lose money",
              "pay_unknown": "Pay not known", "blocked": "Not possible"}
    out = ["# Opportunities", ""]
    if ranked and not any(r.status == "ready" for r in ranked):
        out += ["Nothing is ready yet. The quickest wins are under the steps below.", ""]
    for status, title in titles.items():
        group = [r for r in ranked if r.status == status]
        if group:
            out += [f"## {title}", ""]
        for r in group:
            out += [f"### {r.rank}. {' '.join(r.id.split())}", "", *(f"- {' '.join(x.split())}" for x in r.explanation)]
            out += ["", "Next steps:", *(f"{i}. {s.do}" for i, s in enumerate(r.next_steps, 1))] if r.next_steps else []
            out.append("")
    return "\n".join(out)

"""Clips handed in to campaigns, and whether the money side tells the same story.

People submit by hand; this records it. The states of money stay apart: a submission makes an *estimate*, acceptance
makes it *pending*, the payer naming an amount makes it *approved*, and only a payout statement makes it *received*.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from ..core.config import Config
from ..core.db import ConflictError, Store
from ..core.events import Events
from ..core.ids import content_hash
from ..core.models import Actor, Campaign, Clip, ClipState, LedgerEntry, LedgerKind, M, Submission
from ..distribution.publications import everything, get, stamp
from ..distribution.settings import marketplaces, settings
from ..finance import Ledger, LedgerError, payout, usd
from ..finance.ledger import STAGES
from .metrics import latest

Status = Literal["draft", "submitted", "accepted", "rejected", "paid", "withdrawn"]
_NEXT: dict[str, set[str]] = {"draft": {"submitted", "withdrawn"}, "submitted": {"accepted", "rejected", "withdrawn"},
                              "accepted": {"paid", "rejected", "withdrawn"}, "rejected": set(), "paid": set(), "withdrawn": set()}


class SubmissionError(ValueError):
    pass


class StoreLedger:
    """The ledger's storage on the shared database."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def append(self, entry: LedgerEntry) -> None:
        if not self.store.add_ledger(entry):
            raise LedgerError(f"entry '{entry.id}' already exists")

    def entries(self) -> list[LedgerEntry]:
        return self.store.ledger(limit=-1)


def ledger(store: Store) -> Ledger:
    return Ledger(StoreLedger(store))


def earning_id(sub: Submission) -> str:
    return f"earn-{sub.id}"


def open_submission(store: Store, cfg: Config, clip_id: str, platform: str, *, account: str = "") -> Submission:
    """Prepare one. The clip has to be posted, have a campaign, and earning has to be switched on."""
    if not cfg.operator.commercial_activation:
        raise SubmissionError("earning is not switched on (operator.commercial_activation); only the operator can do that")
    clip = store.get(Clip, clip_id)
    campaign = store.get(Campaign, clip.campaign_id) if clip and clip.campaign_id else None
    if clip is None or campaign is None:
        raise SubmissionError("this clip has no campaign on record")
    post = get(store, clip_id, platform, account)
    if post is None or post.state != "posted" or not post.url:
        raise SubmissionError(f"there is no post of this clip on {platform} yet; record the post first")
    others = [s for s in store.list(Submission, clip_id=clip_id, platform=platform) if s.campaign_id != campaign.id and s.status not in ("withdrawn", "rejected")]
    if others:
        raise SubmissionError(f"this post is already submitted to campaign {others[0].campaign_id}; one post goes to one campaign")
    sid = "sub-" + content_hash([clip_id, platform, account, campaign.id])[:16]
    return store.get(Submission, sid) or store.put(Submission(
        id=sid, clip_id=clip_id, platform=platform, campaign_id=campaign.id, post_url=post.url,
        details={"rate_per_1k_micros": campaign.rate_per_1k_micros, "flat_fee_micros": campaign.flat_fee_micros, "posted_at": post.posted_at.isoformat() if post.posted_at else None}))


def move(store: Store, cfg: Config, sub_id: str, status: Status, *, actor: Actor, note: str | None = None, at: datetime | None = None) -> tuple[Submission, list[str]]:
    """Record what happened, and move the expected money with it. Returns warnings too."""
    if actor.kind != "human":
        raise SubmissionError("a person does this at the marketplace and records it")
    warnings: list[str] = []
    with store.tx():
        sub = store.get(Submission, sub_id)
        if sub is None:
            raise SubmissionError(f"no submission {sub_id}")
        if sub.status == status:
            return sub, []
        if status not in _NEXT[sub.status]:
            raise ConflictError(f"a submission cannot go from {sub.status} to {status}")
        when, led = at or stamp(store.clock()), ledger(store)
        pos = led.position(earning_id(sub))
        if status == "submitted":
            campaign = store.get(Campaign, sub.campaign_id or "")
            sub.submitted_at = when
            sub.details = sub.details | {"rate_per_1k_micros": campaign.rate_per_1k_micros if campaign else None}   # the rate on the day it went in is the one that counts
            place = marketplaces(settings(cfg).platforms_dir).get(campaign.marketplace.casefold()) if campaign else None
            limit = place.submit_within_minutes.value if place and place.submit_within_minutes else None
            posted = datetime.fromisoformat(sub.details["posted_at"]) if sub.details.get("posted_at") else None
            if limit and posted and (late := (when - posted).total_seconds() / 60) > limit:
                warnings.append(f"Submitted {late:.0f} minutes after posting; {campaign.marketplace if campaign else 'the marketplace'} allows {limit}. Expect a rejection.")
            clip = store.get(Clip, sub.clip_id)
            if clip and clip.state is ClipState.PUBLISHED:
                store.set_clip_state(clip.id, ClipState.SUBMITTED)
        if status == "paid" and not (pos and pos.received_micros > 0):
            raise SubmissionError("no received money is on record for this submission; import the payout statement first")
        if status in ("rejected", "withdrawn") and pos and pos.open_micros:
            led.reject(earning_id(sub), at=when, memo=note)
        sub.status = status
        sub.details = sub.details | {"history": [*sub.details.get("history", []), {"status": status, "at": when.isoformat(), "by": actor.name, "note": note}]}
        store.put(sub)
        Events(store).emit("submission.moved", sub.clip_id, submission=sub.id, status=status, by=actor.name, warnings=warnings)
    if status in ("submitted", "accepted"):
        warnings += estimate(store, sub_id)[1]
    return sub, warnings


def estimate(store: Store, sub_id: str) -> tuple[int | None, list[str]]:
    """Bring the expected amount up to date from *qualified* views. Raw views never become money."""
    with store.tx():
        sub = store.get(Submission, sub_id)
        campaign = store.get(Campaign, sub.campaign_id or "") if sub else None
        if sub is None or campaign is None or sub.status not in ("submitted", "accepted"):
            return None, []
        seen = latest(store, sub.clip_id, sub.platform, "qualified_views")
        if seen is None:
            raw = latest(store, sub.clip_id, sub.platform, "views")
            return None, [f"No qualified views are known, so no amount is estimated.{f' The platform shows {raw.value:,.0f} plain views, which are not the same.' if raw else ''}"]
        if sub.details.get("rate_per_1k_micros") is None and campaign.flat_fee_micros is None:
            return None, ["The campaign's pay is not on record, so no amount is estimated."]
        led, eid = ledger(store), earning_id(sub)
        paid = sum(p.claimed_micros for p in led.positions() if p.campaign_id == campaign.id and p.earning_id != eid and p.stage is not LedgerKind.REJECTED)
        p = payout(campaign.model_copy(update={"rate_per_1k_micros": sub.details.get("rate_per_1k_micros")}), int(seen.value), participant_paid_micros=paid)
        pos = led.position(eid)
        if pos and (pos.stage not in STAGES or pos.stage is LedgerKind.APPROVED or pos.paid_in_micros):
            return pos.claimed_micros, []                # the payer has named an amount; our guess no longer matters
        kind = LedgerKind.PENDING if sub.status == "accepted" else LedgerKind.ESTIMATED
        led.claim(eid, p.net_micros, "campaign", kind=kind, clip_id=sub.clip_id, campaign_id=campaign.id, at=stamp(store.clock()), memo=f"{int(seen.value)} qualified views")
        return p.net_micros, [f"Held down by: {', '.join(p.limited_by)}."] if p.limited_by else []


def amount_named(store: Store, sub_id: str, amount_micros: int, *, actor: Actor, memo: str) -> None:
    """The payer's own page says what it will pay. Still not money in hand."""
    if actor.kind != "human":
        raise SubmissionError("a person reads this off the payer's page")
    sub = store.get(Submission, sub_id)
    if sub is None or sub.status != "accepted":
        raise SubmissionError("only an accepted submission has an approved amount")
    ledger(store).claim(earning_id(sub), amount_micros, "campaign", kind=LedgerKind.APPROVED, clip_id=sub.clip_id, campaign_id=sub.campaign_id, memo=memo)


class Mismatch(M):
    submission_id: str | None
    clip_id: str | None
    what: str


def cross_check(store: Store) -> list[Mismatch]:
    """Where submissions, posts and the ledger disagree. Payout statements are matched by ``finance.reconcile``."""
    led, out = ledger(store), []
    positions = {p.earning_id: p for p in led.positions()}
    posted = {(p.clip_id, p.platform) for p in everything(store) if p.state == "posted"}
    known: set[str] = set()

    def say(sub: Submission | None, what: str, clip: str | None = None) -> None:
        out.append(Mismatch(submission_id=sub.id if sub else None, clip_id=sub.clip_id if sub else clip, what=what))

    for sub in store.list(Submission, limit=1_000_000):
        eid = earning_id(sub)
        known.add(eid)
        pos = positions.get(eid)
        got, waiting = (pos.received_micros, pos.open_micros) if pos else (0, 0)
        if sub.status != "draft" and (sub.clip_id, sub.platform) not in posted:
            say(sub, "It is submitted and no post is on record.")
        if sub.status == "paid" and got <= 0:
            say(sub, "It says paid and no money was received (or it was taken back).")
        if got > 0 and sub.status != "paid":
            say(sub, f"{usd(got)} was received and the submission still says {sub.status}.")
        if sub.status in ("rejected", "withdrawn") and waiting:
            say(sub, f"It is {sub.status} and {usd(waiting)} is still expected.")
        if sub.status == "accepted" and pos is None:
            say(sub, "It is accepted and no amount is expected. Import qualified views.")
        if sub.status == "submitted" and pos and pos.stage in (LedgerKind.PENDING, LedgerKind.APPROVED):
            say(sub, f"The ledger says {pos.stage.value} and the submission still says submitted.")
    for eid, pos in positions.items():
        if pos.source == "campaign" and eid not in known:
            say(None, f"The earning {eid} belongs to no submission.", pos.clip_id)
    return out + [Mismatch(submission_id=None, clip_id=None, what=p) for p in led.verify()]


def money(store: Store, **where: Any) -> dict[str, int]:
    """Each dollar once, in the column where it is now."""
    return ledger(store).totals(**where).model_dump()

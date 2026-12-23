"""What a campaign should pay for a number of qualified views, in integer micro-USD.

Order: view pay + flat fee -> per-clip cap -> what is left for us in the campaign -> what is left in the
budget -> platform fee. A withdrawal fee belongs to a withdrawal, not to a clip, so it is applied to a batch.
"""
from __future__ import annotations

from collections.abc import Sequence

from pydantic import Field

from clipfactory.core.models import Campaign, M

from .money import fee_ceil


class PayoutError(ValueError):
    pass


class WithdrawalFee(M):
    flat_micros: int = Field(default=0, ge=0)
    bps: int = Field(default=0, ge=0, le=10_000)
    minimum_micros: int = Field(default=0, ge=0)         # smallest balance that can be withdrawn


class Payout(M):
    qualified_views: int
    before_limits_micros: int
    gross_micros: int                                    # after caps; this is what the budget loses
    platform_fee_micros: int
    net_micros: int
    limited_by: list[str] = Field(default_factory=list)
    unknown_terms: list[str] = Field(default_factory=list)


class Settlement(M):
    clips: list[Payout]
    gross_micros: int
    platform_fee_micros: int
    withdrawal_fee_micros: int
    net_micros: int                                      # what would reach the bank
    held_micros: int                                     # earned but under the withdrawal minimum
    unknown_terms: list[str]


def payout(campaign: Campaign, qualified_views: int, *, participant_paid_micros: int = 0) -> Payout:
    """Pay for one clip. ``participant_paid_micros`` is the gross this campaign already owes or paid us."""
    if qualified_views < 0 or participant_paid_micros < 0:
        raise PayoutError("views and earlier pay cannot be negative")
    if not 0 <= campaign.platform_fee_bps <= 10_000:
        raise PayoutError("the platform fee must be between 0 and 100%")
    if campaign.rate_per_1k_micros is None and campaign.flat_fee_micros is None:
        raise PayoutError(f"campaign '{campaign.id}' has no known pay, so nothing can be estimated")
    unknown = [name for name, value in (("minimum views", campaign.min_views), ("budget left", campaign.budget_remaining_micros),
                                        ("per-clip cap", campaign.max_payout_per_clip_micros),
                                        ("per-person cap", campaign.max_payout_per_participant_micros)) if value is None]
    limited: list[str] = []
    before = qualified_views * (campaign.rate_per_1k_micros or 0) // 1000 + (campaign.flat_fee_micros or 0)
    amount = before
    if qualified_views < (campaign.min_views or 0):      # read as a condition for any pay, flat fee included
        amount = 0
        limited.append("minimum views")
    room = [("per-clip cap", campaign.max_payout_per_clip_micros),
            ("per-person cap", None if campaign.max_payout_per_participant_micros is None
             else campaign.max_payout_per_participant_micros - participant_paid_micros),
            ("budget left", campaign.budget_remaining_micros)]
    for name, limit in room:
        if limit is not None and amount > max(0, limit):
            amount = max(0, limit)
            limited.append(name)
    fee = fee_ceil(amount, campaign.platform_fee_bps)
    return Payout(qualified_views=qualified_views, before_limits_micros=before, gross_micros=amount, platform_fee_micros=fee,
                  net_micros=amount - fee, limited_by=limited, unknown_terms=unknown)


def settle(campaign: Campaign, views_per_clip: Sequence[int], *, participant_paid_micros: int = 0,
           withdrawal: WithdrawalFee | None = None) -> Settlement:
    """Pay for several clips in order, each using up our cap and the budget, then one withdrawal."""
    left, paid, clips = campaign.model_copy(), participant_paid_micros, []
    for views in views_per_clip:
        p = payout(left, views, participant_paid_micros=paid)
        clips.append(p)
        paid += p.gross_micros
        if left.budget_remaining_micros is not None:
            left.budget_remaining_micros -= p.gross_micros
    balance = sum(p.net_micros for p in clips)
    fee, held = 0, 0
    if withdrawal:
        if balance < withdrawal.minimum_micros:
            held = balance
        else:
            fee = min(balance, withdrawal.flat_micros + fee_ceil(balance, withdrawal.bps))
    return Settlement(clips=clips, gross_micros=sum(p.gross_micros for p in clips), platform_fee_micros=sum(p.platform_fee_micros for p in clips),
                      withdrawal_fee_micros=fee, net_micros=balance - fee - held, held_micros=held,
                      unknown_terms=sorted({u for p in clips for u in p.unknown_terms}))

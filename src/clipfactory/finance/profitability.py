"""Runs the research assumptions and writes the result tables into the two money documents.

    python -m clipfactory.finance.profitability

Tables sit between ``<!-- table:name -->`` and ``<!-- /table -->``; everything else in the documents is written by
hand. Each cell is p10 / p50 / p90.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from . import model as m
from .assumptions import AssumptionError, Assumptions, Scenario, load

DOCS = ("docs/commercial/PROFITABILITY.md", "docs/ECONOMICS.md")
_BLOCK = re.compile(r"(<!-- table:([\w-]+) -->\n).*?(<!-- /table -->)", re.S)


def money(s: m.Spread, cents: bool = False) -> str:
    def one(v: int) -> str:
        x = f"{abs(v) / 1e6:,.2f}" if cents else f"{round(abs(v) / 1e6):,}"
        return ("-$" if v < 0 and x.strip("0.,") else "$") + x
    return " / ".join(one(v) for v in (s.p10, s.p50, s.p90))


def number(s: m.Spread) -> str:
    def one(v: int) -> str:
        return f"{v / 1e6:.1f}M" if v >= 1e6 else f"{v / 1000:,.0f}K" if v >= 10_000 else f"{v:,}"
    return " / ".join(one(v) for v in (s.p10, s.p50, s.p90))


def ratio(s: m.RatioSpread) -> str:
    return f"{s.p10:.1f} / {s.p50:.1f} / {s.p90:.1f}"


def day(s: m.DaySpread) -> str:
    return " / ".join("never" if v is None else str(v) for v in (s.p10, s.p50, s.p90)) + f" ({s.probability:.0%})"


def table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(r) + " |" for r in rows)]) + "\n"


class Tables:
    def __init__(self, a: Assumptions, tornado_trials: int = 600):
        self.a, self.tornado_trials = a, tornado_trials
        self.case = {s.id: s for s in [*a.scenarios, *a.strategies]}
        self._runs: dict[tuple[str, int], m.VolumeResult] = {}

    def run(self, sid: str, clips: int | None = None) -> m.VolumeResult:
        s = self.case[sid]
        key = (sid, s.reference_clips_per_day if clips is None else clips)
        if key not in self._runs:
            self._runs[key] = m.by_volume(self.a, s, key[1])
        return self._runs[key]

    @property
    def over_time(self) -> list[Scenario]:
        return [s for s in self.a.strategies if s.over_time]

    def render(self, name: str) -> str:
        made: Callable[[], str] | None = getattr(self, "t_" + name.replace("-", "_"), None)
        if made is None:
            raise AssumptionError(f"no table called '{name}'")
        return made()

    # ------------------------------------------------ tables
    def t_stamp(self) -> str:
        return (f"Inputs `{self.a.fingerprint[:12]}`, seed {self.a.seed}, {self.a.trials:,} trials, {self.a.horizon_days} days. "
                "Cells are p10 / p50 / p90.\n")

    def t_headline(self) -> str:
        days = self.a.checkpoints_days
        rows = []
        for s in self.over_time:
            r = self.run(s.id)
            at = {c.day: c for c in r.checkpoints}
            rows.append([s.label, str(s.reference_clips_per_day) if s.reference_clips_per_day else "clients only",
                         *(money(at[d].received_micros) for d in days), money(r.unit.revenue_per_human_hour_micros, True)])
        return table(["Stream", "Clips/day", *(f"Received by day {d}" for d in days), "Received per human hour, day 180"], rows)

    def t_views(self) -> str:
        rows = []
        for s in self.a.strategies:
            if any(self.a.streams[x].uses_clips and self.a.streams[x].kind == "per_view" for x in s.streams) and s.id not in ("A", "F"):
                got = [m.by_monthly_views(self.a, s, v).earned_micros for v in self.a.monthly_views_grid]
                rows.append([s.label, *(money(g) for g in got)])
        return table(["Earned in a month with", *(f"{v:,} views" for v in self.a.monthly_views_grid)], rows)

    def t_scenarios(self) -> str:
        rows = []
        for s in self.a.scenarios:
            r = self.run(s.id)
            at = {c.day: c for c in r.checkpoints}
            rows.append([s.label, number(at[30].views), *(money(at[d].received_micros) for d in self.a.checkpoints_days),
                         money(at[180].net_cash_micros), money(at[180].net_after_time_micros), s.likelihood or "Unknown."])
        return table(["Scenario", "Views, month 1", *(f"Received by day {d}" for d in self.a.checkpoints_days), "Net cash, day 180",
                      "Net after time, day 180", "How likely"], rows)

    def t_volume(self) -> str:
        rows = []
        for c in self.a.clips_per_day_grid:
            r = self.run("B", c)
            rows.append([str(c), number(r.late_monthly_views), money(r.late_monthly_received_micros), money(r.unit.revenue_per_clip_micros, True),
                         ratio(r.operator_hours_per_day), money(r.unit.revenue_per_human_hour_micros, True), money(r.late_monthly_net_after_time_micros),
                         f"{r.probability_over_operator_hours:.0%}"])
        return table(["Clips/day", "Views a month, late", "Received a month, late", "Received per clip, day 180", "Human hours a day",
                      "Received per human hour", "Net a month after time, late", f"Chance of needing over {self.a.operator_hours_per_day:g} h a day"], rows)

    def _path(self, sid: str) -> str:
        r = self.run(sid)
        return table(["By day", "Views", "Gross earned", "Received", "Cash costs", "Net cash", "Net after time", "Generic tax set-aside"],
                     [[str(c.day), number(c.views), money(c.earned_micros), money(c.received_micros), money(c.cash_cost_micros), money(c.net_cash_micros),
                       money(c.net_after_time_micros), money(c.tax_set_aside_micros)] for c in r.checkpoints])

    def t_path_b(self) -> str:
        return self._path("B")

    def t_path_d(self) -> str:
        return self._path("D")

    def t_timing(self) -> str:
        rows = []
        for s in self.over_time:
            r = self.run(s.id)
            rows.append([s.label, day(r.first_payout_day), day(r.break_even_day_cash), day(r.break_even_day_with_time), f"{r.probability_positive_net_after_time:.0%}"])
        return table(["Stream", "First money received, day", "Cash break-even, day", "Break-even with time counted, day",
                      f"Ahead after time at day {self.a.horizon_days}"], rows)

    def t_unit(self) -> str:
        rows = []
        for s in self.over_time:
            u = self.run(s.id).unit
            by_views = any(self.a.streams[x].kind == "per_view" for x in s.streams)
            rows.append([s.label, money(u.revenue_per_clip_micros, True), money(u.revenue_per_1k_posted_views_micros, True) if by_views else "n/a",
                         money(u.revenue_per_1k_paid_views_micros, True) if by_views else "n/a", money(u.revenue_per_gpu_hour_micros, True),
                         money(u.revenue_per_human_hour_micros, True), money(u.cash_cost_per_clip_micros, True), money(u.cost_per_clip_micros, True)])
        return table(["Stream, day 1 to 180", "Received per clip", "Per 1,000 posted views", "Per 1,000 qualified views", "Per GPU hour", "Per human hour",
                      "Cash cost per clip", "Full cost per clip"], rows)

    def t_clients(self) -> str:
        return table(["Clients", "Gross a month", "Hours a month", "Gross per hour", "Net cash a month", "Net after time a month",
                      f"Chance of needing over {self.a.operator_hours_per_day * m.MONTH:g} h"],
                     [[str(c.clients), money(c.gross_micros), ratio(c.hours), money(c.gross_per_hour_micros, True), money(c.net_cash_micros),
                       money(c.net_after_time_micros), f"{c.probability_over_operator_hours:.0%}"]
                      for c in m.client_table(self.a, self.case["D"], self.a.client_grid)])

    def t_minutes(self) -> str:
        rows, path = [], "streams.D.service.minutes_per_clip"
        for minutes in (5, 10, 15, 25, 45):
            s = self.case["D"].model_copy(update={"fixed": {path: float(minutes)}})
            three, five = m.client_table(self.a, s, [3, 5])
            rows.append([str(minutes), money(three.gross_per_hour_micros, True), f"{three.probability_over_operator_hours:.0%}", money(five.gross_per_hour_micros, True),
                         money(five.net_after_time_micros)])
        return table(["Minutes per delivered clip", "Gross per hour, 3 clients", f"Chance 3 clients need over {self.a.operator_hours_per_day * m.MONTH:g} h",
                      "Gross per hour, 5 clients", "Net after time a month, 5 clients"], rows)

    def _tornado(self, sid: str, top: int = 8, with_time: bool = False) -> str:
        net = "Net after time" if with_time else "Net cash"
        return table(["Rank", "Assumption", "p10 to p90 of the input", f"{net} at its low end", f"{net} at its high end"],
                     [[str(t.rank), f"`{t.assumption}`", m._bounds(t), money(t.net_at_low_micros), money(t.net_at_high_micros)]
                      for t in m.tornado(self.a, self.case[sid], 180, trials=self.tornado_trials, top=top, with_time=with_time)])

    def t_tornado_b(self) -> str:
        return self._tornado("B")

    def t_tornado_b_time(self) -> str:
        return self._tornado("B", 4, with_time=True)

    def t_tornado_d(self) -> str:
        return self._tornado("D", 5)

    def t_economics(self) -> str:
        runs = [self.run(x) for x in ("B", "D", "F")]
        rows = [[label, *(money(getattr(r.unit, f"{key}_micros"), True) for r in runs)] for label, key in (
            ("Received per clip", "revenue_per_clip"), ("Cash cost per clip", "cash_cost_per_clip"), ("Full cost per clip, time included", "cost_per_clip"),
            ("Received per 1,000 qualified views", "revenue_per_1k_paid_views"), ("Received per GPU hour", "revenue_per_gpu_hour"),
            ("Received per human hour", "revenue_per_human_hour"))]
        rows[3][2] = "n/a"
        rows += [["Received by day 180", *(money(r.checkpoints[self.a.checkpoints_days.index(180)].received_micros) for r in runs)],
                 ["First money, day", *(day(r.first_payout_day) for r in runs)], ["Cash break-even, day", *(day(r.break_even_day_cash) for r in runs)]]
        return table(["Day 1 to 180", "Campaigns, 10 clips a day", "Retainer service", "Original Shorts, 1 a day"], rows)

    def t_break_even(self) -> str:
        """Average views per post at which half of the trials cover their costs, for a month of paid campaigns."""
        case, rows = self.case["B"], []
        for clips in (5, 10):
            s = case.model_copy(update={"reference_clips_per_day": clips})
            kept = 1.0
            for r in self.a.clip_leakage.values():
                kept *= r.mode
            posts = clips * m.MONTH * kept * self.a.views.posts_per_clip
            found: dict[bool, str] = {}
            for with_time in (False, True):
                found[with_time] = "not reached"
                for step in range(120):
                    views = round(10_000 * 1.08 ** step)
                    v = m.by_monthly_views(self.a, s, views)
                    if (v.net_after_time_micros if with_time else v.net_cash_micros).p50 >= 0:
                        found[with_time] = f"{round(views / posts, -1):,.0f} ({views / 1e6:.2f}M a month)"
                        break
            rows.append([str(clips), found[False], found[True]])
        return table(["Clips/day", "Views per post to cover cash costs", "Views per post to cover time as well"], rows)

    def t_checks(self) -> str:
        a, b, rows = self.a, self.case["B"], []
        plain = {f"clip_leakage.{k}": 1.0 for k in a.clip_leakage}
        one = b.model_copy(update=dict(id="check", posts_per_clip=1, reference_clips_per_day=1, fixed=plain))
        v = m.spread(m.simulate(a, one, 1, horizon=30).views.sum(axis=1))
        rows.append(["Views in month one, one post a day on one platform", "p50 21,800 and p90 564,000 (CLIPPING_INDUSTRY S36)", number(v)])
        doc = {"streams.B.amount_micros": 1.25e6, "streams.B.min_views_per_clip": 1600, "streams.B.cap_per_clip_micros": 1e12,
               "streams.B.cap_per_month_micros": 1e12, "views.sigma_log": 1.5}
        for label, per_post, says, terms in (
                ("Bank per 1,000 posted views, new account, 1,385 views a post", 1385, "$0.20 (worked example)", (0.75, 0.60, 0.85, 0.92)),
                ("Bank per 1,000 posted views, established, 8,600 views a post", 8600, "$0.57 (worked example)", (0.86, 0.72, 0.95, 0.97))):
            keys = ("acceptance", "within_budget_share", "qualified_view_share", "reliability")
            s = one.model_copy(update=dict(reference_clips_per_day=3, fixed=plain | doc | {f"streams.B.{k}": x for k, x in zip(keys, terms, strict=True)}))
            rows.append([label, says, money(m.by_monthly_views(a, s, per_post * 90).earned_per_1k_views_micros, True)])
        wwe = {"streams.B.amount_micros": 1e6, "streams.B.min_views_per_clip": 0.0, "streams.B.acceptance": 0.86, "streams.B.within_budget_share": 1.0,
               "streams.B.qualified_view_share": 1.0, "streams.B.reliability": 1.0}
        s = one.model_copy(update=dict(reference_clips_per_day=3, fixed=plain | wwe))
        got = m.by_monthly_views(a, s, 1385 * 90).earned_micros
        rows.append(["Paid per submission, $1.00 campaign with no minimum and money left", "$1.37 (WWE on promote.fun, PAYOUT_MECHANICS S1)",
                     money(m.Spread(**{k: round(x / 90 / 0.9) for k, x in got.model_dump().items()}), True)])
        s = one.model_copy(update=dict(reference_clips_per_day=3, fixed=plain | {"streams.B.acceptance": 1.0, "streams.B.reliability": 1.0, "streams.B.cap_per_month_micros": 1e12}))
        got = m.by_monthly_views(a, s, 9750 * 90).earned_micros
        gross = m.Spread(**{k: round(x / 90 / 0.9) for k, x in got.model_dump().items()})
        rows.append(["Campaign spend per approved clip at 9,750 views", "$5.41 (Content Rewards, CLIPPING_INDUSTRY S32)", money(gross, True)])
        return table(["Check", "Evidence", "Model, p10 / p50 / p90"], rows)


def fill(text: str, tables: Tables) -> str:
    return _BLOCK.sub(lambda x: x[1] + tables.render(x[2]) + x[3], text)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="clipfactory.finance.profitability", description=(__doc__ or "").splitlines()[0])
    p.add_argument("--assumptions", default="data/financial_assumptions.json")
    p.add_argument("--docs", nargs="*", default=list(DOCS))
    p.add_argument("--out", default="build/finance", help="where the same results go as JSON")
    args = p.parse_args(argv)
    try:
        t = Tables(load(args.assumptions))
        for name in args.docs:
            path = Path(name)
            path.write_text(fill(path.read_text(encoding="utf-8"), t), encoding="utf-8")
            print(f"updated {path}")
    except (AssumptionError, OSError) as e:
        print(e, file=sys.stderr)
        return 2
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "profitability.json").write_text(json.dumps([r.model_dump(mode="json") for r in t._runs.values()], indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

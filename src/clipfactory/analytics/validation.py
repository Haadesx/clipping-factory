"""The tests before any money, as sheets a person fills in and one command that reads them.

    python -m clipfactory.analytics.validation sheets  DIR              empty sheets with headings
    python -m clipfactory.analytics.validation pack    clips.csv DIR    numbered copies for blind rating
    python -m clipfactory.analytics.validation result  DIR              what the sheets say, and the stop rules

The questions, bars and dates are those of docs/commercial/CRITIC_REVIEW.md, sections 8 and 11. They are constants on
purpose: they were fixed before the results and are not settings.
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import shutil
import statistics
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal

import numpy as np

from .stats import median_until, wilson

CLIPS, PASS_AS_IS, STOP_AS_IS = 100, 73, 62
BASELINE = 30                                            # clips for comparison beside them; the plan of day 5 to 9
MINUTES_MEDIAN, MINUTES_P90, MINUTES_STOP = 10.0, 20.0, 15.0
USD_PER_SUBMISSION, DAYS_TO_80, BUYERS = 5.0, 7.0, 20
USD_PER_CLIP, USD_PER_MONTH = 15.0, 300.0
MIN_CAMPAIGNS = 10                                       # house rule: fewer open campaigns with figures settle nothing
MIN_VIDEOS = 8                                           # house rule: videos kept aside for E3
DEADLINES = {"E1": date(2027, 1, 22), "E2": date(2027, 1, 22), "E3": date(2027, 1, 22), "E4": date(2027, 1, 29), "E5": date(2027, 1, 29), "E6": date(2027, 1, 29),
             "E7": date(2027, 2, 5)}
RATINGS = ("as_is", "light_fix", "no")

SHEETS: dict[str, tuple[str, ...]] = {
    "e1_ratings.csv": ("clip_no", "rater", "rating", "reason", "date"),
    "e2_minutes.csv": ("clip_id", "task", "minutes", "date"),
    "e3_human_picks.csv": ("video_id", "start_s", "end_s", "person"),
    "e3_selections.csv": ("video_id", "method", "rank", "start_s", "end_s"),
    "e4_campaigns.csv": ("logged_on", "campaign_url", "marketplace", "screened", "launched_on", "budget_usd", "left_usd", "clippers", "submitted", "approved", "paid_usd"),
    "e6_buyers.csv": ("seen_on", "url", "buyer", "vertical", "price_usd", "per", "human_selection"),
    "e7_rules.csv": ("checked_on", "url", "changed", "exception_for_licensed_clips", "exact_words"),
}
TASKS = ("watch", "rights", "context", "disclosure", "fix", "other")


@dataclass(frozen=True)
class Finding:
    test: str
    state: Literal["passed", "stop", "one_fix", "not_passed", "not_enough", "no_change", "changed"]
    message: str
    numbers: dict[str, float | int | None] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class SheetError(ValueError):
    pass


# ---------------------------------------------------------------- sheets
def write_sheets(folder: str | Path) -> list[Path]:
    """Never overwrites a sheet that exists; someone may have filled it in."""
    root, out = Path(folder), []
    root.mkdir(parents=True, exist_ok=True)
    for name, head in SHEETS.items():
        if not (root / name).exists():
            with open(root / name, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(head)
            out.append(root / name)
    return out


def read_sheet(folder: str | Path, name: str) -> list[dict[str, str]]:
    path = Path(folder) / name
    if not path.is_file():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if lost := set(SHEETS[name]) - set(reader.fieldnames or []):
            raise SheetError(f"{name} has lost the column {', '.join(sorted(lost))}")
        return [{"_row": f"{name} row {n}", **{k: (v or "").strip() for k, v in r.items() if k}} for n, r in enumerate(reader, start=2) if any((v or "").strip() for v in r.values() if isinstance(v, str))]


def _number(row: Mapping[str, str], column: str, *, need: bool = True) -> float | None:
    text = row[column].replace(",", "").removeprefix("$")
    if not text and not need:
        return None
    try:
        v = float(text)
    except ValueError:
        raise SheetError(f"{row['_row']}: '{row[column]}' in {column} is not a number") from None
    if not 0 <= v < 1e12:
        raise SheetError(f"{row['_row']}: {column} cannot be {v}")
    return v


def _day(row: Mapping[str, str], column: str) -> date:
    try:
        return date.fromisoformat(row[column])
    except ValueError:
        raise SheetError(f"{row['_row']}: write {column} as 2026-12-30") from None


def _choice(row: Mapping[str, str], column: str, options: Sequence[str]) -> str:
    if row[column].lower() not in options:
        raise SheetError(f"{row['_row']}: {column} must be {', '.join(options)}")
    return row[column].lower()


# ---------------------------------------------------------------- the blind pack
@dataclass(frozen=True)
class Item:
    clip_id: str
    path: Path
    method: str                                          # "engine", or a baseline such as "random"
    source: str


def make_pack(items: Sequence[Item], folder: str | Path, *, seed: int) -> Path:
    """Copies named 001.mp4, 002.mp4 ... in a random order. ``key.json`` says which is which and goes to neither rater."""
    if len({i.clip_id for i in items}) != len(items):
        raise SheetError("a clip is in the list twice")
    if len({i.method for i in items}) < 2 or not any(i.method == "engine" for i in items):
        raise SheetError("mix the engine's clips with clips from random windows, or the raters know what they are looking at")
    root = Path(folder)
    clips = root / "clips"
    if clips.exists():
        raise SheetError(f"{clips} exists; a pack is made once, so that nobody can deal again")
    order = list(items)
    random.Random(seed).shuffle(order)
    clips.mkdir(parents=True)
    key, seen = {}, {}
    for n, item in enumerate(order, start=1):
        no, digest = f"{n:03d}", hashlib.sha256(item.path.read_bytes()).hexdigest()
        if digest in seen:
            raise SheetError(f"{item.clip_id} and {seen[digest]} are the same video")
        seen[digest] = item.clip_id
        shutil.copyfile(item.path, clips / f"{no}.mp4")
        key[no] = {"clip_id": item.clip_id, "method": item.method, "source": item.source, "sha256": digest}
    (root / "key.json").write_text(json.dumps({"seed": seed, "clips": key}, indent=1) + "\n", encoding="utf-8")
    with open(root / "rating_sheet.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(SHEETS["e1_ratings.csv"])
        w.writerows([no, "", "", "", ""] for no in key)
    return root


# ---------------------------------------------------------------- E1 to E7
def e1(ratings: Iterable[Mapping[str, str]], key: Mapping[str, Mapping[str, str]]) -> Finding:
    """A clip is good as it is only when both raters say so."""
    votes: dict[str, dict[str, str]] = defaultdict(dict)
    for r in ratings:
        if not r["rating"]:
            continue
        no, rater = r["clip_no"].zfill(3), r["rater"].casefold()
        if no not in key:
            raise SheetError(f"{r['_row']}: there is no clip {r['clip_no']} in the pack")
        if not rater or rater in votes[no]:
            raise SheetError(f"{r['_row']}: every rating needs a rater, and each rater rates a clip once")
        votes[no][rater] = _choice(r, "rating", RATINGS)
    raters = sorted({x for v in votes.values() for x in v})
    both = {no: v for no, v in votes.items() if len(v) == 2}
    mine = [v for no, v in both.items() if key[no]["method"] == "engine"]
    if len(raters) != 2 or len(mine) < CLIPS:
        return Finding("E1", "not_enough", f"{len(mine)} engine clips have two ratings; {CLIPS} are needed, from the same two people ({len(raters)} so far).")
    good = sum(all(x == "as_is" for x in v.values()) for v in mine)
    low, high = wilson(good, len(mine))
    others: dict[str, list[bool]] = defaultdict(list)
    for no, v in both.items():
        if key[no]["method"] != "engine":
            others[key[no]["method"]].append(all(x == "as_is" for x in v.values()))
    agree = sum(len(set(v.values())) == 1 for v in mine) / len(mine)
    share = 100 * good / len(mine)
    numbers = {"clips": len(mine), "as_is": good, "percent": round(share, 1), "low": round(100 * low, 1), "high": round(100 * high, 1), "raters_agree_percent": round(100 * agree)}
    notes = [f"Clips from '{k}' for comparison: {sum(v)} of {len(v)} good as they are." for k, v in sorted(others.items())]
    notes.append(f"They come from {len({key[no]['source'] for no in both if key[no]['method'] == 'engine'})} recordings. Clips of one recording resemble each other, so the true range is wider.")
    text = f"{good} of {len(mine)} clips are good as they are ({share:.0f}%, plausibly {100 * low:.0f}% to {100 * high:.0f}%)."
    if share >= PASS_AS_IS:
        return Finding("E1", "passed", text + f" The bar is {PASS_AS_IS}%.", numbers, notes)
    if share < STOP_AS_IS:
        return Finding("E1", "stop", text + f" Under {STOP_AS_IS}%: stop work on the engine for good and use a subscription.", numbers, notes)
    return Finding("E1", "one_fix", text + f" Between {STOP_AS_IS}% and {PASS_AS_IS}%: one fix inside the 40-hour cap, one retest on new footage, then under {PASS_AS_IS}% is a stop.", numbers, notes)


def e2(rows: Iterable[Mapping[str, str]]) -> Finding:
    by: dict[str, float] = defaultdict(float)
    tasks: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        minutes = _number(r, "minutes")
        assert minutes is not None
        by[r["clip_id"]] += minutes
        tasks[r["clip_id"]].add(_choice(r, "task", TASKS))
    if len(by) < CLIPS:
        return Finding("E2", "not_enough", f"{len(by)} clips were timed; {CLIPS} are needed.")
    times = sorted(by.values())
    median, p90 = statistics.median(times), float(np.quantile(times, 0.9))
    numbers = {"clips": len(times), "median": round(median, 1), "p90": round(p90, 1)}
    hole = sum(not {"watch", "rights", "context", "disclosure"} <= t for t in tasks.values())
    notes = [f"{hole} clips have no time for one of watch, rights, context or disclosure. Their minutes are too low."] if hole else []
    text = f"Half the clips took {median:.1f} human minutes or less; nine in ten took {p90:.1f} or less."
    if median > MINUTES_STOP:
        return Finding("E2", "stop", text + f" Over {MINUTES_STOP:g} in the middle: stop work on the engine.", numbers, notes)
    if median <= MINUTES_MEDIAN and p90 <= MINUTES_P90:
        return Finding("E2", "not_passed" if hole else "passed", text + (" The sheet has gaps, so this does not count yet." if hole else ""), numbers, notes)
    return Finding("E2", "not_passed", text + f" The bar is {MINUTES_MEDIAN:g} and {MINUTES_P90:g}.", numbers, notes)


def _hits(chosen: tuple[float, float], picks: Sequence[tuple[float, float]]) -> bool:
    """House rule: a hit covers at least half of the shorter of the two stretches."""
    a, b = chosen
    return any(min(b, d) - max(a, c) >= 0.5 * min(b - a, d - c) for c, d in picks)


def e3(selections: Iterable[Mapping[str, str]], picks: Iterable[Mapping[str, str]], *, top: int = 5, seed: int = 0) -> Finding:
    """Precision at 5 against people's picks, per video; the video is what gets resampled, not the clip."""
    human: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for r in picks:
        human[r["video_id"]].append(_stretch(r))
    chosen: dict[str, dict[str, list[tuple[int, tuple[float, float]]]]] = defaultdict(lambda: defaultdict(list))
    for r in selections:
        chosen[r["method"].lower()][r["video_id"]].append((int(_number(r, "rank") or 0), _stretch(r)))
    base = sorted(m for m in chosen if m != "engine")
    videos = sorted(v for v in human if all(v in chosen[m] for m in ("engine", *base)))
    if "engine" not in chosen or not base or len(videos) < MIN_VIDEOS:
        return Finding("E3", "not_enough", f"{len(videos)} videos have picks by a person, the engine and every baseline; {MIN_VIDEOS} are needed.")
    score = {m: np.array([sum(_hits(s, human[v]) for _, s in sorted(chosen[m][v])[:top]) / top for v in videos]) for m in ("engine", *base)}
    best = max(base, key=lambda m: score[m].mean())
    gain = score["engine"] - score[best]
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, len(videos), (10_000, len(videos)))
    low, high = np.quantile(gain[draws].mean(1), [0.025, 0.975])
    ours, theirs = float(score["engine"].mean()), float(score[best].mean())
    numbers = {"videos": len(videos), "engine": round(ours, 3), "best_baseline": round(theirs, 3), "gain_low": round(float(low), 3), "gain_high": round(float(high), 3)}
    text = f"Of the engine's top {top}, {ours:.0%} were moments people also picked; for '{best}' it was {theirs:.0%}. The gain lies between {low:+.0%} and {high:+.0%}."
    if low <= 0:
        return Finding("E3", "stop", text + " That may be chance: drop every claim about picking moments.", numbers)
    if ours >= 2 * theirs:
        return Finding("E3", "passed", text, numbers)
    return Finding("E3", "not_passed", text + " Better than the baseline, but not twice as good.", numbers)


def _stretch(r: Mapping[str, str]) -> tuple[float, float]:
    a, b = _number(r, "start_s"), _number(r, "end_s")
    assert a is not None and b is not None
    if b <= a:
        raise SheetError(f"{r['_row']}: end_s must come after start_s")
    return a, b


def _campaigns(rows: Iterable[Mapping[str, str]]) -> dict[str, list[Mapping[str, str]]]:
    by: dict[str, list[Mapping[str, str]]] = defaultdict(list)
    for r in rows:
        by[r["campaign_url"].split("?")[0].rstrip("/").lower()].append(r)
    return {k: sorted(v, key=lambda r: _day(r, "logged_on")) for k, v in by.items() if k}


def e4(rows: Iterable[Mapping[str, str]]) -> Finding:
    """Paid per submission, on campaigns that let anybody in. The newest line about each campaign counts."""
    values, ended, unknown = [], [], 0
    for log in _campaigns(rows).values():
        last = log[-1]
        screened = _choice(last, "screened", ("yes", "no", "unknown"))
        unknown += screened == "unknown"
        paid, n = _number(last, "paid_usd", need=False), _number(last, "submitted", need=False)
        if screened == "no" and paid is not None and n:
            values.append(paid / n)
            if (b := _number(last, "budget_usd", need=False)) and (left := _number(last, "left_usd", need=False)) is not None and left <= 0.2 * b:
                ended.append(paid / n)
    if len(values) < MIN_CAMPAIGNS:
        return Finding("E4", "not_enough", f"{len(values)} campaigns that anyone can enter show submissions and money paid; {MIN_CAMPAIGNS} are needed.", {"campaigns": len(values)})
    median = statistics.median(values)
    numbers = {"campaigns": len(values), "median_usd": round(median, 2), "mostly_spent": len(ended), "median_usd_mostly_spent": round(statistics.median(ended), 2) if ended else None}
    notes = ["Campaigns that are still running have not paid for everything yet, so their figure is low. Compare the mostly spent ones."]
    if unknown:
        notes.append(f"{unknown} campaigns do not say whether they screen pages. They are left out.")
    text = f"In the middle, an open campaign paid ${median:.2f} per submission (from {min(values):.2f} to {max(values):.2f})."
    ok = median >= USD_PER_SUBMISSION
    return Finding("E4", "passed" if ok else "stop", text + ("" if ok else f" Under ${USD_PER_SUBMISSION:g}: paid campaigns are closed for 2027."), numbers, notes)


def e5(rows: Iterable[Mapping[str, str]]) -> Finding:
    """Days from launch until 80% of the budget is gone. Campaigns that did not get there while watched still count."""
    times: list[tuple[float, bool]] = []
    for log in _campaigns(rows).values():
        if not log[-1]["launched_on"]:
            continue
        start, spent = _day(log[-1], "launched_on"), None
        read = []
        for r in log:
            budget, left = _number(r, "budget_usd", need=False), _number(r, "left_usd", need=False)
            if budget and left is not None:
                day = (_day(r, "logged_on") - start).days
                if day < 0:
                    raise SheetError(f"{r['_row']}: read before the campaign was launched")
                read.append(day)
                if spent is None and left <= 0.2 * budget:
                    spent = day
        if read:
            times.append((spent, True) if spent is not None else (read[-1], False))
    if len(times) < MIN_CAMPAIGNS:
        return Finding("E5", "not_enough", f"{len(times)} campaigns have a launch date and a budget reading; {MIN_CAMPAIGNS} are needed.", {"campaigns": len(times)})
    median = median_until(times)
    numbers = {"campaigns": len(times), "reached_80_percent": sum(ok for _, ok in times), "median_days": median}
    notes = ["The day is the day somebody looked, so the true day is up to four days earlier."]
    if median is None:
        longest = max(t for t, _ in times)
        ok = longest >= DAYS_TO_80
        return Finding("E5", "passed" if ok else "not_enough", f"Fewer than half of the campaigns spent 80% while we watched (up to {longest:.0f} days).", numbers, notes)
    ok = median >= DAYS_TO_80
    return Finding("E5", "passed" if ok else "stop", f"Half of the campaigns had spent 80% after {median:.0f} days." + ("" if ok else " Only people who watch all day get in: paid campaigns are closed for 2027."), numbers, notes)


def e6(rows: Iterable[Mapping[str, str]]) -> Finding:
    good, everyone, by_hand = set(), set(), set()
    for r in rows:
        buyer = " ".join(r["buyer"].casefold().split())
        if not buyer:
            raise SheetError(f"{r['_row']}: every line needs a buyer")
        everyone.add(buyer)
        price, per = _number(r, "price_usd", need=False), _choice(r, "per", ("clip", "month", "other"))
        if price is not None and ((per == "clip" and price >= USD_PER_CLIP) or (per == "month" and price >= USD_PER_MONTH)):
            good.add(buyer)
            if _choice(r, "human_selection", ("yes", "no", "unknown")) == "yes":
                by_hand.add(buyer)
    if not everyone:
        return Finding("E6", "not_enough", "Nobody has logged a job post yet.", {"buyers": 0})
    numbers = {"buyers": len(everyone), "pay_enough": len(good), "want_a_person_to_choose": len(by_hand)}
    text = f"{len(good)} different buyers pay ${USD_PER_CLIP:g} a clip or ${USD_PER_MONTH:g} a month, of {len(everyone)} seen."
    ok = len(good) >= BUYERS
    return Finding("E6", "passed" if ok else "stop", text + ("" if ok else f" Fewer than {BUYERS}: the clipping service is closed and nobody is contacted."), numbers)


def e7(rows: Iterable[Mapping[str, str]]) -> Finding:
    rows = list(rows)
    if not rows:
        return Finding("E7", "not_enough", "The rule pages have not been read again yet.")
    news = [r for r in rows if _choice(r, "exception_for_licensed_clips", ("yes", "no")) == "yes"]
    if any(not r["exact_words"] for r in news):
        raise SheetError("an exception needs the exact words of the page")
    if news:
        return Finding("E7", "changed", f"{len(news)} page(s) now make an exception for licensed clips. Start a fresh review of plan A.")
    n = sum(_choice(r, "changed", ("yes", "no")) == "yes" for r in rows)
    return Finding("E7", "no_change", f"No exception for licensed clips on {len(rows)} pages ({n} changed otherwise). The verdict stands.")


def evaluate(folder: str | Path) -> list[Finding]:
    root = Path(folder)
    key = json.loads((root / "key.json").read_text(encoding="utf-8"))["clips"] if (root / "key.json").is_file() else {}
    sheet = {n: read_sheet(root, n) for n in SHEETS}
    return [e1(sheet["e1_ratings.csv"], key), e2(sheet["e2_minutes.csv"]), e3(sheet["e3_selections.csv"], sheet["e3_human_picks.csv"]), e4(sheet["e4_campaigns.csv"]),
            e5(sheet["e4_campaigns.csv"]), e6(sheet["e6_buyers.csv"]), e7(sheet["e7_rules.csv"])]


# ---------------------------------------------------------------- the locked pilot
PILOT_SUBMISSIONS, PILOT_DAYS = 60, 30
PILOT_USD_PER_SUBMISSION, PILOT_USD_PER_HOUR = 5.0, 20.0


def pilot_locks(findings: Iterable[Finding], *, commercial_activation: bool, today: date) -> list[str]:
    """Why the paid pilot may not start. Empty only when a person switched earning on and every test passed in time."""
    by, locks = {f.test: f for f in findings}, []
    if not commercial_activation:
        locks.append("operator.commercial_activation is false. Only the operator can change that.")
    for t in ("E1", "E2", "E4", "E5"):
        f = by.get(t)
        if f is None or f.state != "passed":
            locks.append(f"{t} has not passed: {f.message if f else 'no result'}")
            if (f is None or f.state == "not_enough") and today > DEADLINES[t]:
                locks.append(f"{t} was due on {DEADLINES[t]}. A test that never finished counts as not passed.")
    return locks


def pilot_verdict(*, submissions: int, days: int, received_usd: float, human_hours: float, incidents: Sequence[str] = ()) -> tuple[bool, str]:
    """(go on, why). Only money that arrived counts."""
    if incidents:
        return False, f"Stop today: {incidents[0]}. A strike, a ban, a rights claim or a balance unpaid for 30 days ends the pilot at once."
    if submissions < PILOT_SUBMISSIONS and days < PILOT_DAYS:
        return True, f"Day {days} of {PILOT_DAYS}, {submissions} of {PILOT_SUBMISSIONS} submissions. No verdict before the end."
    each, hourly = received_usd / submissions if submissions else 0.0, received_usd / human_hours if human_hours else 0.0
    if each < PILOT_USD_PER_SUBMISSION or hourly < PILOT_USD_PER_HOUR:
        return False, f"Finished: ${each:.2f} per submission and ${hourly:.2f} per human hour received. The bars were ${PILOT_USD_PER_SUBMISSION:g} and ${PILOT_USD_PER_HOUR:g}. Closed."
    return False, f"Finished: ${each:.2f} per submission and ${hourly:.2f} per human hour received. Both bars are met. A person decides what comes next; nothing continues by itself."


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if len(args) == 2 and args[0] == "sheets":
            made = write_sheets(args[1])
            print("\n".join(f"made {p}" for p in made) or "all sheets are there already")
        elif len(args) == 3 and args[0] == "pack":
            with open(args[1], newline="", encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            if not rows or set(rows[0]) < {"clip_id", "path", "method", "source"}:
                raise SheetError("the list needs the columns clip_id, path, method and source")
            seed = random.SystemRandom().randrange(2**32)
            make_pack([Item(r["clip_id"], Path(r["path"]), r["method"].strip().lower(), r["source"]) for r in rows], args[2], seed=seed)
            print(f"{len(rows)} clips are in {args[2]}/clips. Move key.json somewhere the raters cannot see and back only when both are done.")
        elif len(args) == 2 and args[0] == "result":
            for x in evaluate(args[1]):
                early = x.test in ("E4", "E5", "E6") and x.state != "not_enough" and date.today() < DEADLINES[x.test]
                print(f"{x.test}  {x.state.replace('_', ' ').upper()} (due {DEADLINES[x.test]}{'; provisional until then' if early else ''})\n    {x.message}")
                for n in x.notes:
                    print(f"    - {n}")
        else:
            print(__doc__)
            return 2
    except (SheetError, OSError, KeyError) as e:
        print(f"Cannot go on: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

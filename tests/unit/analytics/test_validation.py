import csv
from datetime import date

import pytest

from clipfactory.analytics import validation as v

KEY = {f"{i:03d}": {"clip_id": f"c{i}", "method": "engine" if i <= 100 else "random", "source": f"s{i % 7}"} for i in range(1, 121)}


def rows(name, *lines):
    return [{"_row": f"{name} row {n}", **dict(zip(v.SHEETS[name], (str(x) for x in line), strict=True))} for n, line in enumerate(lines, 2)]


def ratings(good, raters=("ann", "bob"), n=120):
    out = []
    for i in range(1, n + 1):
        for r in raters:
            out.append((i, r, "as_is" if i <= good else "light_fix", "", ""))
    return rows("e1_ratings.csv", *out)


@pytest.mark.parametrize("good, state", [(100, "passed"), (73, "passed"), (72, "one_fix"), (62, "one_fix"), (61, "stop")])
def test_e1_bars(good, state):
    f = v.e1(ratings(good), KEY)
    assert f.state == state and f.numbers["as_is"] == good and any("'random'" in n and "0 of 20" in n for n in f.notes)


def test_e1_needs_both_raters_to_agree_that_it_is_good():
    data = ratings(80)
    for r in data:
        if r["rater"] == "bob" and int(r["clip_no"]) <= 20:
            r["rating"] = "no"
    f = v.e1(data, KEY)
    assert f.state == "stop" and f.numbers["as_is"] == 60 and f.numbers["raters_agree_percent"] == 80


def test_e1_too_little_or_wrong():
    assert v.e1(ratings(90, n=90), KEY).state == "not_enough" and v.e1(ratings(90, raters=("ann",)), KEY).state == "not_enough"
    with pytest.raises(v.SheetError, match="no clip 999"):
        v.e1(rows("e1_ratings.csv", (999, "ann", "as_is", "", "")), KEY)
    with pytest.raises(v.SheetError, match="rates a clip once"):
        v.e1(rows("e1_ratings.csv", (1, "ann", "as_is", "", ""), (1, "Ann", "no", "", "")), KEY)
    with pytest.raises(v.SheetError, match="rating must be"):
        v.e1(rows("e1_ratings.csv", (1, "ann", "great", "", "")), KEY)


def minutes(each, tasks=("watch", "rights", "context", "disclosure")):
    return rows("e2_minutes.csv", *[(f"c{i}", t, each(i) / len(tasks), "") for i in range(100) for t in tasks])


@pytest.mark.parametrize("each, state", [(lambda i: 8, "passed"), (lambda i: 8 if i < 85 else 40, "not_passed"), (lambda i: 12, "not_passed"), (lambda i: 16, "stop")])
def test_e2_bars(each, state):
    assert v.e2(minutes(each)).state == state


def test_e2_does_not_pass_on_a_sheet_that_forgot_the_rights_check():
    f = v.e2(minutes(lambda i: 5, tasks=("watch",)))
    assert f.state == "not_passed" and "too low" in f.notes[0]


def selections(engine_hits, random_hits, videos=10):
    picks = [(f"v{i}", 100 * k, 100 * k + 30, "ann") for i in range(videos) for k in range(5)]
    sel = [(f"v{i}", m, k + 1, 100 * k + (0 if k < h else 50), 100 * k + (30 if k < h else 80)) for i in range(videos) for m, h in (("engine", engine_hits), ("random", random_hits)) for k in range(5)]
    return rows("e3_selections.csv", *sel), rows("e3_human_picks.csv", *picks)


@pytest.mark.parametrize("ours, theirs, state", [(4, 1, "passed"), (4, 3, "not_passed"), (2, 2, "stop"), (1, 3, "stop")])
def test_e3_bars(ours, theirs, state):
    f = v.e3(*selections(ours, theirs))
    assert f.state == state and f.numbers["engine"] == ours / 5
    assert v.e3(*selections(4, 1, videos=7)).state == "not_enough"


def campaign(i, *, screened="no", launched="2026-12-30", logs=(("2027-01-10", 100),), budget=1000, submitted=100, paid=600):
    return [(d, f"https://example.org/c/{i}?ref={d}", "demo", screened, launched, budget, left, "", submitted, "", paid) for d, left in logs]


def test_e4_takes_the_newest_line_and_open_campaigns_only():
    log = [r for i in range(10) for r in campaign(i, paid=600)] + [r for i in range(10, 30) for r in campaign(i, screened="yes", paid=9000)]
    f = v.e4(rows("e4_campaigns.csv", *log))
    assert f.state == "passed" and f.numbers["campaigns"] == 10 and f.numbers["median_usd"] == 6
    poor = [r for i in range(10) for r in campaign(i, paid=137)]
    assert v.e4(rows("e4_campaigns.csv", *poor)).state == "stop" and v.e4(rows("e4_campaigns.csv", *poor[:9])).state == "not_enough"


def test_e5_counts_campaigns_that_never_got_there():
    fast = [r for i in range(6) for r in campaign(i, logs=(("2027-01-01", 900), ("2027-01-03", 100)))]
    slow = [r for i in range(6, 14) for r in campaign(i, logs=(("2027-01-01", 990), ("2027-01-28", 700)))]
    assert v.e5(rows("e4_campaigns.csv", *fast, *slow)).state == "passed"
    assert v.e5(rows("e4_campaigns.csv", *fast, *slow[:8])).state == "stop"
    with pytest.raises(v.SheetError, match="before the campaign was launched"):
        v.e5(rows("e4_campaigns.csv", *campaign(1, launched="2027-02-01")))


def test_e6_counts_buyers_not_posts():
    def buyers(n):
        return rows("e6_buyers.csv", *[("2027-01-02", "u", f"Buyer {i % n}", "podcasts", 300 if i % 2 else 15, "month" if i % 2 else "clip", "yes") for i in range(60)])
    assert v.e6(buyers(20)).state == "passed" and v.e6(buyers(19)).state == "stop"
    assert v.e6(rows("e6_buyers.csv", ("2027-01-02", "u", "a", "x", 14, "clip", "yes"))).numbers["pay_enough"] == 0


def test_e7():
    assert v.e7([]).state == "not_enough"
    assert v.e7(rows("e7_rules.csv", ("2027-02-02", "u", "yes", "no", ""))).state == "no_change"
    assert v.e7(rows("e7_rules.csv", ("2027-02-02", "u", "yes", "yes", "licensed clips may earn"))).state == "changed"
    with pytest.raises(v.SheetError, match="exact words"):
        v.e7(rows("e7_rules.csv", ("2027-02-02", "u", "yes", "yes", "")))


# ------------------------------------------------------------- the pack and the command
def test_a_pack_is_numbered_shuffled_and_dealt_once(tmp_path, capsys):
    listing = tmp_path / "clips.csv"
    with open(listing, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["clip_id", "path", "method", "source"])
        for i in range(30):
            p = tmp_path / f"engine-clip-{i}.mp4"
            p.write_bytes(f"video {i}".encode())
            w.writerow([f"c{i}", p, "engine" if i < 20 else "random", "s"])
    out = tmp_path / "e1"
    assert v.main(["pack", str(listing), str(out)]) == 0
    names = sorted(p.name for p in (out / "clips").iterdir())
    assert names[0] == "001.mp4" and len(names) == 30 and "engine" not in (out / "rating_sheet.csv").read_text()
    import json
    key = json.loads((out / "key.json").read_text())["clips"]
    assert [key[f"{i + 1:03d}"]["clip_id"] for i in range(30)] != [f"c{i}" for i in range(30)]
    assert (out / "clips" / "001.mp4").read_bytes() == f"video {key['001']['clip_id'][1:]}".encode()
    assert v.main(["pack", str(listing), str(out)]) == 1 and "nobody can deal again" in capsys.readouterr().err


def test_a_pack_without_random_clips_is_refused(tmp_path):
    p = tmp_path / "a.mp4"
    p.write_bytes(b"a")
    with pytest.raises(v.SheetError, match="random windows"):
        v.make_pack([v.Item("a", p, "engine", "s")], tmp_path / "x", seed=1)


def test_sheets_are_made_read_and_never_overwritten(tmp_path, capsys, monkeypatch):
    class Day(date):
        @classmethod
        def today(cls):
            return cls(2027, 1, 5)
    monkeypatch.setattr(v, "date", Day)
    assert v.main(["sheets", str(tmp_path)]) == 0 and {p.name for p in tmp_path.iterdir()} == set(v.SHEETS)
    sheet = tmp_path / "e6_buyers.csv"
    sheet.write_text(sheet.read_text() + "2027-01-02,u,Acme,podcasts,20,clip,yes\n")
    v.main(["sheets", str(tmp_path)])
    assert "Acme" in sheet.read_text()
    assert v.main(["result", str(tmp_path)]) == 0
    text = capsys.readouterr().out
    assert "E1  NOT ENOUGH (due 2027-01-22)" in text and "E6  STOP (due 2027-01-29; provisional until then)" in text
    sheet.write_text("a,b\n1,2\n")
    assert v.main(["result", str(tmp_path)]) == 1 and "has lost the column" in capsys.readouterr().err


# ------------------------------------------------------------- the pilot
PASSED = [v.Finding(t, "passed", "ok") for t in ("E1", "E2", "E4", "E5")]


def test_the_pilot_stays_locked_until_everything_is_there():
    day = date(2027, 2, 1)
    assert v.pilot_locks(PASSED, commercial_activation=True, today=day) == []
    assert "commercial_activation is false" in v.pilot_locks(PASSED, commercial_activation=False, today=day)[0]
    for i in range(4):
        assert v.pilot_locks(PASSED[:i] + PASSED[i + 1:], commercial_activation=True, today=day)
        assert v.pilot_locks(PASSED[:i] + [v.Finding(PASSED[i].test, "one_fix", "x")] + PASSED[i + 1:], commercial_activation=True, today=day)


def test_the_pilot_stops_by_its_own_rules():
    ok = dict(submissions=60, days=20, received_usd=400, human_hours=10)
    assert v.pilot_verdict(**(ok | {"submissions": 30}))[0] is True
    assert "Both bars are met" in v.pilot_verdict(**ok)[1] and v.pilot_verdict(**ok)[0] is False
    assert "Closed" in v.pilot_verdict(**(ok | {"received_usd": 299}))[1] and "Closed" in v.pilot_verdict(**(ok | {"human_hours": 21}))[1]
    go_on, why = v.pilot_verdict(submissions=3, days=2, received_usd=0, human_hours=1, incidents=["a copyright strike"])
    assert not go_on and "Stop today: a copyright strike" in why

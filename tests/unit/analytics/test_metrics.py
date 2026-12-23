from datetime import UTC, date, datetime, timedelta

import pytest

from clipfactory.analytics.metrics import (
    OURS,
    CsvFormat,
    at_age,
    count,
    import_batch,
    latest,
    read_csv,
    read_youtube_analytics,
    seconds,
)

from .conftest import NOW, lean_clip, post, snap

HEAD = "date,platform,post_url,views,qualified_views,engaged_views,likes,comments,shares,avg_watch_s\n"
URL = "https://www.youtube.com/shorts/vidclip1"


def sheet(w, *lines):
    return import_batch(w.store, read_csv(HEAD + "\n".join(lines) + "\n", OURS))


def test_each_kind_of_view_goes_in_its_own_place(world):
    post(world, age_days=3)
    r = sheet(world, f'2026-12-22,youtube,{URL},"12,345",800,9000,10,2,,0:21')
    assert (r.added, r.problems, r.unknown_videos) == (1, [], [])
    (s,) = world.store.metrics("clip1")
    assert (s.views, s.qualified_views, s.extra, s.likes, s.shares, s.avg_watch_s) == (12345, 800, {"engaged_views": 9000}, 10, None, 21)
    assert s.captured_at == datetime(2026, 12, 22, 23, 59, 59, tzinfo=UTC)


def test_engaged_views_never_become_qualified_ones(world):
    post(world, age_days=3)
    sheet(world, f"2026-12-22,youtube,{URL},100,,90,,,,")
    assert latest(world.store, "clip1", "youtube", "qualified_views") is None and latest(world.store, "clip1", "youtube", "engaged_views").value == 90


def test_the_same_file_twice_adds_nothing(world):
    post(world, age_days=3)
    row = f"2026-12-22,youtube,{URL},100,,,,,,"
    assert sheet(world, row).added == 1 and sheet(world, row).unchanged == 1 and len(world.store.metrics("clip1")) == 1


def test_two_sources_at_one_moment_do_not_overwrite_each_other(world):
    post(world, age_days=3)
    at = NOW - timedelta(days=1)
    a = CsvFormat(name="studio", platform="youtube", video_id="id", views="v")
    b = CsvFormat(name="campaign", platform="youtube", video_id="id", qualified_views="q", source="campaign_dashboard")
    for _ in range(2):
        import_batch(world.store, read_csv("id,v\nvidclip1,500\n", a, captured_at=at))
        import_batch(world.store, read_csv("id,q\nvidclip1,300\n", b, captured_at=at))
    assert len(world.store.metrics("clip1")) == 2
    assert latest(world.store, "clip1", "youtube").value == 500 and latest(world.store, "clip1", "youtube", "qualified_views").value == 300


@pytest.mark.parametrize("line, why", [
    (f"2026-12-22,youtube,{URL},100,200,,,,,", "probably swapped"), (f"2026-12-22,youtube,{URL},100,,200,,,,", "probably swapped"),
    (f"2026-12-22,youtube,{URL},1.2K,,,,,,", "whole number"), (f"2026-12-22,youtube,{URL},-5,,,,,,", "whole number"),
    (f"22/12/2026,youtube,{URL},5,,,,,,", "does not match format"), (f"2026-12-22,youtube,{URL},,,,,,,", "no numbers"),
    ("2026-12-22,youtube,https://evil.example/x,5,,,,,,", "not an https link"), (f"2026-12-01,youtube,{URL},5,,,,,,", "older than the post"),
])
def test_bad_rows_are_named_and_the_rest_loads(world, line, why):
    post(world, age_days=3)
    r = sheet(world, line, f"2026-12-22,youtube,{URL},7,,,,,,")
    assert r.added == 1 and r.problems[0].row == 2 and why in r.problems[0].message


def test_unknown_videos_are_listed_not_guessed(world):
    assert sheet(world, "2026-12-22,youtube,https://youtu.be/someoneelse,5,,,,,,").unknown_videos == ["someoneelse"]


def test_falling_views_are_pointed_out(world):
    post(world, age_days=5)
    r = sheet(world, f"2026-12-20,youtube,{URL},1000,,,,,,", f"2026-12-21,youtube,{URL},400,,,,,,")
    assert r.added == 2 and "fell from 1,000 to 400" in r.notes[0]


def test_formats_that_mix_up_columns_are_refused():
    with pytest.raises(ValueError, match="not the same thing"):
        CsvFormat(name="x", platform="youtube", video_id="id", views="Views", qualified_views="Views")
    with pytest.raises(ValueError, match="which video"):
        CsvFormat(name="x", platform="youtube", views="Views")
    with pytest.raises(ValueError, match="no column 'Views'"):
        read_csv("a,b\n1,2\n", CsvFormat(name="x", platform="youtube", video_id="a", views="Views"), captured_at=NOW)
    with pytest.raises(ValueError, match="when these numbers were read"):
        read_csv("a,b\n1,2\n", CsvFormat(name="x", platform="youtube", video_id="a", views="b"))


def test_numbers():
    assert [count(x) for x in ("0", "1,234,567", "12.0", "-", "", "N/A")] == [0, 1234567, 12, None, None, None]
    assert [seconds(x) for x in ("34.5", "0:34", "1:02:03", "")] == [34.5, 34, 3723, None]
    for bad in ("12,34", "1.5", "1e3"):
        with pytest.raises(ValueError):
            count(bad)


def answer(rows, first="video"):
    names = [first, "views", "engagedViews", "averageViewDuration", "likes"]
    return {"kind": "youtubeAnalytics#resultTable", "columnHeaders": [{"name": n, "columnType": "x", "dataType": "y"} for n in names], "rows": rows}


def test_the_official_answer(world):
    post(world, age_days=5)
    r = import_batch(world.store, read_youtube_analytics(answer([["vidclip1", 900, 700, 18, 4]]), start=date(2026, 12, 1), end=date(2026, 12, 22)))
    assert r.added == 1
    (s,) = world.store.metrics("clip1")
    assert s.source == "official_api" and s.views == 900 and s.qualified_views is None and s.extra["engaged_views"] == 700 and s.avg_watch_s == 18
    assert s.extra["covers"] == ["2026-12-01", "2026-12-22"]


def test_a_report_that_starts_after_the_post_is_not_a_total(world):
    post(world, age_days=5)
    r = import_batch(world.store, read_youtube_analytics(answer([["vidclip1", 900, 700, 18, 4]]), start=date(2026, 12, 21), end=date(2026, 12, 22)))
    assert r.added == 0 and "not the total" in r.problems[0].message
    with pytest.raises(ValueError, match="dimensions=video"):
        read_youtube_analytics(answer([], first="day"), start=date(2026, 12, 1), end=date(2026, 12, 2))
    assert read_youtube_analytics({k: v for k, v in answer([]).items() if k != "rows"}, start=date(2026, 12, 1), end=date(2026, 12, 2)).rows == []


def test_posts_are_compared_at_the_same_age(world):
    lean_clip(world, "c")
    for age, views in ((9, 10), (3, 700), (0, 5000)):
        snap(world, "c", age_days=age, views=views)
    posted = NOW - timedelta(days=10)
    assert at_age(world.store.metrics("c"), posted, 7).value == 700
    assert at_age(world.store.metrics("c"), posted, 4) is None and at_age(world.store.metrics("c"), posted, 7, "qualified_views") is None

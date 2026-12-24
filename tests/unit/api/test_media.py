"""Video by content id: ranges, and no way to any other file."""
import pytest


@pytest.fixture
def clip(made):
    f, clips = made
    return f, clips[0], f.artifacts.get(clips[0].render_sha256).read_bytes()


def test_a_whole_file_and_its_parts(person, clip):
    _, c, data = clip
    url, n = f"/media/{c.render_sha256}", len(data)
    r = person.get(url)
    assert r.status_code == 200 and r.content == data and r.headers["accept-ranges"] == "bytes" and r.headers["content-type"] == "video/mp4"
    assert "private" in r.headers["cache-control"] and r.headers["etag"] == f'"{c.render_sha256}"'
    for ask, first, last in (("bytes=0-3", 0, 3), ("bytes=5-", 5, n - 1), ("bytes=-4", n - 4, n - 1), (f"bytes=2-{n * 9}", 2, n - 1)):
        r = person.get(url, headers={"range": ask})
        assert (r.status_code, r.headers["content-range"], r.content) == (206, f"bytes {first}-{last}/{n}", data[first:last + 1]), ask
        assert int(r.headers["content-length"]) == last - first + 1
    r = person.get(url, headers={"range": f"bytes={n}-"})
    assert r.status_code == 416 and r.headers["content-range"].endswith(f"/{n}")
    r = person.get(url, headers={"range": "bytes=0-1", "if-range": '"another file"'})
    assert r.status_code == 200 and r.content == data
    head = person.http.head(url)
    assert head.status_code == 200 and head.content == b"" and int(head.headers["content-length"]) == n


@pytest.mark.parametrize("name", ["../clipfactory.db", "..%2f..%2fclipfactory.db", "%2e%2e/%2e%2e/etc/passwd", "....//x", "A" * 64, "a" * 63, "a" * 65, "a" * 64 + ".mp4", "a" * 64, "%00", "a" * 63 + "%0a"])
def test_only_ids_on_record_are_served(person, clip, name):
    assert person.get(f"/media/{name}").status_code == 404


def test_the_original_and_working_files_are_not_served(person, clip):
    f, _, _ = clip
    hidden = f.store.conn.execute("SELECT sha256, kind FROM artifacts WHERE kind NOT IN ('render', 'thumbnail', 'sheet', 'captions')").fetchall()
    assert {"source", "transcript"} <= {r["kind"] for r in hidden} | {"source"} and hidden
    for r in hidden:
        assert person.get(f"/media/{r['sha256']}").status_code == 404, r["kind"]


def test_a_file_that_was_changed_on_disk_is_not_served(person, clip):
    f, c, _ = clip
    path = f.artifacts.get(c.render_sha256)
    path.chmod(0o644)
    path.write_bytes(b"something else, of another length")
    assert person.get(f"/media/{c.render_sha256}").status_code == 404


def test_captions_come_as_browsers_read_them(person, clip):
    f, c, _ = clip
    ref = f.artifacts.put(b"1\n00:00:01,250 --> 00:00:02,000\nOne, two\n", kind="captions", ext=".srt", owner=c.id, role="captions")
    r = person.get(f"/media/{ref.sha256}/captions.vtt")
    assert r.headers["content-type"].startswith("text/vtt") and r.text == "WEBVTT\n\n1\n00:00:01.250 --> 00:00:02.000\nOne, two\n"
    assert person.get(f"/media/{c.render_sha256}/captions.vtt").status_code == 404


@pytest.mark.parametrize("name", ["/js/../../api/app.py", "/js/%2e%2e/%2e%2e/service.py", "/..%2f..%2fpyproject.toml", "//etc/passwd", "/fonts/x.ttf", "/js", "/js/", "/.hidden", "/fonts/%2e%2e/app.css", "/api/nothing"])
def test_the_page_serves_only_its_own_files(person, name):
    assert person.get(name).status_code in (401, 404)


def test_the_page_and_its_fonts(anyone):
    assert "<title>Clipping factory</title>" in anyone.get("/").text
    r = anyone.get("/fonts/text-500.ttf")
    assert r.headers["content-type"] == "font/ttf" and len(r.content) > 50_000
    r = anyone.get("/app.css")
    assert anyone.get("/app.css", headers={"if-none-match": r.headers["etag"]}).status_code == 304

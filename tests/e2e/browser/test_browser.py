"""What only a browser can show: it plays, it seeks, it fits, the policy blocks nothing, both themes, a phone and a desk.

Nothing here runs script in the page (no ``evaluate``): the page's own policy forbids text that becomes code, and a test
that lifts the policy would prove nothing about it.
"""
import json
import re

import pytest

from clipfactory.core.models import Clip

from .conftest import ENGINE

if ENGINE:
    from playwright.sync_api import expect

VIEWS = ("now", "review", "queue", "sources", "sources/permissions", "library", "library/numbers", "compare", "money", "opportunities", "engine")
WALL = {"light": "rgb(223, 227, 226)", "dark": "rgb(39, 43, 44)"}
PLAYS = ENGINE == "chrome"                               # the others may come without H.264 on a build machine; then the page has to say so


def fits(eyes, *things) -> None:
    """Nothing sticks out at the side."""
    width = eyes.page.viewport_size["width"]
    for thing in things:
        for one in thing.all():
            box = one.bounding_box()
            assert box is None or (box["x"] >= -1 and box["x"] + box["width"] <= width + 1), (eyes.look, box, one.inner_text()[:60])


def toast(eyes, text: str) -> None:
    expect(eyes.page.locator("#toasts")).to_contain_text(text)


def seconds(eyes) -> int:
    m, s = eyes.page.locator("#at").inner_text().split(":")
    return int(m) * 60 + int(s)


def test_every_page_opens_fits_and_is_quiet(eyes):
    page = eyes.page
    page.goto(eyes.base)
    expect(page.get_by_role("heading", name="Clipping factory")).to_be_visible()
    eyes.shot("door")
    eyes.sign_in()
    expect(page.locator("#view h1")).to_be_visible()
    expect(page.locator("html")).to_have_css("background-color", WALL[eyes.look.split("-")[1]])
    expect(page.locator("#top .line")).to_have_text("Live")
    for name in VIEWS:
        eyes.go(name)
        expect(page.locator("body")).to_have_attribute("data-page", name.split("/")[0])
        expect(page.locator("#view h1").first).to_be_visible()
        expect(page.locator("#view .loading")).to_have_count(0)
        fits(eyes, page.locator("#view h1"), page.locator("#view h2"), page.locator("#view button:visible"), page.locator(".bin li"), page.locator("#view input:visible"))
        assert not re.search(r"undefined|NaN|\[object", page.locator("#view").inner_text()), name
        eyes.shot(name)
    eyes.go("engine")
    for drawer in page.locator(".drawer > summary").all():
        drawer.click()
    eyes.shot("engine-open")
    assert eyes.wrong == []


def test_watch_judge_change_and_post(eyes, factory, work):
    page, desk = eyes.page, not eyes.phone
    eyes.sign_in()
    if desk:
        expect(page.locator("#view h1")).to_have_text("6 clips wait for your eyes")
        rows = {round(li.bounding_box()["y"]) for li in page.locator(".bin li").all()}
        assert len(rows) > 1, "more clips than fit in a row go below, not out of sight"
        page.get_by_role("link", name="Start watching").click()
    else:                                                # the first screen of a phone: the clip, and both answers under the thumb
        expect(page.locator(".judge .state")).to_contain_text("6 clips wait")
        eyes.shot("first-screen", whole=False)
        foot = page.locator("#foot").bounding_box()
        for name in ("Reject", "Approve"):
            box = page.locator(".judge").get_by_role("button", name=name).bounding_box()
            assert box["y"] > 844 * 0.6 and box["y"] + box["height"] <= foot["y"] + 1 and box["height"] >= 44, (name, box, foot)
        film = page.locator("#stage").bounding_box()
        assert film["y"] >= 0 and film["y"] + film["height"] < page.locator(".judge .answers").bounding_box()["y"] and film["height"] > 300
    stage = page.locator("#stage")
    expect(stage.locator("video.on")).to_be_visible()

    # ---- it plays and seeks
    if PLAYS:
        page.locator("#play").click()
        expect(stage).to_have_class(re.compile("playing"))
        expect(page.locator("#at")).not_to_have_text("0:00")
        page.locator("#play").click()
        expect(stage).not_to_have_class(re.compile("playing"))
        page.locator("#scrub").fill("2")
        expect(page.locator("#at")).to_have_text("0:02")
        page.wait_for_timeout(400)
        early = stage.screenshot()
        page.locator("#scrub").fill("9")
        expect(page.locator("#at")).to_have_text("0:09")
        page.wait_for_timeout(400)
        assert stage.screenshot() != early, "another moment shows another picture"
        if desk:
            page.keyboard.press("ArrowLeft")
            expect(page.locator("#at")).to_have_text("0:08")
            page.keyboard.press("Space")
            expect(stage).to_have_class(re.compile("playing"))
            page.keyboard.press("Space")
            page.locator("#words button").nth(3).click()          # a line of the captions leads to its moment
            assert seconds(eyes) > 0
            expect(page.locator("#words li.now")).to_have_count(1)
    eyes.shot("watching")

    # ---- yes, and it can be taken back
    page.locator(".answers").get_by_role("button", name="Approve").click()
    toast(eyes, "Approved")
    page.locator("#toasts").get_by_role("button", name="Undo").click()
    toast(eyes, "taken back")
    page.wait_for_timeout(1200)
    page.locator(".answers").get_by_role("button", name="Approve").click()
    expect(page.locator("#stage .circled")).to_be_visible()
    eyes.shot("approved", whole=False)
    page.wait_for_timeout(1500)

    # ---- no, with a reason
    page.locator(".answers").get_by_role("button", name="Reject").click()
    sheet = page.get_by_role("dialog", name="Why not?")
    expect(sheet).to_be_visible()
    fits(eyes, sheet)
    eyes.shot("why-not", whole=False)
    sheet.get_by_role("button", name="Reject").click()
    expect(sheet.get_by_role("alert")).to_contain_text("at least one reason")
    sheet.get_by_label("The sound is bad").check()
    sheet.get_by_label("Anything else?").fill("a hum")
    sheet.get_by_role("button", name="Reject").click()
    toast(eyes, "Rejected")
    page.wait_for_timeout(1500)

    # ---- another look; the new version comes back and both can be seen side by side
    page.locator(".answers").get_by_role("button", name="Change").click()
    sheet = page.get_by_role("dialog", name="Change this clip")
    sheet.get_by_label("Look").select_option("kinetic_bold")
    sheet.get_by_label("Caption word that is wrong").fill("weeks")
    sheet.get_by_label("What it should say").fill("months")
    eyes.shot("change", whole=False)
    sheet.get_by_role("button", name="Make it again").click()
    toast(eyes, "made again")
    (changed,) = [e.subject for e in factory.events.tail(kinds=["clip.revised"])]
    work()
    eyes.go(f"review/{changed}")
    expect(page.locator(".facts")).to_contain_text("What was changed (1)")
    page.get_by_text("What was changed (1)").click()
    expect(page.locator(".facts .life")).to_contain_text("Look “Kinetic bold”, caption “weeks” to “months”")
    page.get_by_role("button", name="Compare with the version before").click()
    expect(page.locator("#stage video")).to_have_count(3 if page.locator("#stage video.next").count() else 2)
    eyes.shot("both-versions")

    # ---- after the yes
    eyes.go("library")
    page.get_by_role("link", name="Post it").click()
    expect(page.locator(".kit h2")).to_have_text("For YouTube")
    if ENGINE == "chrome":
        page.get_by_role("button", name="Copy the title").click()
        toast(eyes, "Title copied")
    page.locator(".todo input").first.check()
    expect(page.locator(".kit summary").first).to_contain_text("to go")
    fits(eyes, page.locator(".said"), page.locator(".todo label"), page.locator(".files a"))
    eyes.shot("post")
    page.get_by_role("button", name="I posted this").click()
    sheet = page.get_by_role("dialog", name="Posted on YouTube")
    sheet.get_by_label("Link of the post").fill("https://www.youtube.com/shorts/abcdefghijk")
    sheet.get_by_role("button", name="I posted this").click()
    toast(eyes, "On record")

    # ---- counts and money
    eyes.go("library/numbers")
    page.locator("input[type=file]").set_input_files({"name": "mine.csv", "mimeType": "text/csv", "buffer": b"Video link,Views,Likes\nhttps://youtu.be/abcdefghijk,1234,56\n"})
    expect(page.get_by_label("Which video is it?")).to_have_value("Video link")
    fits(eyes, page.locator(".mapping select"), page.locator(".mapping > button"))
    eyes.shot("columns")
    page.get_by_role("button", name="Bring them in").click()
    expect(page.locator(".result")).to_contain_text("1 count came in")
    eyes.go("library")
    expect(page.locator("#view")).to_contain_text("1,234 views on YouTube")
    page.get_by_text("you said no to").click()
    expect(page.locator(".said-no")).to_contain_text("“a hum”")
    eyes.shot("library-after")
    eyes.go("money")
    page.get_by_role("button", name="Money arrived").click()
    sheet = page.get_by_role("dialog", name="Money arrived")
    for label, value in (("How much, in dollars", "12.50"), ("Who paid?", "campaign"), ("What proves it?", "payout 81")):
        sheet.get_by_label(label).fill(value)
    eyes.shot("money-arrived", whole=False)
    sheet.get_by_role("button", name="It is there").click()
    expect(page.locator("#view h1")).to_have_text("$12.50 received")
    eyes.shot("money-after")

    # ---- which of two
    eyes.go("compare")
    boxes = [v.bounding_box() for v in page.locator(".either .film-box").all()]
    assert len(boxes) == 2 and abs(boxes[0]["y"] - boxes[1]["y"]) < 2, "side by side, on a phone too"
    page.get_by_role("button", name="A is better").click()
    expect(page.locator(".lead")).to_contain_text("1 answer so far")

    states = {c.state.value for c in factory.store.list(Clip)}
    assert {"published", "rejected", "awaiting_approval"} <= states
    timed = [json.loads(r[0])["seconds"] for r in factory.store.conn.execute("SELECT json FROM events WHERE kind='review.decision' ORDER BY id")]
    assert len(timed) == 4 and all(t is not None for t in timed), "the time a person spent is on record"
    assert eyes.wrong == []


@pytest.mark.skipif(ENGINE != "chrome", reason="one browser is enough for this")
@pytest.mark.parametrize("eyes", ["desk-light"], indirect=True)
def test_the_policy_is_really_on(eyes):
    """If the policy were missing, the tests above would be quiet too."""
    page = eyes.page

    def slip_in(route):
        """What an attacker would need: a script of their own inside our page, under our own headers."""
        answer = route.fetch()
        assert "default-src 'none'" in answer.headers["content-security-policy"]
        route.fulfill(response=answer, body=answer.text().replace("</head>", "<script>document.title = 'taken over'</script></head>"))

    page.route(f"{eyes.base}/", slip_in)
    page.goto(f"{eyes.base}/")
    expect(page.get_by_label("Passphrase")).to_be_visible()
    assert page.title() == "Clipping factory" and any("CSP blocked" in x for x in eyes.wrong)

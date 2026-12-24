"""A real browser against the real server. Runs in CI only (.github/workflows/browser.yml): it needs CLIPFACTORY_BROWSER and
the Python package playwright, and is skipped without them, so that no test run starts a browser by accident.

CLIPFACTORY_BROWSER: chrome (the installed Google Chrome, which plays H.264), firefox or webkit. SHOTS: a folder for the pictures.
"""
import os
import re
from pathlib import Path

import pytest
from api.conftest import PHRASE, drain, fk

from clipfactory.api import create_app
from clipfactory.core.models import Clip
from clipfactory.service import Factory

from .film import SAMPLE, Film

ENGINE = os.environ.get("CLIPFACTORY_BROWSER", "")
SHOTS = Path(os.environ.get("SHOTS", "build/browser"))
LOOKS = {"desk-light": (1440, 900, "light"), "desk-dark": (1440, 900, "dark"), "phone-light": (390, 844, "light"), "phone-dark": (390, 844, "dark")}


def pytest_collection_modifyitems(items):
    here = Path(__file__).parent
    for item in items:
        if here in item.path.parents and item.path.name != "test_film.py" and not ENGINE:
            item.add_marker(pytest.mark.skip(reason="a real browser is started in CI only: CLIPFACTORY_BROWSER is not set"))


@pytest.fixture
def factory(tmp_path):
    with Factory(fk.config(tmp_path / "data")) as f:
        f.authority.set_passphrase("Test Person", PHRASE)
        yield f


@pytest.fixture
def work(factory, monkeypatch):
    """Do everything that is queued, with real pictures."""
    monkeypatch.setattr(fk, "FakeTools", Film)
    return lambda: drain(factory)


@pytest.fixture
def clips(factory, work):
    """Six clips that wait, all through the service: a permission, a video, a run, the pipeline."""
    fk.allow(factory)
    added = factory.add(SAMPLE, creator_id="c1", grant_id="g1", title="Late checkout")
    assert added["ok"], added
    factory.run(added["data"]["use_id"], clips=6)
    work()
    found = factory.store.list(Clip, state="awaiting_approval")
    assert len(found) == 6
    return found


@pytest.fixture
def app(factory):
    return create_app(factory.cfg, factory=factory)


# ---------------------------------------------------------------- the browser
@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome") if ENGINE == "chrome" else getattr(p, ENGINE).launch()
        yield b
        b.close()


class Eyes:
    """One page, everything it complains about, and pictures of what it shows."""

    def __init__(self, browser, look: str, base: str) -> None:
        width, height, scheme = LOOKS[look]
        self.look, self.base, self.phone, self.wrong, self.n = look, base, width < 760, [], 0
        more = {"has_touch": True, "device_scale_factor": 2} if self.phone else {}
        if self.phone and ENGINE != "firefox":             # Firefox has no such switch
            more["is_mobile"] = True
        self.context = browser.new_context(viewport={"width": width, "height": height}, color_scheme=scheme, **more)
        if ENGINE == "chrome":
            self.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
        self.context.set_default_timeout(15_000)
        self.page = self.context.new_page()
        self.page.add_init_script("document.addEventListener('securitypolicyviolation', (e) => console.error('CSP blocked ' + e.violatedDirective + ' ' + e.blockedURI))")
        self.page.on("console", lambda m: self.wrong.append(f"console: {m.text}") if m.type == "error" or ("Content" in m.text and "Security" in m.text and "blocked" in m.text) else None)
        self.page.on("pageerror", lambda e: self.wrong.append(f"error: {e}"))
        self.page.on("response", lambda r: self.wrong.append(f"{r.status}: {r.url}") if r.status >= 400 else None)
        self.page.on("dialog", lambda d: self.wrong.append(f"a native dialog: {d.message}") or d.dismiss())

    def shot(self, name: str, *, whole: bool = True) -> None:
        self.n += 1
        SHOTS.mkdir(parents=True, exist_ok=True)
        path = SHOTS / f"{ENGINE}-{self.look}-{self.n:02d}-{re.sub(r'[^a-z0-9]+', '-', name.lower())}.png"
        self.page.screenshot(path=path, full_page=whole, animations="disabled")

    def sign_in(self) -> None:
        self.page.goto(self.base)
        self.page.get_by_label("Passphrase").fill(PHRASE)
        self.page.get_by_role("button", name="Come in").click()

    def go(self, name: str) -> None:
        self.page.goto(f"{self.base}/#/{name}")


@pytest.fixture(params=LOOKS)
def eyes(request, browser, clips, served):
    e = Eyes(browser, request.param, served)
    yield e
    e.context.close()

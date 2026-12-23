from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

from clipfactory.core import models as m
from clipfactory.core.config import ConfigError
from clipfactory.distribution import package as pk
from clipfactory.distribution.package import (
    Attribution,
    PackageError,
    build_package,
    check_text,
    draft_package,
    post_text,
    suggest_time,
)
from clipfactory.distribution.settings import PLATFORMS_DIR, DistributionSettings, platform, settings
from clipfactory.providers import NoProvider

from .conftest import NOW, WORDS, config

ALL = sorted(p.stem for p in PLATFORMS_DIR.glob("*.yaml") if p.stem != "marketplaces")


def records(**kw):
    use = m.SourceUse(id="u", source_id="s", grant_id="g", campaign_id=kw.pop("campaign_id", None), disclosure=kw.pop("disclosure", None))
    clip = m.Clip(id="c", candidate_id="k", source_id="s", use_id="u")
    cand = m.Candidate(id="k", source_id="s", start=0, end=30, transcript_text=kw.pop("words", WORDS), hook=kw.pop("hook", None), title=kw.pop("title", None))
    return clip, cand, use


GRANT = m.RightsGrant(id="g", creator_id="cr", permission=m.PermissionClass.OWNED)
CREATOR = m.Creator(id="cr", name="Ada Example")
SOURCE = m.Source(id="s", path="/x", title="Station stories", creator_id="cr", acquisition_method="self_made", sha256="f" * 64, duration_s=99, width=1, height=1,
                  fps=30, url="https://example.org/talk")
CAMPAIGN = m.Campaign(id="camp", name="Demo", marketplace="Content Rewards", required_hashtags=["#DemoClips", "ad"], required_mentions=["demo"],
                      deadline=date(2027, 1, 5), rate_per_1k_micros=1)


def cc(text="Licensed under CC BY 4.0", **kw):
    return m.RightsGrant(id="g", creator_id="cr", permission=m.PermissionClass.COMMERCIAL_AUTHORIZED, evidence=[
        m.Evidence(url="https://example.org", quote=text, kind="official", verified_on=date(2026, 12, 1), confidence="high")], **kw)


@pytest.fixture
def cfg(tmp_path):
    return config(tmp_path)


def make(cfg, platform="youtube", llm=None, campaign=None, facts=None, **kw):
    clip, cand, use = records(campaign_id=campaign.id if campaign else None, **kw)
    return draft_package(clip, cand, use, campaign, platform, cfg, llm, **({"grant": GRANT, "creator": CREATOR, "source": SOURCE, "now": NOW} | (facts or {})))


class Model:
    """Stands in for the LLM; its answers went through the task's validators already in real life."""

    def __init__(self, title="The ticket machine that charged twice", description="A short story about a ticket.", hashtags=(), error=None):
        self.answer, self.error, self.asked = SimpleNamespace(title=title, description=description, hashtags=list(hashtags)), error, None

    def complete(self, task, variables, images=None):
        self.asked = (task, variables)
        if self.error:
            raise self.error
        return self.answer, None


# ------------------------------------------------------------- platform facts
@pytest.mark.parametrize("name", ALL)
def test_every_limit_names_its_source_or_says_house_rule(name):
    spec = platform(name)
    for fact in (spec.title_max, spec.text_max, spec.hashtags_max, spec.mentions_max, *spec.api.values()):
        assert fact.source_url or fact.note
    assert spec.posting.source_url and len(spec.posting.why) > 20
    assert "ouse rule" in spec.schedule.basis


def test_only_youtube_has_an_adapter():
    assert [n for n in ALL if platform(n).posting.adapter] == ["youtube"]
    assert "not acceptable" in platform("tiktok").posting.why and "automated means" in platform("x").posting.why


def test_unknown_platform_is_an_error_not_a_guess(cfg):
    with pytest.raises(ConfigError, match="no facts about the platform 'vine'"):
        make(cfg, "vine")


@pytest.mark.parametrize("name", ["CLIPFACTORY__STAGES__DISTRIBUTION__PRIVACY", "CLIPFACTORY__stages__distribution__youtube__enabled", "CLIPFACTORY__STAGES"])
def test_the_environment_cannot_open_posts_up(cfg, name):
    with pytest.raises(ConfigError, match="only be given in the config file"):
        settings(cfg, env={name: "public"})
    assert settings(cfg, env={"CLIPFACTORY__STAGES__RENDER__CRF": "1"}).privacy == "private"


def test_typos_in_settings_are_errors(tmp_path):
    with pytest.raises(ConfigError, match="privcy"):
        settings(config(tmp_path, stages={"distribution": {"privcy": "public"}}), env={})


def test_x_counts_links_as_23_and_wide_characters_as_2():
    x = platform("x")
    assert x.length("hello") == 5
    assert x.length("see https://example.com/" + "a" * 90) == 4 + 23
    assert x.length("\u65e5\u672c") == 4
    assert platform("youtube").length("\U0001f600") == 2


# ------------------------------------------------------------- the plain version
@pytest.mark.parametrize("name", ALL)
def test_plain_text_is_the_clips_own_words_and_fits(cfg, name):
    d = make(cfg, name)
    p, spec = d.package, platform(name)
    assert d.copy_source == "plain"
    assert p.title == '"I paid for the same train ticket twice."'
    assert 'From "Station stories" by Ada Example.' in p.description
    assert check_text(p, spec) == [] and spec.length(post_text(p, spec)) <= spec.text_limit
    assert p.privacy == "private" and p.hashtags == [] and p.disclosure is None and p.paid_label is False
    assert build_package(*records(), None, name, cfg, grant=GRANT, creator=CREATOR, source=SOURCE, now=NOW) == p


def test_a_hook_is_used_only_when_it_was_said(cfg):
    assert make(cfg, hook="The machine took my card").package.title == '"The machine took my card"'
    assert make(cfg, hook="He lost $900 to a scam").package.title == '"I paid for the same train ticket twice."'


def test_long_titles_are_cut_at_a_word_and_show_it(cfg):
    title = make(cfg, words="word " * 60).package.title
    assert len(title) <= 70 and title.endswith('word\u2026"')


def test_a_clip_without_words_is_named_after_its_source(cfg):
    model = Model()
    d = make(cfg, words="", llm=model)
    assert d.package.title == "Clip from Station stories" and model.asked is None and any("no words" in n for n in d.notes)


def test_characters_the_platform_refuses_are_removed(cfg):
    p = make(cfg, words="This <b>tag</b> is said aloud here.").package
    assert "<" not in p.title and ">" not in p.title


# ------------------------------------------------------------- a model's version
def test_a_good_answer_is_used_and_code_adds_the_rest(cfg):
    model = Model(description="A story about a ticket. Ad \u00b7 Paid partnership @demo", hashtags=["DemoClips", "ad", "trains", "a", "b", "c", "d"])
    d = make(cfg, llm=model, campaign=CAMPAIGN)
    p = d.package
    assert d.copy_source == "model" and p.title == "The ticket machine that charged twice"
    assert p.description == "Ad \u00b7 Paid partnership\nA story about a ticket.\n@demo"
    assert p.hashtags[:3] == ["#DemoClips", "#ad", "#trains"] and len(p.hashtags) <= 2 + pk.MODEL_TAGS
    assert model.asked[0] == "write_copy" and model.asked[1]["title_limit"] == 70


@pytest.mark.parametrize("bad, why", [
    ({"description": "Buy at https://evil.example now"}, "link"),
    ({"description": "More on deals.shop today"}, "link"),
    ({"description": "Follow @someone for more"}, "account"),
    ({"title": 'He said "I hate this city"'}, "quotes words"),
    ({"title": "He lost 900 dollars"}, "number nobody said"),
    ({"title": "The official ticket story"}, "official"),
    ({"title": "x" * 80}, "title that fits"),
])
def test_text_that_says_more_than_the_clip_is_thrown_away(cfg, bad, why):
    d = make(cfg, llm=Model(**bad))
    assert d.copy_source == "plain" and d.package.title.startswith('"I paid') and any(why in n for n in d.notes)


def test_a_true_quote_is_fine(cfg):
    assert make(cfg, llm=Model(title='"The machine took my card" and the rest')).copy_source == "model"


def test_no_model_means_plain_text_with_a_note(cfg):
    d = make(cfg, llm=Model(error=NoProvider("write_copy", [], "x")))
    assert d.copy_source == "plain" and any("NoProvider" in n for n in d.notes)


# ------------------------------------------------------------- money, labels, credit
def test_a_campaign_is_labelled_tagged_and_gets_a_checklist(cfg):
    p = make(cfg, "tiktok", campaign=CAMPAIGN).package
    spec = platform("tiktok")
    assert p.paid_label is True and p.disclosure and post_text(p, spec).startswith(p.disclosure)
    assert "@demo" in p.description and p.hashtags == ["#DemoClips", "#ad"]
    c = p.campaign_submission
    assert c["submit_within_minutes"] == 30 and c["submit_within_source"].startswith("https://") and "the budget left" in c["find_out_first"]
    assert any("forbids one, do not submit" in s for s in c["steps"])


def test_an_unknown_marketplace_does_not_get_an_invented_time_limit(cfg):
    c = make(cfg, campaign=CAMPAIGN.model_copy(update={"marketplace": "Somewhere"})).package.campaign_submission
    assert c["submit_within_minutes"] is None and any("not on record" in s for s in c["steps"])


def test_a_disclosure_without_a_campaign_also_means_paid(cfg):
    p = make(cfg, disclosure="Ad: gifted by Example").package
    assert p.paid_label is True and p.description.startswith("Ad: gifted by Example\n")


def test_nobody_said_whether_it_is_ai_made(cfg):
    d = make(cfg)
    assert d.package.ai_label is None and any("A person must answer" in n for n in d.notes)
    assert make(cfg, facts={"realistic_ai": True}).package.ai_label is True


@pytest.mark.parametrize("name", ALL)
def test_cc_by_credit_is_complete_everywhere_it_fits(cfg, name):
    p = make(cfg, name, facts={"grant": cc()}).package
    for part in ("Ada Example", "https://example.org/talk", "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/", "Changed: cut, cropped and captioned"):
        assert part in post_text(p, platform(name))


def test_a_credit_is_never_cut_to_fit(cfg):
    long = Attribution(creator="A" * 200, url="https://example.org", license="CC BY 4.0", license_url="https://creativecommons.org/licenses/by/4.0/")
    with pytest.raises(PackageError, match="must be there"):
        make(cfg, "x", facts={"grant": cc(), "attribution": long})


@pytest.mark.parametrize("text, facts, why", [
    ("Released under Creative Commons Attribution", {}, "licence version"),
    ("CC BY 4.0", {"source": None}, "link to the original"),
    ("CC BY 4.0", {"creator": None}, "creator's name"),
    ("CC BY 4.0, some talks CC BY 3.0", {}, "several licences"),
    ("CC BY-SA 4.0", {}, "BY-SA"), ("CC BY-NC-ND 4.0", {}, "BY-NC-ND"), ("https://creativecommons.org/licenses/by-nd/4.0/", {}, "BY-ND"),
])
def test_a_licence_we_cannot_satisfy_stops_the_text(cfg, text, facts, why):
    with pytest.raises(PackageError, match=why):
        make(cfg, facts={"grant": cc(text)} | facts)


def test_the_permission_is_required_and_records_must_belong_together(cfg):
    with pytest.raises(PackageError, match="pass the permission g"):
        make(cfg, facts={"grant": None})
    with pytest.raises(PackageError, match="permission does not belong"):
        make(cfg, facts={"grant": GRANT.model_copy(update={"id": "other"})})
    clip, cand, use = records(campaign_id="camp")
    with pytest.raises(PackageError, match="campaign does not belong"):
        build_package(clip, cand, use, None, "youtube", cfg, grant=GRANT)


def test_privacy_comes_from_the_config_file_only(tmp_path):
    assert make(config(tmp_path, stages={"distribution": {"privacy": "public"}})).package.privacy == "public"
    assert make(config(tmp_path)).package.privacy == "private"


# ------------------------------------------------------------- time and thumbnail
def test_slots_keep_their_distance_and_the_daily_limit():
    own, spec, taken = DistributionSettings(max_posts_per_day=2), platform("youtube"), []
    for _ in range(5):
        s = suggest_time(own, spec, now=NOW, taken=taken)
        assert s.at and all(abs(s.at - t) >= timedelta(hours=4) for t in taken)
        taken.append(s.at)
    assert max(sum(t.date() == d.date() for t in taken) for d in taken) == 2
    assert "not known to impact" in s.basis and s.source_url.startswith("https://support.google.com")


def test_no_slot_after_the_campaign_ends():
    s = suggest_time(DistributionSettings(), platform("youtube"), now=datetime(2027, 1, 5, 23, tzinfo=UTC), deadline=date(2027, 1, 5))
    assert s.at is None and "before the campaign ends" in s.basis


def test_slots_are_in_the_operators_time_zone():
    s = suggest_time(DistributionSettings(timezone="America/New_York"), platform("youtube"), now=NOW)
    assert s.at == datetime(2026, 12, 23, 17, tzinfo=UTC)


def test_thumbnail_shows_a_settled_caption(world):
    assert pk.thumbnail_time(world.plan) == 0.88
    assert pk.thumbnail_time(None) is None

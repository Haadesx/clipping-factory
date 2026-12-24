"""The words and labels that go with a clip on one platform.

``build_package`` returns the stored contract. ``draft_package`` returns the same plus what a person should know: who
wrote the text, what is unsettled and what the suggested time rests on.

A model may write the title and the body. Everything with legal weight (disclosure, credit, labels, privacy) is put in
by code, and text from a model that says something the clip does not is thrown away for the plain version.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from ..core.config import Config
from ..core.models import (
    Campaign,
    Candidate,
    Clip,
    Creator,
    EditPlan,
    M,
    PermissionClass,
    PublishPackage,
    RightsGrant,
    Source,
    SourceUse,
)
from ..editing.plan import DISCLOSURE
from .settings import DistributionSettings, PlatformSpec, marketplaces, platform, settings

HOUSE_TITLE = 70                                         # house rule: longer titles are cut off in most feeds
MODEL_TAGS = 3                                           # house rule: hashtags a model may add to the required ones


class PackageError(ValueError):
    """The post cannot be written truthfully or lawfully from what is on record. Says what is missing."""


class Attribution(M):
    """What a Creative Commons licence asks for: https://creativecommons.org/licenses/by/4.0/legalcode.en section 3(a)."""
    creator: str = Field(min_length=1)
    title: str | None = None
    url: str = Field(pattern=r"^https?://\S+$")
    license: str = Field(min_length=2)                   # "CC BY 4.0"
    license_url: str = Field(pattern=r"^https?://\S+$")
    changes: str = Field(default="Changed: cut, cropped and captioned", min_length=3)
    notice: str | None = None                            # a copyright or warranty notice the licensor supplied

    def text(self) -> str:
        work = f'"{self.title}" by {self.creator}' if self.title else self.creator
        return " ".join(x for x in (f"Footage: {work}, {self.url}. Licence: {self.license}, {self.license_url}. {self.changes}.", self.notice) if x)


@dataclass(frozen=True)
class Suggestion:
    at: datetime | None
    basis: str
    source_url: str | None = None


@dataclass(frozen=True)
class Draft:
    package: PublishPackage
    copy_source: Literal["model", "plain"]
    schedule: Suggestion
    credit: str | None = None
    notes: list[str] = field(default_factory=list)       # what a person should look at


# ---------------------------------------------------------------- entry points
def build_package(clip: Clip, candidate: Candidate, use: SourceUse, campaign: Campaign | None, platform: str, cfg: Config,
                  llm: Any = None, **facts: Any) -> PublishPackage:
    """See ``draft_package`` for ``facts``. ``grant`` is required: a licence can demand a credit."""
    return draft_package(clip, candidate, use, campaign, platform, cfg, llm, **facts).package


def draft_package(clip: Clip, candidate: Candidate, use: SourceUse, campaign: Campaign | None, platform_id: str, cfg: Config,
                  llm: Any = None, *, grant: RightsGrant | None = None, creator: Creator | None = None, source: Source | None = None,
                  plan: EditPlan | None = None, attribution: Attribution | None = None, realistic_ai: bool | None = None,
                  now: datetime | None = None, taken: Sequence[datetime] = ()) -> Draft:
    """``realistic_ai``: does the clip show something realistic that AI made and that did not happen? None: nobody said.
    ``taken``: times already planned on this platform."""
    _belong(clip, candidate, use, campaign, grant, creator, source, plan)
    assert grant is not None
    own, spec = settings(cfg), platform(platform_id, settings(cfg).platforms_dir)
    notes: list[str] = []
    paid = campaign is not None or bool((use.disclosure or "").strip())
    disclosure = (use.disclosure or "").strip() or (DISCLOSURE if paid else None)
    credit = _credit(grant, creator, source, attribution)
    required_tags = _tags(campaign.required_hashtags if campaign else [])
    mentions = [f"@{x.strip().lstrip('@')}" for x in (campaign.required_mentions if campaign else []) if x.strip()]
    title_limit = min(spec.title_limit, HOUSE_TITLE)

    written = _ask(llm, spec, candidate, creator, required_tags, mentions, disclosure, title_limit, notes) if llm is not None else None
    if written:
        title, body, tags = written
    else:
        title, body, tags = _plain_title(candidate, source, title_limit, spec), _plain_body(source, creator, credit), []
    tags = _tags([*required_tags, *tags])
    if (cap := spec.hashtags_max.value) is not None and len(tags) > cap:
        if len(required_tags) > cap:
            raise PackageError(f"the campaign asks for {len(required_tags)} hashtags and {spec.name} takes {cap}")
        tags = tags[:int(cap)]
    package = PublishPackage(
        clip_id=clip.id, platform=spec.id, title=title, description=_fit(spec, title, body, tags, disclosure, mentions, credit), hashtags=tags,
        disclosure=disclosure, ai_label=realistic_ai, paid_label=paid, privacy=own.privacy, thumbnail_t=thumbnail_time(plan))
    when = suggest_time(own, spec, now=now, taken=taken, deadline=campaign.deadline if campaign else None)
    package.scheduled_for = when.at
    if campaign:
        package.campaign_submission = submission_checklist(campaign, spec, own)
    if realistic_ai is None:
        notes.append("Nobody has said whether the clip shows realistic AI-made scenes or voices. A person must answer before it is posted.")
    if package.thumbnail_t is None:
        notes.append("No edit plan was given, so no thumbnail frame is suggested.")
    if problems := check_text(package, spec, campaign):
        raise PackageError("; ".join(problems))
    return Draft(package, "model" if written else "plain", when, credit, notes)


def _belong(clip: Clip, candidate: Candidate, use: SourceUse, campaign: Campaign | None, grant: RightsGrant | None, creator: Creator | None,
            source: Source | None, plan: EditPlan | None) -> None:
    """Refuse a mix of records. A credit or an ad label taken from another file's permission is worse than none."""
    pairs = [("candidate", clip.candidate_id, candidate.id), ("use", clip.use_id, use.id), ("source of the use", clip.source_id, use.source_id),
             ("source of the candidate", clip.source_id, candidate.source_id),
             ("campaign", use.campaign_id, campaign.id if campaign else None)]
    if source:
        pairs.append(("source", clip.source_id, source.id))
    if plan:
        pairs.append(("edit plan", clip.plan_id, plan.id))
    if not use.grant_id:
        raise PackageError("this use of the footage has no permission on record")
    if grant is None:
        raise PackageError(f"pass the permission {use.grant_id}: a licence can require a credit, and it must not be left out silently")
    pairs.append(("permission", use.grant_id, grant.id))
    if creator:
        pairs.append(("creator", grant.creator_id, creator.id))
    for what, want, got in pairs:
        if want != got:
            raise PackageError(f"the {what} does not belong to clip {clip.id}: expected {want or 'none'}, got {got or 'none'}")


# ---------------------------------------------------------------- credit
_CC = re.compile(r"\bCC[ -]?BY((?:[ -](?:NC|ND|SA))*)(?:[ -](\d\.\d))?|creative ?commons attribution(?:[ -](non-?commercial|no-?deriv\w*|share-?alike))?[^.\d]{0,24}(\d\.\d)?"
                 r"|creativecommons\.org/licenses/by((?:-(?:nc|nd|sa))*)/(\d\.\d)", re.I)


def licences(grant: RightsGrant) -> set[tuple[str, str | None]]:
    """Creative Commons licences named in the proof and the conditions, as ("BY-SA", "4.0")."""
    text = "\n".join([*grant.restrictions, *(x for e in grant.evidence for x in (e.quote, e.note, e.url) if x)])
    out: set[tuple[str, str | None]] = set()
    for a, av, b, bv, c, cv in _CC.findall(text):
        extra = "".join(f"-{x.upper()}" for x in re.findall(r"nc|nd|sa", (a + c).lower()))
        word = b.lower()
        extra += "-NC" if word.startswith("non") else "-ND" if word.startswith("no") else "-SA" if word.startswith("share") else ""
        out.add((f"BY{extra}", av or bv or cv or None))
    named = {k for k, v in out if v}
    return {(k, v) for k, v in out if v or k not in named}   # "CC BY" beside "CC BY 4.0" is the same licence


def _credit(grant: RightsGrant, creator: Creator | None, source: Source | None, given: Attribution | None) -> str | None:
    if given:
        return given.text()
    if grant.permission in (PermissionClass.OWNED, PermissionClass.PUBLIC_DOMAIN):
        return None
    found = licences(grant)
    if not found:
        return None
    if len(found) > 1:
        raise PackageError(f"permission {grant.id} names several licences ({', '.join(sorted(f'{k} {v or chr(63)}' for k, v in found))}); pass an Attribution for this file")
    kind, version = next(iter(found))
    if kind != "BY":
        raise PackageError(f"permission {grant.id} is CC {kind}, which limits edited or paid copies. A person has to check it and pass an Attribution")
    missing = [what for what, have in (("the licence version", version), ("the creator's name", creator and creator.name),
                                       ("the link to the original", source and source.url)) if not have]
    if missing:
        raise PackageError(f"CC BY needs a credit and {' and '.join(missing)} {'is' if len(missing) == 1 else 'are'} not on record")
    assert creator and source and source.url
    return Attribution(creator=creator.name, title=source.title, url=source.url, license=f"CC BY {version}",
                       license_url=f"https://creativecommons.org/licenses/by/{version}/").text()


# ---------------------------------------------------------------- words
_SENTENCE = re.compile(r"(?<=[.!?\u2026])[\"'\u201d\u2019)]*\s+")
_LINK = re.compile(r"(?i)\b(?:https?://|www\.)\S+|\b[\w-]+\.(?:com|net|org|io|gg|tv|co|me|ly|app|link|shop)\b(?:/\S*)?")
_AT = re.compile(r"(?<![\w.])@[\w.]+")
_HASH = re.compile(r"(?<!\w)#\w+")
_QUOTED = re.compile(r"[\"\u201c]([^\"\u201c\u201d]{2,})[\"\u201d]")


def _words(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", text.casefold().replace("\u2019", "").replace("'", "")))


def _said(text: str, transcript: str) -> bool:
    return bool(_words(text)) and f" {_words(text)} " in f" {_words(transcript)} "


def _clean(text: str, spec: PlatformSpec) -> str:
    return " ".join("".join(c for c in text if c.isprintable() or c.isspace()).translate({ord(c): None for c in spec.forbidden}).split())


def _tags(items: Iterable[str]) -> list[str]:
    out: dict[str, str] = {}
    for x in items:
        word = x.strip().lstrip("#")
        if word:
            out.setdefault(word.casefold(), f"#{word}")
    return list(out.values())


def _shorten(text: str, limit: int, length: Any) -> str:
    """Cut at a word and show that it was cut."""
    if length(text) <= limit:
        return text
    words = text.split()
    while words and length(" ".join(words).rstrip(" ,;:-") + "\u2026") > limit:
        words.pop()
    return " ".join(words).rstrip(" ,;:-") + "\u2026" if words else ""


def _plain_title(candidate: Candidate, source: Source | None, limit: int, spec: PlatformSpec) -> str:
    """The clip's own words in quotation marks. Nothing here can claim more than the speaker did."""
    transcript = _clean(candidate.transcript_text, spec)
    choices = [c for c in (candidate.hook, candidate.title) if c and _said(c, transcript)]
    sentences = [s.strip().strip("\"\u201c\u201d") for s in _SENTENCE.split(transcript) if s.strip()]
    choices += [s for s in sentences if len(s.split()) >= 4][:3] + sentences[:1]
    for text in choices:
        if spec.length(text := _clean(text, spec).replace('"', "'")) + 2 <= limit:
            return f'"{text}"'
    if choices:
        cut = _shorten(_clean(choices[0], spec).replace('"', "'"), limit - 2, spec.length)
        if cut:
            return f'"{cut}"'
    return _shorten(_clean(f"Clip from {source.title}", spec), limit, spec.length) if source else "Clip"


def _plain_body(source: Source | None, creator: Creator | None, credit: str | None) -> str:
    if credit:
        return ""                                        # the credit names both already
    if source and source.title.strip():
        return f"From \"{source.title.strip()}\"" + (f" by {creator.name}" if creator else "") + "."
    return f"From {creator.name}." if creator else ""


def _ask(llm: Any, spec: PlatformSpec, candidate: Candidate, creator: Creator | None, tags: list[str], mentions: list[str],
         disclosure: str | None, title_limit: int, notes: list[str]) -> tuple[str, str, list[str]] | None:
    """A model's title, body and extra hashtags, or None with the reason noted."""
    from ..providers import NoProvider, TaskInputError
    if not candidate.transcript_text.strip():
        notes.append("The clip has no words, so no model was asked for the text.")
        return None
    try:
        copy, _ = llm.complete("write_copy", {
            "platform": spec.name, "transcript": candidate.transcript_text, "creator_name": creator.name if creator else "the speaker",
            "required_hashtags": tags, "required_mentions": mentions, "disclosure": disclosure, "title_limit": title_limit})
    except (NoProvider, TaskInputError) as e:
        notes.append(f"Plain text was used: no model gave a usable answer ({type(e).__name__}).")
        return None
    title, body = _clean(copy.title, spec), _clean(copy.description, spec)
    for part in filter(None, [disclosure, *mentions]):   # code puts these back in their fixed place
        body = re.sub(re.escape(part), "", body, flags=re.I)
    body = " ".join(_HASH.sub("", body).split()).strip(" .,;:-|\u00b7") + ("." if body.strip(" .") else "")
    extra = [t for t in _tags(copy.hashtags) if re.fullmatch(r"#\w{2,40}", t) and t.casefold() not in {x.casefold() for x in tags}][:MODEL_TAGS]
    if why := _untrue(title, body, candidate.transcript_text, title_limit, spec):
        notes.append(f"Plain text was used: the model's text {why}.")
        return None
    return title, body, extra


def _untrue(title: str, body: str, transcript: str, limit: int, spec: PlatformSpec) -> str | None:
    """Why a model's text cannot be used. Its numbers were already checked by the task's own validators."""
    text = f"{title}\n{body}"
    if not title or spec.length(title) > limit:
        return "has no title that fits"
    if _LINK.search(text):
        return "contains a link nobody asked for"
    if _AT.search(text):
        return "mentions an account nobody asked for"
    if any(not _said(q, transcript) for q in _QUOTED.findall(text)):
        return "quotes words the clip does not contain"
    numbers = {x.replace(",", "") for x in re.findall(r"\d+(?:[.,]\d+)*", transcript)}
    if any(x.replace(",", "") not in numbers for x in re.findall(r"\d+(?:[.,]\d+)*", text)):
        return "contains a number nobody said"
    if re.search(r"\bofficial(?:ly)?\b", text, re.I) and not re.search(r"\bofficial(?:ly)?\b", transcript, re.I):
        return "calls itself official"
    return None


# ---------------------------------------------------------------- putting it together
def post_text(package: PublishPackage, spec: PlatformSpec) -> str:
    """What a person pastes into the text box, or into the description box where the title has its own."""
    lines = package.description.split("\n")
    if spec.one_text:
        first = lines.pop(0) if package.disclosure and lines and lines[0].startswith(package.disclosure) else None
        lines = [x for x in (first, package.title) if x] + lines
    return "\n".join([*(x for x in lines if x.strip()), *([" ".join(package.hashtags)] if package.hashtags else [])])


def _fit(spec: PlatformSpec, title: str, body: str, tags: list[str], disclosure: str | None, mentions: list[str], credit: str | None) -> str:
    """The disclosure comes first, where nobody has to press "more". Only the body may be shortened."""
    credit = _clean(credit, spec) if credit else None

    def text(b: str) -> tuple[str, int]:
        d = "\n".join(x for x in (disclosure, b, " ".join(mentions), credit) if x)
        probe = PublishPackage(clip_id="x", platform=spec.id, title=title, description=d, hashtags=tags, disclosure=disclosure)
        return d, spec.length(post_text(probe, spec))

    body = _clean(body, spec)
    whole, size = text(body)
    if size <= spec.text_limit:
        return whole
    bare, least = text("")
    if least > spec.text_limit:
        raise PackageError(f"the parts that must be there (disclosure, credit, mentions, hashtags, title) take {least} characters and {spec.name} allows {spec.text_limit}")
    short = _shorten(body, spec.text_limit - least - 1, spec.length)
    return text(short)[0] if short else bare


def check_text(package: PublishPackage, spec: PlatformSpec, campaign: Campaign | None = None) -> list[str]:
    """Problems in plain words. Used on what we write and again on what is about to leave."""
    out, everything = [], f"{package.title}\n{package.description}"
    if package.platform != spec.id:
        out.append(f"the text was written for {package.platform}, not for {spec.id}")
    if not package.title.strip():
        out.append("there is no title")
    if spec.length(package.title) > spec.title_limit:
        out.append(f"the title has {spec.length(package.title)} characters; {spec.name} allows {spec.title_limit}")
    if (size := spec.length(post_text(package, spec))) > spec.text_limit:
        out.append(f"the text has {size} characters; {spec.name} allows {spec.text_limit}")
    if bad := {c for c in spec.forbidden if c in everything}:
        out.append(f"{spec.name} does not accept {' '.join(sorted(bad))} in the text")
    tags = {t.casefold() for t in [*package.hashtags, *_HASH.findall(everything)]}
    if spec.hashtags_max.value is not None and len(tags) > spec.hashtags_max.value:
        out.append(f"there are {len(tags)} hashtags; {spec.name} allows {spec.hashtags_max.value}")
    if spec.mentions_max.value is not None and (n := len(set(_AT.findall(everything)))) > spec.mentions_max.value:
        out.append(f"there are {n} mentions; {spec.name} allows {spec.mentions_max.value}")
    if (package.paid_label or campaign) and not (package.disclosure or "").strip():
        out.append("money is attached and there is no disclosure")
    if package.disclosure and not package.description.startswith(package.disclosure):
        out.append("the disclosure is not the first thing in the text")
    if package.disclosure and package.paid_label is not True:
        out.append("the text says it is paid and the platform's paid switch is not set")
    return out


# ---------------------------------------------------------------- when and which frame
def thumbnail_time(plan: EditPlan | None) -> float | None:
    """House rule, the same as the renderer's: a settled caption in the first half, preferably with the key word."""
    if plan is None:
        return None
    length = plan.out_duration
    pages = [p for p in plan.captions if p.out_start < length / 2] or plan.captions
    key = [p for p in pages if any(w.emphasis for line in p.lines for w in line)] or pages
    return round(min(max(key[0].out_end - 0.12, 0.3), length - 0.1), 3) if key else round(min(0.5, length / 2), 3)


def suggest_time(own: DistributionSettings, spec: PlatformSpec, *, now: datetime | None = None, taken: Sequence[datetime] = (),
                 deadline: Any = None) -> Suggestion:
    """The next free slot. It spreads posts out; no better reason for an hour is claimed."""
    now = now or datetime.now(UTC)
    zone, gap = ZoneInfo(own.timezone), timedelta(hours=own.min_gap_hours)
    busy = sorted(t.astimezone(UTC) for t in taken)
    for day in range(60):
        date = (now.astimezone(zone) + timedelta(days=day)).date()
        if deadline and date > deadline:
            return Suggestion(None, f"No free slot before the campaign ends on {deadline}.")
        if sum(t.astimezone(zone).date() == date for t in busy) >= own.max_posts_per_day:
            continue
        for slot in sorted(own.post_times):
            at = datetime.combine(date, slot, zone).astimezone(UTC)
            if at >= now + timedelta(minutes=30) and all(abs(at - t) >= gap for t in busy):
                return Suggestion(at, spec.schedule.basis.strip(), spec.schedule.source_url)
    return Suggestion(None, "No free slot in the next 60 days with the present settings.")


# ---------------------------------------------------------------- campaigns
def submission_checklist(campaign: Campaign, spec: PlatformSpec, own: DistributionSettings) -> dict[str, Any]:
    """What a person does at the marketplace. Unknown terms are listed as questions, never filled in."""
    place = marketplaces(own.platforms_dir).get(campaign.marketplace.casefold())
    minutes = place.submit_within_minutes.value if place and place.submit_within_minutes else None
    steps = ["Check that the campaign is still open and has budget left.",
             "Check that the brief accepts an ad label on the screen. If it forbids one, do not submit the clip.",
             f"Post on {spec.name}, then copy the link of the post.",
             f"Submit the link within {minutes} minutes of posting." if minutes else "Submit the link at once; the time limit is not on record."]
    steps += place.notes if place else []
    unknown = [label for label, value in (
        ("the pay rate", campaign.rate_per_1k_micros or campaign.flat_fee_micros), ("the budget left", campaign.budget_remaining_micros),
        ("the deadline", campaign.deadline), ("the minimum views", campaign.min_views), ("whether AI editing is accepted", campaign.allows_ai_editing),
        ("whether the clip may go on several platforms", campaign.allows_multi_platform)) if value is None]
    return {"campaign_id": campaign.id, "campaign": campaign.name, "marketplace": campaign.marketplace, "url": campaign.url,
            "deadline": campaign.deadline.isoformat() if campaign.deadline else None, "submit_within_minutes": minutes,
            "submit_within_source": place.submit_within_minutes.source_url if place and place.submit_within_minutes else None,
            "hashtags": _tags(campaign.required_hashtags), "mentions": list(campaign.required_mentions), "steps": steps, "find_out_first": unknown}

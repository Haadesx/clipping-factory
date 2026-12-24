"""The default way out: a folder a person can post from by hand.

    <out>/<clip id>-<render>/<platform>/  clip.mp4  captions.srt  thumbnail.jpg  post.txt  post.json  CHECKLIST.md

The folder appears complete or not at all, and exporting the same clip again gives the same folder.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
from dataclasses import asdict
from pathlib import Path
from typing import Any

from ..core.db import Store, fsync_dir
from ..core.host import fsync
from ..core.ids import sha256_file
from ..core.models import Clip, PublishPackage
from .gate import Blocker, Passed
from .package import post_text
from .review import render_of
from .settings import PlatformSpec


class ExportError(RuntimeError):
    pass


def write_bundle(store: Store, passed: Passed, package: PublishPackage, spec: PlatformSpec, out_dir: str | Path, questions: list[Blocker] | None = None) -> Path:
    clip = store.get(Clip, passed.clip_id)
    render = render_of(store, clip) if clip else None
    if clip is None or render is None:
        raise ExportError("the clip or its render is no longer on record")
    if not re.fullmatch(r"[\w.-]+", clip.id) or clip.id.startswith("."):
        raise ExportError("this clip id cannot be used as a folder name")
    final = Path(out_dir) / f"{clip.id}-{passed.render_sha256[:8]}" / spec.id
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp = final.with_name(f".{spec.id}.{secrets.token_hex(4)}.tmp")
    tmp.mkdir()
    try:
        shutil.copyfile(passed.path, tmp / "clip.mp4")
        if sha256_file(tmp / "clip.mp4") != passed.render_sha256:
            raise ExportError("the video changed while it was copied")
        extras = {"captions.srt": render.captions_path, "thumbnail.jpg": render.thumbnail_path}
        missing = []
        for name, origin in extras.items():
            if origin and Path(origin).is_file():
                shutil.copyfile(origin, tmp / name)
            else:
                missing.append(name)
        (tmp / "post.txt").write_text(_paste(package, spec), encoding="utf-8")
        (tmp / "post.json").write_text(json.dumps(_facts(passed, package, spec, missing, questions or []), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (tmp / "CHECKLIST.md").write_text(checklist(package, spec, questions or [], missing), encoding="utf-8")
        for f in tmp.iterdir():
            fd = os.open(f, os.O_RDONLY)
            fsync(fd)
            os.close(fd)
        old = final.with_name(f".{spec.id}.{secrets.token_hex(4)}.old")
        if final.exists():
            os.rename(final, old)
        os.rename(tmp, final)
        fsync_dir(final.parent)
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return final


def _paste(package: PublishPackage, spec: PlatformSpec) -> str:
    text = post_text(package, spec)
    return text + "\n" if spec.one_text else f"TITLE\n{package.title}\n\nDESCRIPTION\n{text}\n"


def _facts(passed: Passed, package: PublishPackage, spec: PlatformSpec, missing: list[str], questions: list[Blocker]) -> dict[str, Any]:
    return {"clip_id": passed.clip_id, "platform": spec.id, "render_sha256": passed.render_sha256, "text_hash": passed.package_hash, "text_to_paste": post_text(package, spec),
            "package": package.model_dump(mode="json"), "missing_files": missing, "questions": [asdict(q) for q in questions],
            "schedule": {"suggested": package.scheduled_for.isoformat() if package.scheduled_for else None, "basis": spec.schedule.basis.strip(), "source_url": spec.schedule.source_url}}


def checklist(package: PublishPackage, spec: PlatformSpec, questions: list[Blocker] | None = None, missing: list[str] | None = None) -> str:
    """For someone who has never seen this program. One action per line, in order."""
    lines = [f"# Post this clip on {spec.name}", ""]

    def do(text: str) -> None:
        lines.append(f"- [ ] {text}")

    lines += ["## Before", ""]
    do("Watch `clip.mp4` once with sound. Stop if anything is wrong or feels unfair to someone in it.")
    if package.disclosure:
        do(f"Check that \"{package.disclosure}\" is readable in the picture itself. Without it, do not post.")
    for q in questions or []:
        if q.what == "disclosure.ai_label" and package.ai_label is None:
            continue                                     # asked in plainer words below
        do(f"Decide: {q.why} {q.fix}")
    if package.ai_label is None:
        do("Answer for yourself: does the clip show realistic scenes or voices that AI made? Captions and cropping do not count.")
    if "thumbnail.jpg" in (missing or []):
        do("There is no thumbnail picture. Pick a clear frame yourself.")
    lines += ["", "## Post", ""]
    if package.scheduled_for:
        do(f"Suggested time: {package.scheduled_for:%Y-%m-%d %H:%M} UTC. {spec.schedule.basis.strip()}")
    do("Upload `clip.mp4`.")
    do("Paste the text from `post.txt`." if spec.one_text else "Paste the title and the description from `post.txt`. Leave the credit and the first line as they are.")
    at = f" The frame at {package.thumbnail_t:g} seconds is suggested; `thumbnail.jpg` is a finished picture." if package.thumbnail_t is not None else ""
    do(f"{spec.thumbnail}.{at}")
    if package.paid_label:
        do(f"{spec.paid_switch}. This post is paid or may be paid.")
    if package.ai_label is None:
        do(f"{spec.ai_switch}, according to your answer above.")
    elif package.ai_label:
        do(f"{spec.ai_switch}: the answer is YES.")
    else:
        do(f"{spec.ai_switch}: the answer is no.")
    do(f"Set who can see it to: **{spec.privacy_words[package.privacy]}**.")
    if package.privacy != "public":
        lines.append("      Nobody has chosen public for this post. If you want it public, that is your decision to make now.")
    do("If the platform asks whether the video is made for children or asks you to accept terms, answer for yourself.")
    lines += ["", "## After", ""]
    do("Open the post and check the picture, the sound and the first line of the text.")
    do("Copy the link and record it in the factory, so that the clip is not posted twice and its views can be counted.")
    c = package.campaign_submission
    if c:
        lines += ["", f"## Campaign: {c.get('campaign')}", ""]
        for item in c.get("find_out_first", []):
            do(f"Not on record: {item}. Look it up before you post.")
        for step in c.get("steps", []):
            do(step)
    return "\n".join(lines) + "\n"

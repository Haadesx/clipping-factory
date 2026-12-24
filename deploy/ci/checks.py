#!/usr/bin/env python3
"""Checks for a public repository that sells nothing it may not sell.

    python deploy/ci/checks.py licences     # no AGPL code, no weights without commercial use: data/components.json is the list
    python deploy/ci/checks.py history      # no key and no private address in any commit, also in lines that were removed later
    python deploy/ci/checks.py clips FILE   # the answer of ``quickstart``: three real clips that passed the quality check
    python deploy/ci/checks.py names DIR    # empty files named like the speech and face models, for a test that only looks whether they are there
"""
from __future__ import annotations

import importlib.metadata as md
import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

NO_CODE = re.compile(r"\bAGPL|non-?commercial|\bnone\b", re.I)
NO_WEIGHTS = re.compile(r"\bCC-BY-NC|non-?commercial research|\bAGPL|^none\b", re.I)
EXAMPLE = re.compile(r"@(?:[\w-]+\.)*example(?:\.(?:com|org|net))?\b")      # names that belong to nobody (RFC 2606)
NO_DIST = re.compile(r"\bAGPL|affero|non-?commercial|\bCC[- ]BY[- ]NC|(?<![L ])(?<!Lesser )\bGPL", re.I)


def norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def denied(components: Iterable[dict[str, Any]]) -> dict[str, str]:
    """name -> why, for everything on the list that must not be in the product. Both the repository's and the list's name count."""
    out = {}
    for c in components:
        code, weights = str(c["code_license"]), str(c["weights_license"])
        why = f"its code is {code}" if NO_CODE.search(code) else f"its weights are {weights}" if NO_WEIGHTS.search(weights) else "no commercial use" if c["commercial_ok"] is False else None
        if why:
            for name in (c["url"].rstrip("/").rsplit("/", 1)[-1], c["name"].split(" (")[0].split(" / ")[0]):
                out[norm(name)] = f"{c['name']}: {why}"
    return out


def imports(root: Path) -> dict[str, str]:
    found = {}
    for folder in ("src", "scripts", "deploy", "hermes"):
        for f in (root / folder).rglob("*.py"):
            for m in re.finditer(r"^\s*(?:import|from)\s+([A-Za-z_]\w*)", f.read_text(encoding="utf-8"), re.M):
                found.setdefault(norm(m[1]), f"{f.relative_to(root)}")
    return found


def licences(root: Path = ROOT, *, dists: Iterable[Any] | None = None) -> list[str]:
    no = denied(json.loads((root / "data" / "components.json").read_text()))
    problems = []
    locked = {norm(p["name"]) for p in tomllib.loads((root / "uv.lock").read_text())["package"]}
    problems += [f"uv.lock holds {n} ({no[n]})" for n in sorted(locked & set(no))]
    used = imports(root)
    problems += [f"{used[n]} imports {n} ({no[n]})" for n in sorted(set(used) & set(no))]
    for m in json.loads((root / "config" / "models.lock.json").read_text())["models"]:
        if m["group"] != "test" and not m["licence"]["commercial"]:
            problems.append(f"the model {m['name']} may not be used commercially ({m['licence']['id']})")
        words = {norm(x) for x in re.split(r"[/:]", json.dumps(m["source"])) if x} | {norm(m["name"])}
        problems += [f"the model {m['name']} is on the list of things not to use ({no[n]})" for n in sorted(words & set(no))]
    for d in md.distributions() if dists is None else dists:
        meta = d.metadata
        text = " | ".join([meta.get("License-Expression") or "", (meta.get("License") or "")[:200], *[c for c in meta.get_all("Classifier") or [] if c.startswith("License")]])
        if NO_DIST.search(text) and " OR " not in text:
            problems.append(f"the installed package {meta['Name']} says: {text[:160]}")
    return problems


def history(root: Path = ROOT) -> list[str]:
    from clipfactory.core.secretscan import scan
    p = subprocess.Popen(["git", "-C", str(root), "log", "-p", "--all", "--no-color", "--no-textconv", "--format=commit %h", "--unified=0"], stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    commit, file, found = "", "", set()
    assert p.stdout is not None
    for line in p.stdout:
        if line.startswith("commit "):
            commit = line.split()[1]
        elif line.startswith("+++ "):
            file = line[4:].strip().removeprefix("b/")
        elif line.startswith("+"):
            found |= {f"{commit} {file}: {f.kind} ({f.excerpt})" for f in scan(line[1:]) if not (f.kind == "password in a URL" and EXAMPLE.search(line))}
    if p.wait():
        return ["git log failed"]
    return sorted(found)


def clips(answer: Path) -> list[str]:
    """Looks at the files themselves; the answer only says where they are."""
    reply = json.loads(answer.read_text())
    if not reply["ok"] or reply["state"] != "finished":
        return [f"quickstart says {reply['state']}: {'; '.join(b['why'] for b in reply['blocked_by']) or 'no reason given'}"]
    problems, rows = [], reply["data"]["clips"]
    if len(rows) != 3:
        problems.append(f"{len(rows)} clips instead of 3")
    for c in rows:
        p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,duration", "-of", "json", c["watch"]], capture_output=True, text=True)
        s = {x["codec_type"]: x for x in json.loads(p.stdout or "{}").get("streams", [])}
        v, a = s.get("video", {}), s.get("audio", {})
        print(f"{Path(c['watch']).name}: {c['title']!r}, {c['seconds']:.1f} s, {v.get('codec_name')} {v.get('width')}x{v.get('height')}, {a.get('codec_name')}, {c['verdict']}, {c['score']} points")
        if (v.get("codec_name"), v.get("width"), v.get("height"), a.get("codec_name")) != ("h264", 1080, 1920, "aac"):
            problems.append(f"{c['watch']} is not a vertical H.264 clip with sound: {p.stderr[-300:]}")
        elif abs(float(v["duration"]) - c["seconds"]) > 0.2 or abs(float(v["duration"]) - float(a["duration"])) > 0.05:
            problems.append(f"{c['watch']}: picture, sound and plan differ in length")
        if c["verdict"] != "pass":
            problems.append(f"{c['watch']} did not pass the quality check: {c['verdict']}")
        if not Path(c["sheet"]).is_file():
            problems.append(f"{c['sheet']} is missing")
    print(f"encoded with {', '.join(reply['data']['encoder'])} in {reply['data']['minutes']} minutes")
    return problems


def names(folder: Path) -> None:
    for m in json.loads((ROOT / "config" / "models.lock.json").read_text())["models"]:
        for name in m["files"]:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).touch()


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "names":
        names(Path(argv[1]))
        return 0
    if len(argv) == 2 and argv[0] == "clips":
        problems = clips(Path(argv[1]))
        print("\n".join(problems) or "clips: good")
        return 1 if problems else 0
    checks = {"licences": licences, "history": history}
    if len(argv) != 1 or argv[0] not in checks:
        print(__doc__, file=sys.stderr)
        return 2
    problems = checks[argv[0]]()
    print("\n".join(problems) or f"{argv[0]}: good")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

"""Parser for the long-form fixture script format (see docs/FIXTURES.md). No third-party imports."""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

MOMENT_KINDS = {
    "surprise", "humor", "emotional", "tip", "disagreement", "clutch",          # wanted
    "hype_no_payoff", "loud_empty", "needs_context", "misleading",              # decoys
}


@dataclass
class Speaker:
    id: str
    name: str
    voice: str
    speed: float = 1.0
    offscreen: bool = False


@dataclass
class Item:
    """One script line: speech, action or marker."""
    type: str                                   # say | action | marker
    line: int
    speaker: str | None = None
    text: str = ""
    action: str = ""
    args: list[str] = field(default_factory=list)
    opts: dict[str, str] = field(default_factory=dict)

    def num(self, key: str, default: float) -> float:
        return float(self.opts.get(key, default))


@dataclass
class Script:
    id: str = ""
    title: str = ""
    niche: str = ""
    scene: str = ""
    split: str = "dev"
    speakers: dict[str, Speaker] = field(default_factory=dict)
    slides: dict[int, dict] = field(default_factory=dict)
    items: list[Item] = field(default_factory=list)


class ScriptError(ValueError):
    pass


def _opts(tokens: list[str]) -> tuple[list[str], dict[str, str]]:
    args, opts = [], {}
    for t in tokens:
        m = re.match(r"^([a-z_]+)=(.*)$", t)
        if m:
            opts[m[1]] = m[2]
        else:
            args.append(t)
    return args, opts


SAY = re.compile(r"^([a-z]+)(?:\(([^)]*)\))?:\s+(.+)$")


def parse(text: str) -> Script:
    s = Script()
    head, sep, body = text.partition("\n---\n")
    if not sep:
        raise ScriptError("missing '---' between header and body")
    for raw in head.splitlines():
        ln = raw.strip()
        if not ln or ln.startswith("#"):
            continue
        key, _, rest = ln.partition(" ")
        if key in ("@id", "@title", "@niche", "@scene", "@split"):
            setattr(s, key[1:], rest.strip())
        elif key == "@speaker":
            args, o = _opts(shlex.split(rest))
            s.speakers[args[0]] = Speaker(args[0], o["name"], o["voice"], float(o.get("speed", 1)), "offscreen" in args[1:])
        elif key == "@slide":
            num, _, spec = rest.partition(" ")
            cells = [c.strip() for c in spec.split("|")]
            s.slides[int(num)] = {"kind": cells[0].removeprefix("kind="), "title": cells[1], "rows": cells[2:]}
        else:
            raise ScriptError(f"unknown header {key}")
    off = head.count("\n") + 2
    open_ids: set[str] = set()
    seen: set[str] = set()
    for i, raw in enumerate(body.splitlines(), off + 1):
        ln = raw.strip()
        if not ln or ln.startswith("#"):
            continue
        if ln.startswith("<<") and ln.endswith(">>"):
            spec, _, why = ln[2:-2].partition("|")
            toks = spec.split()
            args, o = _opts(toks[1:])
            it = Item("marker", i, action=toks[0], args=args, opts=o, text=why.strip())
            if it.action == "start":
                if o.get("kind") not in MOMENT_KINDS or args[0] in seen:
                    raise ScriptError(f"line {i}: bad kind or duplicate moment {args[0]}")
                seen.add(args[0])
                open_ids.add(args[0])
            elif it.action == "end":
                if args[0] not in open_ids:
                    raise ScriptError(f"line {i}: end without start: {args[0]}")
                open_ids.discard(args[0])
            elif it.action not in ("hook", "payoff", "clear", "mark"):
                raise ScriptError(f"line {i}: unknown marker {it.action}")
            s.items.append(it)
        elif ln.startswith("* "):
            act, _, rest = ln[2:].partition(" ")
            if act == "term":                                   # terminal text is verbatim
                mode, _, txt = rest.partition(" ")
                s.items.append(Item("action", i, action="term", args=[mode], text=txt))
            else:
                args, o = _opts(rest.split())
                s.items.append(Item("action", i, action=act, args=args, opts=o))
        else:
            m = SAY.match(ln)
            if not m or m[1] not in s.speakers:
                raise ScriptError(f"line {i}: cannot parse: {ln[:60]}")
            _, o = _opts([x.strip() for x in (m[2] or "").split(",") if x.strip()])
            s.items.append(Item("say", i, speaker=m[1], text=m[3], opts=o))
    if open_ids:
        raise ScriptError(f"moments never closed: {sorted(open_ids)}")
    return s


def load(path: str | Path) -> Script:
    return parse(Path(path).read_text(encoding="utf-8"))

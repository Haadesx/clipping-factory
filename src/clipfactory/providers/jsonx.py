"""Get the JSON answer out of what a model said, without guessing at missing parts."""
from __future__ import annotations

import json
import re
from typing import Any

_FENCE = re.compile(r"```[ \t]*(?:json|JSON|jsonc)?[ \t]*\r?\n(.*?)```", re.S)
_OPEN = re.compile(r"\s*<(think|thinking|reasoning)>", re.I)
_CLOSE = re.compile(r"</(?:think|thinking|reasoning)>", re.I)
_START = re.compile(r"[{\[]")
_MAX_MISSES = 50                                         # a wall of braces must not cost minutes


class NoJson(ValueError):
    pass


def strip_thinking(text: str) -> str:
    """Drop a leading reasoning block. Some templates open the tag in the prompt, so only the closing one shows up."""
    if m := _OPEN.match(text):
        end = _CLOSE.search(text, m.end())
        return text[end.end():] if end else ""           # never closed: the answer never started
    if end := _CLOSE.search(text):
        before = text[:end.start()]
        try:
            _parse(before.strip())
        except ValueError:
            if not _inside_string(text, end.start()):
                return text[end.end():]
    return text


def extract_json(text: str) -> Any:
    """The whole text, else the last valid fenced block, else the largest object or list in the prose."""
    text = strip_thinking(text).strip().removeprefix("\ufeff")
    if not text:
        raise NoJson("the reply was empty")
    try:
        return _parse(text)
    except ValueError:
        pass
    for block in reversed(_FENCE.findall(text)):
        try:
            return _parse(block.strip())
        except ValueError:
            continue
    best: tuple[int, Any] | None = None
    at = misses = 0
    while misses < _MAX_MISSES and (m := _START.search(text, at)) is not None:
        found = _raw(text, m.start())
        if found is None:
            at, misses = m.end(), misses + 1
            continue
        value, end = found
        if (isinstance(value, dict) or any(isinstance(v, dict) for v in value)) and (best is None or end - m.start() > best[0]):
            best = (end - m.start(), value)
        at = end
    if best is None:
        raise NoJson("the reply held no complete JSON object")
    return best[1]


def _nan(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


_DECODER = json.JSONDecoder(strict=False, parse_constant=_nan)   # strict=False: raw newlines inside strings


def _parse(text: str) -> Any:
    try:
        value = _DECODER.decode(text)
    except ValueError:
        value = _DECODER.decode(_no_trailing_commas(text))
    if not isinstance(value, (dict, list)):
        raise ValueError("not an object or list")
    return value


def _raw(text: str, start: int) -> tuple[Any, int] | None:
    try:
        return _DECODER.raw_decode(text, start)
    except ValueError:
        end = _matching(text, start)
        if end is None:
            return None
        try:
            return _DECODER.decode(_no_trailing_commas(text[start:end])), end
        except ValueError:
            return None


def _tokens(text: str, start: int = 0) -> list[tuple[int, str]]:
    """Structural characters outside strings."""
    out, i, quoted = [], start, False
    while i < len(text):
        ch = text[i]
        if quoted:
            if ch == "\\":
                i += 1
            elif ch == '"':
                quoted = False
        elif ch == '"':
            quoted = True
        elif not ch.isspace():
            out.append((i, ch))
        i += 1
    return out


def _matching(text: str, start: int) -> int | None:
    depth = 0
    for i, ch in _tokens(text, start):
        if ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0:
                return i + 1
    return None


def _no_trailing_commas(text: str) -> str:
    toks = _tokens(text)
    drop = {i for (i, ch), (j, nxt) in zip(toks, toks[1:], strict=False) if ch == "," and nxt in "}]" and '"' not in text[i:j]}
    return "".join(ch for i, ch in enumerate(text) if i not in drop) if drop else text


def _inside_string(text: str, at: int) -> bool:
    start = text.find("{")
    if start < 0 or start > at:
        return False
    found = _raw(text, start)
    return found is not None and found[1] > at

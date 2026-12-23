"""From sentence numbers to seconds: whole sentences, a breath in front, and air after the payoff or the laugh."""
from __future__ import annotations

from collections.abc import Sequence
from math import ceil

from ..core.models import Analysis
from .config import SelectConfig
from .sentences import Sentence

LAUGH = 0.5
LAUGH_WAIT_S = 1.2                                       # a laugh that begins this soon after the line belongs to it
LAUGH_MOST_S = 3.0


def laugh_end(analysis: Analysis | None, t: float, limit: float) -> float | None:
    """When the laughter that answers the line ending at ``t`` is over. The detector is a heuristic."""
    s = analysis.signal("laughter") if analysis else None
    if s is None:
        return None
    i, n = ceil(t / s.hop_s), len(s.values)
    while i < n and i * s.hop_s <= t + LAUGH_WAIT_S and s.values[i] <= LAUGH:
        i += 1
    if i >= n or s.values[i] <= LAUGH:
        return None
    while i < n and s.values[i] > LAUGH and i * s.hop_s < limit:
        i += 1
    return min(i * s.hop_s, limit)


def snap(sentences: Sequence[Sentence], first: int, last: int, analysis: Analysis | None, cfg: SelectConfig, duration_s: float) -> tuple[float, float]:
    """Start and end in seconds. The next person's first word is never let in, so quick talk gets less air than ``tail_s``."""
    a, b = sentences[first], sentences[last]
    before = max((s.end for s in sentences[max(0, first - 3):first]), default=0.0)
    after = sentences[last + 1].start if last + 1 < len(sentences) else duration_s
    start = max(0.0, a.start - cfg.lead_s, min(a.start, (before + a.start) / 2))
    end = b.end
    laugh = laugh_end(analysis, b.end, b.end + LAUGH_MOST_S)
    if laugh is not None and laugh < after:
        end = max(end, laugh)
    end = min(end + cfg.tail_s, max(b.end, after - 0.03), max(b.end, duration_s))
    return round(start, 3), round(min(end, duration_s) if duration_s > start else end, 3)

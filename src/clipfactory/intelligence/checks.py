"""Checks on model answers that ``config/tasks.yaml`` names. Problems are written for the model to act on."""
from __future__ import annotations

from ..providers.schemas import Picks, SelectIn


def known_sentences(output: Picks, variables: SelectIn) -> list[str]:
    known, out = set(variables.sentence_ids), []
    for n, p in enumerate(output.picks, 1):
        ids = {"hook_sid": p.hook_sid, "payoff_sid": p.payoff_sid, "end_sid": p.end_sid}
        if missing := [f"{k} {v}" for k, v in ids.items() if v not in known]:
            out.append(f"pick {n}: {missing[0]} is not a line in the text; use the numbers in square brackets")
        elif not p.hook_sid <= p.payoff_sid <= p.end_sid:
            out.append(f"pick {n}: the order must be hook_sid, then payoff_sid, then end_sid")
    return out

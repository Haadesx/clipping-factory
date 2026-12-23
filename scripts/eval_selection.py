#!/usr/bin/env python3
"""Measure the clip selectors, and any configured model, on the long fixtures.

    python scripts/eval_selection.py                          # code alone, the recorded baseline, and the naive baselines
    python scripts/eval_selection.py --route rig-qwen4        # the same with a model from the config file; writes its score
    python scripts/eval_selection.py --simulate               # the recorded answers, damaged in five ways

--route asks the model named in the config (--config, $CLIPFACTORY_CONFIG, else config/clipfactory.example.yaml), without
falling back to another one, and writes what it scored to <data_dir>/evals/models.yaml for the router's min_eval check.
Tune on --split dev. Look at holdout once, when nothing will change any more.

Needs no media: transcripts (real speech recognition) and sound signals of the six videos are in
tests/fixtures/replay/selection/inputs. ``--build-inputs CACHE_DIR`` makes them again from a full analysis.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import random
import statistics
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts" / "fixtures"), str(ROOT / "src")]

import baselines  # noqa: E402
from evaluate import IOU, iou, is_decoy, lacks_context, score_video, summarise  # noqa: E402
from loader import Truth, load_all  # noqa: E402

from clipfactory.core.artifacts import atomic_write  # noqa: E402
from clipfactory.core.config import Config, ReplayProvider  # noqa: E402
from clipfactory.core.db import Store  # noqa: E402
from clipfactory.core.models import Analysis, Source, Transcript, load  # noqa: E402
from clipfactory.intelligence import SelectConfig, Selection, evals, select_detailed  # noqa: E402
from clipfactory.providers import LLM  # noqa: E402
from clipfactory.providers.base import ChatRequest, ChatResult, ProviderError  # noqa: E402
from clipfactory.providers.replay import Replay  # noqa: E402

REPLAY = ROOT / "tests" / "fixtures" / "replay" / "selection"
STRONG = "dev-strong-baseline"
SELECTORS = ("deterministic", "single_llm", "hybrid")
METRICS = ("precision", "recall", "ndcg", "decoy_rate", "context_rate")
SEEDS = 5                                                # draws of each simulated failure
KEEP = ("loudness", "excitement", "laughter", "speech_rate", "motion")


# ---------------------------------------------------------------------- inputs
@dataclass(frozen=True)
class Video:
    truth: Truth
    source: Source
    transcript: Transcript
    analysis: Analysis


def build_inputs(cache: Path, out: Path = REPLAY / "inputs") -> None:
    """Keep what selection reads: no faces, no paths. ``cache`` holds <id>.{source,transcript,analysis}.json."""
    out.mkdir(parents=True, exist_ok=True)
    for file in sorted(cache.glob("*.analysis.json")):
        vid = file.name.split(".")[0]
        source = json.loads((cache / f"{vid}.source.json").read_text()) | {"path": f"{vid}.mp4"}
        a = json.loads(file.read_text())
        a |= {"tracks": [], "shots": [], "regions": [], "turns": [], "signals": [s | {"values": [round(v, 2) for v in s["values"]]} for s in a["signals"] if s["name"] in KEEP]}
        data = {"source": source, "transcript": json.loads((cache / f"{vid}.transcript.json").read_text()), "analysis": a}
        (out / f"{vid}.json.gz").write_bytes(gzip.compress(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode(), 9, mtime=0))


def videos(split: str | None = None, inputs: Path = REPLAY / "inputs") -> list[Video]:
    out = []
    for t in load_all(split=split):
        d = {k: json.dumps(v) for k, v in json.loads(gzip.decompress((inputs / f"{t.id}.json.gz").read_bytes())).items()}
        out.append(Video(t, load(Source, d["source"]), load(Transcript, d["transcript"]), load(Analysis, d["analysis"])))
    return out


# ---------------------------------------------------------------------- models
def only(cfg: Config, alias: str) -> Config:
    """The config with one model behind both tasks, no fallback, and no old score that would keep it from being asked."""
    if alias not in cfg.llm.models:
        raise SystemExit(f"'{alias}' is not under llm.models; there is: {', '.join(cfg.llm.models)}")
    models = cfg.llm.models | {alias: cfg.llm.models[alias].model_copy(update={"evals": {}})}
    return cfg.model_copy(update={"llm": cfg.llm.model_copy(update={
        "models": models, "routes": {"select_moments": [alias, "none"], "compare_moments": [alias, "none"]}})})


def strong_config(replay: Path = REPLAY) -> Config:
    """The recorded answers of the development baseline, behind the ordinary replay provider."""
    base = Config.model_validate({"llm": {
        "tasks_file": str(ROOT / "config" / "tasks.yaml"), "breaker": {"failures": 1_000_000},
        "providers": {"recorded": {"kind": "replay", "dir": str(replay), "max_parallel": 1}},
        "models": {STRONG: {"provider": "recorded", "model": STRONG, "context": 1_000_000, "billing": "subscription"}}}})
    return only(base, STRONG)


class Damaged(Replay):
    """SIMULATION of a weak model: the recorded answers, spoiled. It says nothing about any real model."""

    def __init__(self, kind: str, replay: Path, seed: int) -> None:
        super().__init__("recorded", ReplayProvider(kind="replay", dir=replay))
        self.kind, self.rng = kind, random.Random(seed)

    def chat(self, request: ChatRequest) -> ChatResult:
        first = ChatRequest(**{**asdict(request), "images": request.images, "messages": request.messages[:2]})   # a repair turn: the same question
        rng = self.rng
        try:
            answer = json.loads(super().chat(first).text)
        except ProviderError:
            if request.task != "compare_moments":
                raise
            # Other picks make other pairs, which were never recorded. The simulated judge then guesses.
            answer = {"problem_a": "none", "problem_b": "none", "winner": rng.choice("AB"), "why": "guess"}
        text = json.dumps(answer)
        if self.kind == "invalid_json" and rng.random() < 0.5:
            text = text[: len(text) // 2]
        elif self.kind == "half_dropped" and rng.random() < 0.5:
            raise ProviderError("unavailable", "simulated outage")
        elif request.task == "select_moments":
            ids = [int(line[1:line.index("]")]) for line in request.messages[1]["content"].splitlines() if line.startswith("[") and "]" in line]
            if self.kind == "missing_ids":
                for p in answer["picks"]:
                    if rng.random() < 0.5:
                        p[rng.choice(["hook_sid", "end_sid"])] = max(ids) + rng.randint(1, 40)
            elif self.kind == "clustered":
                for p in answer["picks"]:
                    p["strength"], p["needs_context"] = 4, "no"
                rng.shuffle(answer["picks"])
            elif self.kind == "random_picks":
                answer["picks"] = [{"hook_sid": a, "payoff_sid": a + n, "end_sid": a + n, "needs_context": "no", "kind": "other", "strength": rng.randint(3, 5),
                                    "title": "x", "why": "x"} for _ in range(4) for n in [rng.randint(6, 16)] for a in [rng.choice(ids[:-n] or ids[:1])]]
            text = json.dumps(answer)
        elif self.kind in ("clustered", "random_picks"):
            text = json.dumps(answer | {"winner": "A" if self.kind == "clustered" else rng.choice("AB"), "problem_a": "none", "problem_b": "none"})
        return ChatResult(text=text, reported_model=f"simulated:{self.kind}")


DAMAGE = {"invalid_json": "half of all replies cut in the middle", "missing_ids": "half of the picks name a line that does not exist",
          "clustered": "every pick strength 4, order shuffled, never needs context; the judge always answers A",
          "random_picks": "random stretches; the judge flips a coin", "half_dropped": "half of all requests fail"}


class Missing(Replay):
    """Collects the prompts that have no recorded answer yet."""

    def __init__(self, replay: Path) -> None:
        super().__init__("recorded", ReplayProvider(kind="replay", dir=replay))
        self.requests: dict[str, ChatRequest] = {}

    def chat(self, request: ChatRequest) -> ChatResult:
        try:
            return super().chat(request)
        except ProviderError:
            self.requests[self.key(request)] = request
            raise


# ---------------------------------------------------------------------- running and scoring
@dataclass
class Run:
    name: str
    rows: list[dict[str, Any]] = field(default_factory=list)
    selections: list[Selection] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


def run(name: str, vs: Sequence[Video], selector: str, k: int, llm: LLM | None = None, settings: Mapping[str, Any] | None = None) -> Run:
    out, t0 = Run(name), time.monotonic()
    first = _last_row(llm)
    for v in vs:
        sel = select_detailed(v.transcript, v.analysis, v.source, SelectConfig.of({**(settings or {}), "selector": selector}), llm, k)
        out.selections.append(sel)
        out.rows.append(score_video(v.truth, sel.chosen, k))
    out.stats = _stats(out, vs, llm, first, time.monotonic() - t0)
    return out


def _last_row(llm: LLM | None) -> int:
    return llm.store.conn.execute("SELECT coalesce(max(rowid), 0) FROM llm_usage").fetchone()[0] if llm else 0


def _stats(r: Run, vs: Sequence[Video], llm: LLM | None, first: int, wall: float) -> dict[str, Any]:
    ss, hours = r.selections, sum(v.source.duration_s for v in vs) / 3600
    asked = sum(s.windows + s.comparisons_asked for s in ss)
    answered = sum(s.windows - s.failed_windows + s.comparisons for s in ss)
    read = sum(s.windows - s.failed_windows for s in ss)
    out: dict[str, Any] = {"wall_s_per_source_hour": round(wall / hours, 1), "degraded_videos": sum(bool(s.degraded) for s in ss)}
    if not asked or llm is None:
        return out
    rows = llm.store.conn.execute("SELECT prompt_tokens, completion_tokens, cost_micros, wall_s, tokens_estimated FROM llm_usage WHERE rowid > ?", (first,)).fetchall()
    right = [_agrees(j, v.truth) for v, s in zip(vs, ss, strict=True) for j in s.judged]
    right = [x for x in right if x is not None]
    return out | {
        "calls": asked, "requests": len(rows), "valid_json_first_try": round(sum(not u.repaired for s in ss for u in s.usage) / asked, 3),
        "valid_json": round(answered / asked, 3), "null_rate": round(sum(s.empty_windows for s in ss) / read, 3) if read else None,
        "prompt_tokens": sum(x[0] for x in rows), "completion_tokens": sum(x[1] for x in rows), "tokens_estimated": any(x[4] for x in rows),
        "usd": round(sum(x[2] for x in rows) / 1e6, 6), "usd_per_source_hour": round(sum(x[2] for x in rows) / 1e6 / hours, 6),
        "model_s_per_source_hour": round(sum(x[3] for x in rows) / hours, 1),
        "judge_agreement": round(statistics.fmean(right), 3) if right else None, "judge_pairs_scored": len(right),
        "order_flip_rate": round(sum(s.order_flips for s in ss) / pairs, 3) if (pairs := sum(s.comparisons // 2 for s in ss)) else None}


def _agrees(judged: tuple[Any, Any, float], t: Truth) -> float | None:
    """1 when the judge preferred the clip the labels rate higher, 0.5 for a tie, None when the labels rate them alike."""
    def value(c: tuple[float, float]) -> int:
        best = max(t.wanted, key=lambda m: iou(c, (m.start, m.end)))
        if lacks_context(c, t):
            return -1
        return best.strength if iou(c, (best.start, best.end)) >= IOU else -1 if is_decoy(c, t) else 0
    a, b, share = value(judged[0]), value(judged[1]), judged[2]
    return None if a == b else share if a > b else 1 - share


def interval(rows: Sequence[Mapping[str, Any]], metric: str, draws: int = 2000) -> tuple[float, float]:
    """95% percentile bootstrap over videos."""
    rng, x = random.Random(0), [r[metric] for r in rows]
    means = sorted(statistics.fmean(rng.choices(x, k=len(x))) for _ in range(draws))
    return round(means[int(0.025 * draws)], 3), round(means[int(0.975 * draws) - 1], 3)


def naive(vs: Sequence[Video], k: int) -> list[Run]:
    ts = [v.truth for v in vs]
    many = [[score_video(t, baselines.random_windows(t, k, s), k) for t in ts] for s in range(200)]
    rows = [{**many[0][i], **{m: statistics.fmean(r[i][m] for r in many) for m in METRICS}, "start_errs": [x for r in many for x in r[i]["start_errs"]],
             "end_errs": [x for r in many for x in r[i]["end_errs"]], "payoff_kept": [x for r in many for x in r[i]["payoff_kept"]]} for i in range(len(ts))]
    loud = [baselines.loudest_windows(v.truth, k, v.analysis.signal("loudness").values, hop=v.analysis.signal("loudness").hop_s) for v in vs]   # type: ignore[union-attr]
    return [Run("random (x200)", rows), Run("uniform chunks", [score_video(t, baselines.uniform_chunks(t, k), k) for t in ts]),
            Run("loudest windows", [score_video(t, c, k) for t, c in zip(ts, loud, strict=True)])]


# ---------------------------------------------------------------------- reports
def report(runs: Sequence[Run], k: int, split: str, notes: Sequence[str]) -> tuple[dict[str, Any], str]:
    data: dict[str, Any] = {"made_at": datetime.now(UTC).isoformat(timespec="seconds"), "k": k, "split": split, "videos": len(runs[0].rows), "notes": list(notes), "runs": {}}
    lines = [f"# Clip selection on the {split} fixtures, k = {k}", "", *(f"- {n}" for n in notes), "",
             "Interval: 95% bootstrap over videos. With this few videos it is wide and still too optimistic.", "",
             "| Selector | P@k | R@k | nDCG [interval] | Decoys | Context risk | Start err s | End err s | Payoff kept |", "|---|---|---|---|---|---|---|---|---|"]
    f = lambda x: "-" if x is None else f"{x:.2f}"  # noqa: E731
    for r in runs:
        s = summarise(r.rows)
        ci = {m: interval(r.rows, m) for m in METRICS}
        data["runs"][r.name] = {"summary": s, "interval": ci, "stats": r.stats, "videos": [{m: x[m] for m in ("video", *METRICS, "returned", "matched", "matched_ids")} for x in r.rows],
                                "picked": [[[c.start, c.end] for c in sel.chosen] for sel in r.selections], "degraded": [sel.degraded for sel in r.selections]}
        lines.append(f"| {r.name} | {f(s['precision'])} | {f(s['recall'])} | {f(s['ndcg'])} [{ci['ndcg'][0]:.2f}, {ci['ndcg'][1]:.2f}] | {f(s['decoy_rate'])} | "
                     f"{f(s['context_rate'])} | {f(s['start_err_s'])} | {f(s['end_err_s'])} | {f(s['payoff_kept'])} |")
    asked = [r for r in runs if r.stats.get("calls")]
    if asked:
        lines += ["", "| Selector | Calls | Valid JSON, first try | Valid in the end | Empty windows | Tokens in / out | USD per source hour | Model s per source hour | Judge agrees with labels | Winner flips with order |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        for r in asked:
            s = r.stats
            lines.append(f"| {r.name} | {s['calls']} | {f(s['valid_json_first_try'])} | {f(s['valid_json'])} | {f(s['null_rate'])} | {s['prompt_tokens']} / {s['completion_tokens']}"
                         f"{' (estimated)' if s['tokens_estimated'] else ''} | {s['usd_per_source_hour']:.4f} | {s['model_s_per_source_hour']} | "
                         f"{f(s['judge_agreement'])} (n={s['judge_pairs_scored']}) | {f(s['order_flip_rate'])} |")
    lines += ["", "nDCG per video", "", "| Selector | " + " | ".join(x["video"] for x in runs[0].rows) + " |", "|---|" + "---|" * len(runs[0].rows)]
    lines += [f"| {r.name} | " + " | ".join(f(x["ndcg"]) for x in r.rows) + " |" for r in runs]
    return data, "\n".join(lines) + "\n"


def scores(single: Run, hybrid: Run | None) -> dict[str, float]:
    """The numbers for the min_eval check. select_moments: nDCG of the model's own picks. compare_moments: agreement with
    the labels over the pairs they rank differently (0.5 is a coin), times the share of comparisons that were answered."""
    out = {"select_moments": summarise(single.rows)["ndcg"]}
    if hybrid and hybrid.stats.get("judge_agreement") is not None:
        done, asked = (sum(getattr(s, a) for s in hybrid.selections) for a in ("comparisons", "comparisons_asked"))
        out["compare_moments"] = hybrid.stats["judge_agreement"] * done / asked
    return out


def import_answers(file: Path, replay: Path = REPLAY) -> int:
    """{key: {task, about, answer}} -> one recording each, without the prompt (``--export-prompts`` writes that)."""
    data = json.loads(file.read_text(encoding="utf-8"))
    for key, row in data.items():
        result = asdict(ChatResult(text=json.dumps(row["answer"], ensure_ascii=False), reported_model=STRONG))
        atomic_write(replay / row["task"] / f"{key[:32]}.json", json.dumps({"request": {"task": row["task"], "model": STRONG, "about": row["about"]}, "result": result}, indent=1, ensure_ascii=False))
    return len(data)


def export_missing(vs: Sequence[Video], k: int, out: Path) -> int:
    n = 0
    with tempfile.TemporaryDirectory() as tmp, Store(Path(tmp) / "e.db") as store:
        for v in vs:
            llm = LLM(strong_config(), store, sleep=lambda _: None)
            llm._adapters["recorded"] = missing = Missing(REPLAY)
            select_detailed(v.transcript, v.analysis, v.source, {"selector": "hybrid"}, llm, k)
            for i, (key, r) in enumerate(missing.requests.items()):
                atomic_write(out / f"{v.truth.id}.{r.task}.{i:03d}.json", json.dumps({"key": key, "task": r.task, "messages": r.messages}, indent=1, ensure_ascii=False))
                n += 1
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--route", help="a model alias from the config")
    ap.add_argument("--config", type=Path)
    ap.add_argument("--selector", choices=SELECTORS, action="append", help="default: all three")
    ap.add_argument("--split", choices=["dev", "holdout", "all"], default="dev")
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--set", action="append", default=[], metavar="NAME=JSON", help="change a stages.select setting for this run")
    ap.add_argument("--simulate", action="store_true")
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "eval" / "selection")
    ap.add_argument("--evals", type=Path, help="default: <data_dir>/evals/models.yaml")
    ap.add_argument("--no-write-evals", action="store_true")
    ap.add_argument("--build-inputs", type=Path)
    ap.add_argument("--export-prompts", type=Path, help="write the prompts that have no recorded answer, and stop")
    ap.add_argument("--import-answers", type=Path)
    a = ap.parse_args(argv)
    if a.build_inputs:
        build_inputs(a.build_inputs)
        return 0
    if a.import_answers:
        print(import_answers(a.import_answers), "answers recorded")
        return 0
    vs = videos(None if a.split == "all" else a.split)
    if a.export_prompts:
        print(export_missing(vs, a.k, a.export_prompts), "prompts without an answer")
        return 0
    settings = {name: json.loads(value) for name, _, value in (s.partition("=") for s in a.set)}
    wanted, runs = a.selector or list(SELECTORS), naive(vs, a.k)
    notes = ["Synthetic recordings; scripts and labels were written by one family of language models. Read the scores as an upper bound for real footage."]
    if "deterministic" in wanted:
        runs.append(run("deterministic", vs, "deterministic", a.k, settings=settings))
    with tempfile.TemporaryDirectory() as tmp, Store(Path(tmp) / "eval.db") as store:       # its own usage table; the config's daily budget holds inside this run
        quiet: Callable[[float], None] = lambda _: None  # noqa: E731
        cfg, failed = None, False
        if a.route and a.route != STRONG:
            cfg = Config.load(a.config or (None if _env_config() else ROOT / "config" / "clipfactory.example.yaml"))
            llm, label = LLM(only(cfg, a.route), store), a.route
        else:
            llm, label = LLM(strong_config(), store, sleep=quiet), STRONG
            notes.append(f"`{STRONG}`: prompts answered by the large model that developed this code, played back. A ceiling to compare with, not a cheap model's result. See docs/SELECTION.md.")
        asked = {s: run(f"{s} / {label}", vs, s, a.k, llm, settings) for s in ("single_llm", "hybrid") if s in wanted}
        runs += asked.values()
        if a.simulate:
            notes += [f"SIMULATION {kind}: {what}" for kind, what in DAMAGE.items()]
            for kind in DAMAGE:
                for s in asked:
                    many = []
                    for seed in range(SEEDS):
                        bad = LLM(strong_config(), store, sleep=quiet)
                        bad._adapters["recorded"] = Damaged(kind, REPLAY, int(hashlib.sha256(f"{kind}{seed}".encode()).hexdigest()[:8], 16))
                        many.append(run("", vs, s, a.k, bad, settings))
                    runs.append(_pooled(f"SIMULATED {kind} / {s}", many))
        data, text = report(runs, a.k, a.split, notes)
        if cfg is not None and "single_llm" in asked:
            measured = scores(asked["single_llm"], asked.get("hybrid"))
            data["evals"] = {label: measured}
            answered = asked["single_llm"].stats["valid_json"]
            if answered == 0:
                failed = True
                text += f"\nNothing was written for the router: '{label}' answered no request ({'; '.join(asked['single_llm'].selections[0].degraded)[:300]}).\n"
            elif not a.no_write_evals:
                file = evals.write(a.evals or evals.evals_file(cfg), label, measured, note={"split": a.split, "k": a.k, "videos": len(vs), "valid_json": answered})
                text += f"\nWritten for the router's min_eval check: {json.dumps(measured)}, in {file.name}\n"
                print("scores for the router:", file)
        stem = f"{a.split}-{label}{'-simulated' if a.simulate else ''}"
        atomic_write(a.out / f"{stem}.json", json.dumps(data, indent=1))
        atomic_write(a.out / f"{stem}.md", text)
        print(text)
        print("files:", a.out / stem, ".json .md")
    return int(failed)


def _env_config() -> bool:
    import os
    return bool(os.environ.get("CLIPFACTORY_CONFIG"))


def _pooled(name: str, many: Sequence[Run]) -> Run:
    """Several seeds of one simulation as one row: means of the rates, all boundary errors together."""
    rows = [{**many[0].rows[i], **{m: statistics.fmean(r.rows[i][m] for r in many) for m in METRICS},
             **{e: [x for r in many for x in r.rows[i][e]] for e in ("start_errs", "end_errs", "payoff_kept")}} for i in range(len(many[0].rows))]
    stats = {key: round(statistics.fmean(v), 3) if (v := [r.stats[key] for r in many if isinstance(r.stats.get(key), (int, float))]) else None for key in many[0].stats}
    return Run(name, rows, many[0].selections, stats)


if __name__ == "__main__":
    raise SystemExit(main())

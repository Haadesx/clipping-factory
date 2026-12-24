# Clip selection

`clipfactory.intelligence.select(transcript, analysis, source, cfg, llm=None, k=3) -> list[Candidate]`, best first.
`select_detailed` returns the same plus what was vetoed and why, usage, and what went wrong.

## Selectors
`stages.select.selector` in the config file:

| Name | How | Model calls for 9 minutes |
|---|---|---|
| `deterministic` | word lists, pauses, loudness | 0 |
| `single_llm` (default) | a model reads numbered sentences and points at moments | about 5 |
| `hybrid` | the same picks and three found by code; a model compares pairs in both orders; places are fused | about 35 |

- **A model returns sentence numbers, closed choices and short text.** The code turns numbers into seconds: whole sentences, 0.15 s
  in front, 0.3-0.8 s after the payoff or the laugh, less when somebody speaks sooner.
- **Windows** hold at most 60 sentences and 9.5 minutes, and overlap by 60 s. In quick talk 60 sentences are only 2-4 minutes,
  so the sentence limit decides, not the clock. "None" is a valid answer, and when every window says so nothing is returned.
- **A wrong answer** goes back once for repair. After that code covers the stretch nobody read, or the whole recording,
  and `Candidate.degraded` says what was missing.
- **Vetoes** stand outside the score: `needs_context`, `context_risk`, `advert`, `accuses_private_person`, `too_short`, `too_long`,
  `duplicate`. The judge can veto when it names the same problem in 60% of a clip's comparisons, at least twice.
  The word-list vetoes stopped 0 of the 31 wanted fixture moments.
- **Fewer than `k` clips** is a normal result. Vetoed clips are never used to fill up.
- **A score is a place in one recording's list.** It is not a forecast of views.

Signals and what they count are listed in `signals.NAMES`. One that cannot be measured is `None` and takes its weight out; it is
never 0. Laughter is a heuristic detector and may miss or invent laughs.

## Results
Long fixtures, k = 5, transcripts from the shipped speech recogniser with its errors and speaker mix-ups.
Weights were set on dev. Holdout was run after the code and prompts were frozen (commit "frozen before looking at holdout"), once;
the deterministic row was repeated after a change for speed, with the same numbers.
Interval: 95% bootstrap over **three** videos, so it is only a rough hint. One moment is worth about 0.05.

| Selector | dev P / R | dev nDCG | dev decoys | dev context risk | holdout P / R | holdout nDCG | holdout decoys | holdout context risk |
|---|---|---|---|---|---|---|---|---|
| random (200 draws) | 0.24 / 0.24 | 0.21 | 0.29 | 0.11 | 0.22 / 0.21 | 0.20 | 0.31 | 0.12 |
| uniform chunks | 0.27 / 0.27 | 0.19 | 0.33 | 0.07 | 0.13 / 0.13 | 0.04 | 0.47 | 0.13 |
| loudest windows | 0.40 / 0.40 | 0.31 | 0.27 | 0.07 | 0.33 / 0.31 | 0.20 | 0.33 | 0.07 |
| deterministic | 0.60 / 0.60 | 0.55 [0.32, 0.75] | 0.27 | 0.07 | 0.40 / 0.39 | 0.38 [0.13, 0.58] | 0.33 | 0.13 |
| single_llm, `dev-strong-baseline` | 0.93 / 0.93 | 0.92 [0.90, 0.97] | 0.07 | 0.00 | 1.00 / 0.94 | 0.87 [0.83, 0.90] | 0.00 | 0.00 |
| hybrid, `dev-strong-baseline` | 1.00 / 1.00 | 0.96 [0.90, 1.00] | 0.00 | 0.00 | 1.00 / 0.94 | 0.89 [0.81, 0.96] | 0.00 | 0.00 |

Clips of the strong baseline start 0.15 s from the labelled hook (median) and end 3.5-3.9 s from the labelled payoff, mostly later,
because a reaction was kept. Deterministic clips are 6 s off at the start and 5-10 s at the end: usable as a hint, not as a cut.

**Why `single_llm` is the default.** The rule in ADR 0002 was that the hybrid ships only if it beats simpler selectors. It gained one moment on dev, after
sixteen settings of its weights had been tried, and 0.02 on holdout, where it won one video and lost another; at k = 3 it gained nothing on
dev and lost 0.01 on holdout. It asks seven to nine times as many questions for about five times the tokens. That is not a win.
Fusing the code's own ranking into the hybrid made it worse on dev, so its weight there is 0.
One limit of this test: selector and judge were the same mind here, so the judge had little to add. With a cheap selector and
another judge this may turn out differently. Measure it (below); change the setting only if hybrid wins on most videos.

### `dev-strong-baseline` is not a cheap model
No model could be reached while this was built. The large model that wrote this code answered the exact prompts itself, and the answers are played
back through the ordinary replay provider. Read it as a ceiling.
- It had **not** opened a script or truth file, for any video, before answering, or since. It **had** read `docs/FIXTURES.md`, which gives the kinds and strengths of
  the wanted moments per video, says that each video has four decoys and of what kinds, and gives away the riot story in `talk_calendar` as `context_risk`.
  It knew the dev scores before it compared clips and before it answered the holdout prompts.
- It read each recording from start to end once and then answered window by window; a real model sees one window.
- Comparisons were filled in from one grade per clip, given after reading all clips of the split. So they never contradict each other
  (0% of winners flip with the order), which no model asked pair by pair achieves.
- The same family of models wrote the fixtures, their labels and these answers.

### Damaged answers (simulation)
The recorded answers, spoiled on purpose; five draws, dev. **These rows describe no real model.** Other picks make other pairs, which have no
recording; there the simulated judge guesses, which is unkind to the hybrid.

| What was done | single_llm P / nDCG | hybrid P / nDCG |
|---|---|---|
| nothing | 0.93 / 0.92 | 1.00 / 0.96 |
| half of all replies cut in the middle | 0.84 / 0.83 | 0.77 / 0.77 |
| half of the picks name a line that does not exist | 0.73 / 0.78 | 0.68 / 0.64 |
| all strengths equal, order shuffled; the judge always says A | 0.85 / 0.81 | 0.84 / 0.79 |
| half of all requests fail | 0.80 / 0.79 | 0.79 / 0.75 |
| random stretches; the judge flips a coin | 0.24 / 0.19 | 0.28 / 0.30 |

Broken format costs a little, because code fills the gaps. Bad judgement in good format costs everything: random picks are worse than
no model (0.55). Nothing in the pipeline can see that at run time, which is what the measured score below is for.

## Measuring a model
```
python scripts/eval_selection.py --route rig-qwen4            # dev; needs the model's address and key in the environment
python scripts/eval_selection.py --route rig-qwen4 --split holdout --no-write-evals    # once, at the end
```
It needs no video files. The alias comes from `--config`, `$CLIPFACTORY_CONFIG` or the example config. The model is asked alone, without fallback.
Reports go to `build/eval/selection/` as JSON and Markdown: precision, recall, nDCG, decoys, context risk, edge errors, valid JSON, empty windows,
tokens, cost, time, the judge's agreement with the labels and how often its winner flips with the order. Exit code 1: the model answered nothing.

It writes two numbers to `<data_dir>/evals/models.yaml`, in the shape of the config file:
- `select_moments`: nDCG of the model's own picks. The task's `min_eval` is 0.55, what code alone scores on dev.
- `compare_moments`: share of pairs it orders like the labels, times the share it answered. `min_eval` is 0.6; a coin gets 0.5.

The router reads scores from its config, so whoever builds `LLM` must pass the file on:
`LLM(clipfactory.intelligence.evals.with_measured(cfg), store)`. Or paste the block into clipfactory.yaml. A model below the line is skipped.

Size of the job per hour of footage, estimated from the length of the prompts: `single_llm` 61,000 tokens in and 4,300 out, `hybrid` 274,000 and 10,300.
At the DeepSeek prices in the example config that is about 0.01 and 0.05 USD.

## Learning from people
`learning.learn(pairs)` fits the deterministic weights to choices between two clips (`from_preferences`, blind ones only) and to approvals against
rejections in the same recording (`from_reviews`). It is a Bradley-Terry model pulled towards the current weights. It refuses below 100 pairs or
5 recordings, and it refuses weights that do not predict the pairs of held-out recordings better than the current ones.
`edges_from_trims` moves the air at the edges halfway once 20 people-made trims agree. Neither changes a setting by itself.
Reasons are counted and reported; they do not move weights. Tested on made-up preferences only: there are no real ones yet.

## Recording again
A change to a prompt, a schema, the windows, the signals or the pairing changes the requests, and the recorded answers no longer fit
(`test_every_prompt_has_its_recorded_answer` says so).
```
python scripts/eval_selection.py --split dev --export-prompts DIR       # first the select prompts, after importing those the comparisons
python scripts/eval_selection.py --import-answers answers.json          # {key: {task, about, answer}}
python scripts/eval_selection.py --build-inputs CACHE_DIR               # transcripts and signals, from a new analysis
```

## Known limits
- Six synthetic recordings with planted, cleanly bounded moments. Real footage is sparser. No viewer has rated anything.
- The deterministic weights fit dev better than anything else (0.55 there, 0.38 on holdout). Do not read them as knowledge.
- Word lists are English. In another language the text signals are weak and the pauses and loudness remain.
- A moment longer than the 60 s overlap can fall between two windows. Moments over 75 s are not proposed.
- `accuses_private_person` by word list needs both an accusing word and a relation ("my neighbour stole"). It will miss names.
- A model that calls every moment `needs_context` empties the list. The notes and `vetoed` show it.

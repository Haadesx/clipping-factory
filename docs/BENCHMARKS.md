# Benchmarks

Measured on 2026-12-24 in a cloud container: **4 shared virtual cores (Xeon, 2.3 GHz), 15 GB memory, no GPU**, `resources.threads: 2`. Other programs ran at the same time in
round 1 (load 3.5 to 6.7) and test runs in part of round 2, so wall times are upper bounds and differ from run to run. Rounds are explained in `PILOT.md`.
Every number comes from the store's own stage records (`report throughput`). Stages that were killed halfway are not counted.

## Six videos, 52 minutes of source
| Stage | Runs R1 / R2 | Wall in all, s | Median, s | CPU in all, s | Peak memory, MB |
|---|---|---|---|---|---|
| prepare | 6 / 6 | 2 / 2 | 0.3 / 0.3 | 2 / 2 | 66 |
| transcribe | 6 / 6 | 642 / 562 | 111 / 96 | 1,221 / 1,110 | 1,517 |
| analyse | 6 / 6 | 214 / 192 | 37 / 33 | 467 / 459 | 1,168 |
| select (answers recorded) | 12 / 12 | 7 / 6 | 0.5 / 0.5 | 6 / 5 | 1,061 |
| plan | 43 / 31 | 77 / 52 | 1.6 / 1.7 | 103 / 75 | 1,518 |
| render | 43 / 31 | 1,487 / 899 | 32 / 26 | 3,116 / 2,129 | 2,206 |
| quality check | 43 / 31 | 639 / 431 | 15 / 14 | 1,116 / 798 | 1,718 |
| **All** | | **3,066 / 2,143** | | **6,031 / 4,578** | |

| Per clip | Round 1 (38 clips) | Round 2 (29 clips) |
|---|---|---|
| Work, wall | 81 s | 74 s |
| CPU | 159 s | 158 s |
| Wall per clip that passed | 106 s | 74 s |
| Mean clip length | 40 s | 39 s |

- Speech recognition runs at about 5 times real time here, analysis at about 15 times.
- Peak memory is of one stage's process. One stage runs at a time, so 4 GB free is enough for the work itself.
- Round 1 took 55 minutes from start to end, three kills included.

## Model use
27 answered calls in each round: 48,619 tokens in and 3,587 out, about 8,700 a video. **The answers were recorded** and the counts are estimates from the text, so model speed,
real token counts and queueing were not measured here.

## Storage
Round 2: 458 MB, of which 171 MB are the six copied sources; the rest is mostly 31 renders of about 9 MB. That is 10 MB per clip with its sheets.

## Cost
- **Model:** $0 of extra cost. The pilot's model is set to `billing: subscription`, so its calls are counted and not priced.
- **Electricity: unknown.** `pipeline.watts` is not set, because nobody measured the machine. The system then says "unknown" and not zero.
  The sum is watts x 74 s / 3,600,000 x tariff. At the configured 0.20 USD per kWh, itself an assumption, every 100 W of draw costs 0.04 cents a clip.
- **A person's time** was not measured, and `ECONOMICS.md` expects it to be nearly all of the cost.

## To be measured on the RTX 5090 workstation
Nothing here says how fast that machine is. In this order:

1. `clipfactory doctor`, then `clipfactory demo`, then the six fixture videos with `clipfactory run`; read `clipfactory report throughput`.
2. Rendering with `h264_nvenc` against `libx264`: time, file size and the quality check's verdicts on the same plans.
3. Recognition on the GPU: time and word error rate against `docs/FIXTURES.md`.
4. A local model for `select_moments`: answers in the right form, seconds a window, tokens, video memory, and its score with `scripts/eval_selection.py`.
5. Video memory with the model server and the encoder working together, and whether `resources.gpu` waits when somebody uses the card.
6. Draw at the wall while it works, and at rest. Put the difference into `pipeline.watts`.
7. A night of 20 real videos with the worker on, killed once.
8. A person's minutes per clip, with a stopwatch, for the first 50 clips.

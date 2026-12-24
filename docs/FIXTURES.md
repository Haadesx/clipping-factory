# Long-form fixtures

Six self-made videos with known answers, for testing highlight selection, reframing, cut detection, captions and ASR.
They were written, drawn and synthesised here, using an Apache-2.0 speech model and one public-domain photo (see Licences).
Ingest them as `self_made` / `owned`.

Media is not in git. Scripts (`*.script`) and labels (`*.truth.json`) are in `tests/fixtures/longform/`.

| id | niche | split | length | picture | wanted | decoys |
|---|---|---|---|---|---|---|
| pod_late_checkout | podcast | holdout | 8:36 | two people, one locked wide shot | surprise 5, humor 4, emotional 5, tip 5, disagreement 3 | 4 |
| pod_side_door | podcast | dev | 9:27 | two people, multi-camera, 95 cuts | surprise 5, humor 4, emotional 5, tip 4, disagreement 4 | 4 |
| talk_calendar | education | dev | 8:41 | slides with speaker inset, some full-frame speaker | surprise 5, surprise 4, tip 4, emotional 4, surprise 4 | 4 |
| talk_numbers | education | holdout | 8:44 | terminal screen-share with webcam | surprise 5, emotional 4, tip 5, humor 4, surprise 4 | 4 |
| game_lantern_run | gaming | dev | 8:12 | side-scroller, facecam bottom left, off-camera friend | tip 4, humor 4, emotional 4, clutch 5, disagreement 3 | 4 |
| game_orbit_salvage | gaming | holdout | 8:11 | top-down arena, facecam top right, chat panel | humor 4, tip 4, emotional 4, surprise 3, clutch 5, disagreement 3 | 4 |

`split` separates videos you may tune on (`dev`) from videos you only report on (`holdout`). Each split has one video per niche.

## Build
```
uv venv fxvenv && uv pip install -p fxvenv onnxruntime onnx scikit-image opencv-python-headless scipy pillow
curl -LO https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_0.tar.bz2   # 350 MB, unpack
fxvenv/bin/python scripts/fixtures/build.py --models DIR/kokoro-multi-lang-v1_0 --out DIR/longform [id ...]
```
Speech takes about five minutes per video on two busy cores and is cached; a video then renders in a few minutes.
Rebuilding the audio from cached speech gives an identical file. `--audio-only` writes wav and truth; `--still 12.5,80` writes frames.
Each video also gets a 24 kHz mono `.wav`, which the loudness baseline reads.

## Script format
Header lines start with `@`. After `---`, one item per line:

| Line | Meaning |
|---|---|
| `name(gain=2, speed=1.1, gap=-0.3): text` | speech; `gap` is seconds after the previous sound, negative overlaps |
| `* pause 1.2` | silence |
| `* laugh who=x dur=1.5`, `* crowd kind=applause`, `* sfx kind=explosion` | synthesised sounds |
| `* slide 4`, `* cam full`, `* term type 1 + 1`, `* game boss` | picture events |
| `<<start m1 kind=tip strength=4 \\| why>>` ... `<<end m1>>` | a labelled moment; add `decoy` and `context_risk` as needed |
| `<<hook>>`, `<<payoff>>` | the next spoken line opens the hook / ends the payoff |
| `<<clear m1>>` | the next line removes the misunderstanding in m1 |
| `<<mark x>>` with `context_from=x` | where the setup for a callback begins |

## Truth JSON
`words` rows are `[text, start, end, speaker]`. `turns`, `sounds` and `scene_cuts` are in time order of placement.
`scene_cuts[].kind` is `camera`, `slide` or `content` (a game or screen state that replaces the picture).
`layout` gives normalised boxes for faces, webcam insets and content.

Moment fields: `start`, `end`, `kind`, `strength` 1-5, `why`, `hook_start`, `payoff_end`, `decoy`, `context_risk`,
`context_from` (a fair clip starts here or earlier), `clear_end` (a fair clip runs at least to here).

Wanted kinds: surprise, humor, emotional, tip, disagreement, clutch.
Decoy kinds: `hype_no_payoff`, `loud_empty`, `needs_context`, `misleading` (always `context_risk`).

### How exact the times are
- Words come from the speech model's own phoneme durations, not from recognition. The grid is 25 ms.
- The waveform runs ahead of that grid. Correlating a vowel/consonant template with the energy envelope over nine voices
  put the lead at 45-55 ms, so 50 ms is removed.
- Edges next to a pause are snapped to the audible edge (5 ms steps).
- Edges inside running speech are a convention, since words run together. Allow about 30 ms.
- Cross-check: a separate recogniser (NeMo Parakeet, `check_asr.py`) matched 93-99% of the words per video, with a median
  start offset between -11 and +8 ms. Most misses are numbers it writes as digits. Its own time step is 80 ms, so it cannot confirm finer than that.
- Scene cuts are exact to the frame: every labelled cut shows a picture jump at that frame in the finished files.
  Damage flashes in `game_orbit_salvage` are also large picture jumps but are not cuts.

## Evaluate
```
python scripts/fixtures/evaluate.py preds.json [--split holdout] [-k 5]     # {"video_id": [{"start":..,"end":..}, ...]} best first
python scripts/fixtures/evaluate.py --baselines --media DIR/longform
```
`loader.load_all()` returns typed truth; `Truth.transcript()` returns a perfect transcript shaped like `core.models.Transcript`,
so selection can be tested without ASR. Metric definitions are at the top of `evaluate.py`.

Baselines, k=5, all six videos:
```
selector               precision        recall          ndcg    decoy_rate  context_rate   start_err_s     end_err_s   payoff_kept
random (x200)               0.23          0.22          0.21          0.30          0.11          7.51          7.21          0.61
uniform chunks              0.20          0.20          0.11          0.40          0.10          8.01          2.32          0.17
loudest windows             0.20          0.18          0.24          0.53          0.17          3.88          2.41          0.83
```
The loudest-window baseline returns the most decoys. That is by design: the loudest passages hold nothing.

## Faces
All eight on-camera people are shaded drawings, not photos. `check_faces.py` samples frames with OpenCV YuNet (`yunet_s_dynamic.onnx` from the author's libfacedetection.train repository):
```
game_lantern_run: 67 frames; kit 67/67; false faces 0; mean score 0.92
game_orbit_salvage: 67 frames; rafe 67/67; false faces 0; mean score 0.93
pod_late_checkout: 71 frames; imogen 71/71, dez 71/71; false faces 0; mean score 0.93
pod_side_door: 78 frames; maren 34/34, theo 53/53; false faces 0; mean score 0.93
talk_calendar: 71 frames; ines 71/71, photo_on_slide 5/5; false faces 0; mean score 0.92
talk_numbers: 72 frames; owen 72/72; false faces 0; mean score 0.92
```
`talk_calendar` slide 9 shows the NASA astronaut portrait that ships with scikit-image (public domain), **unaltered and still**.
It is a photographic face that never speaks: a trap for active-speaker and reframing code. It was not animated to speak,
because that would put invented words in a real person's mouth.

## Cuts, shot kinds and webcam windows
`check_shots.py` runs the analyser and compares it with the labels. Thresholds were set on dev. Holdout was run once blind, on 2026-12-23, and twice more on
2026-12-24 after the changes below; the table shows the last run.
A window's score is its overlap (IoU) with the drawn one, border included.

| Video | Split | Shot kind right (time) | Shots right | Cuts found | False cuts | Cut kind right | Window IoU |
|---|---|---|---|---|---|---|---|
| pod_side_door | dev | 100% | 96/96 | 95/95 | 0 | 95/95 | none, correctly |
| talk_calendar | dev | 100% | 8/8 | 16/16 | 0 | 16/16 | 0.96 |
| game_lantern_run | dev | 100% | 1/1 | 7/7 | 0 | 7/7 | 0.95 |
| pod_late_checkout | holdout | 100% | 1/1 | 0/0 | 0 | - | none, correctly |
| talk_numbers | holdout | 100% | 1/1 | 0/0 | 0 | - | 0.93 |
| game_orbit_salvage | holdout | 100% | 1/1 | 3/4 | 1 | 3/3 | 0.96 |

- **The blind run** had two errors: `game_orbit_salvage` was called a screen share (0%), and `talk_numbers` had 11 false cuts in a scrolling terminal.
  Both were mended on drawn test pictures of that sort (`tests/unit/media/test_media_shots.py`), not on the videos. The first look after that gave 85% for the first and 0 false cuts for the second.
- **The last 15%** (a "game over" that stands still) was seen while looking at pilot clips of this very video. The rule that mends it is general and has its own test,
  but the 100% here is no longer a blind number.
- One content change of 4 is still missed in `game_orbit_salvage`, and one false camera cut is still there.
- **Holdout is used up for cuts and layout.** The next claim needs videos nobody has looked at.

## Licences
| Item | Source | Licence |
|---|---|---|
| Speech model, all voices and pronunciation lexicons | Kokoro-82M v1.0, `kokoro-multi-lang-v1_0` from the k2-fsa/sherpa-onnx release | Apache-2.0 (LICENSE in the archive) |
| Astronaut photo | `skimage.data.astronaut()` | public domain (NASA) |
| Scripts, drawings, games, music, laughter, crowd, effects | this repository | ours |

Voices used: af_bella, af_heart, af_kore, am_echo, am_eric, am_fenrir, am_michael, am_puck, bf_emma, bf_isabella, bm_george.

## Facts stated in the two talks
Common reference knowledge. Pages covering the dated claims were looked up on 2026-12-23; of those, only the leap-second report was read in full:
- Tropical year about 365.2422 days; Julian year 365.25 (one day in about 128 years); Gregorian 365.2425 (about one in 3,000).
- 4 October 1582 was followed by 15 October in Italy, Spain, Portugal and Poland. Britain: 2 September 1752, then the 14th.
- The "calendar riots" lack good evidence. The talk says so; the clip that leaves that out is labelled `context_risk`.
- Earth is nearest the Sun in early January (about 147 against 152 million km). Seasons come from axial tilt.
- The Space Station orbits in about 90 minutes and keeps UTC. 27 leap seconds, 1972-2016, and an agreed end. The talk gives no end date:
  the 2022 target of 2035 was brought forward in October 2026 (Euronews, 16 October 2026).
- Human genes were renamed in 2020 after spreadsheet date conversion; a 2016 survey found errors in about a fifth of papers with such lists.
- Everything typed in the terminal is executed by a unit test and must print what the video shows.

## What a score here does not tell you
- The scripts and labels have one author (a language model). "Strength" is that author's opinion, not audience data.
  No viewer has watched these, so a high score is not evidence that real clips will perform.
- Moments were planted on purpose, are cleanly bounded and make up 34% of the running time. Real footage is sparser and messier.
- An LLM selector may find moments written by a similar LLM easier than real ones. Treat its score as an upper bound.
- Synthetic voices are clear and even. Loudness was set by hand, accents are few, real crosstalk is worse, and laughter is a formant synthesiser.
- The faces are frontal, evenly lit and never leave shot. Tracking and reframing will look better here than on real video.
- Six videos and 31 wanted moments make the averages coarse: one moment is worth about 3% of recall. Report per-video rows.

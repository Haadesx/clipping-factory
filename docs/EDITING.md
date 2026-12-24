# Editing and rendering

`build_plan` decides everything once and reproducibly; `render` only executes. Neither calls a model.

```python
from clipfactory.editing import build_plan, validate
from clipfactory.media.render import render

plan = build_plan(candidate, transcript, analysis, source, "podcast_clean", "shorts", seed=0,
                  use=use,                        # SourceUse or None; a campaign gets the default ad label
                  emphasis=["compressor"])        # optional: words a model or person marked
validate(plan, source)                            # raises PlanError with every reason, returns warnings
result = render(plan, source, out_dir, {"encoder": "auto", "threads": 0})
```

Look at a result: `python -m clipfactory.editing.sheet clip.mp4 sheet.jpg --profile shorts` (red box = area free of app buttons).

## How a plan is made
| Step | File | Rule |
|---|---|---|
| Ends | `boundaries.py` | open on a sentence start, close on a sentence end, a breath on both sides, never a sliver of another shot. A laugh after the last line is held, up to 2.2 s |
| Dead air | `boundaries.py` | pauses are shortened, not removed. A pause after a question, before a punchline of four words or fewer, or before the pay-off keeps more. Laughter and sound that is not silence stay. Fillers go only when there is air around them. Never inside a word (tested) |
| Two voices | `boundaries.py`, `lead_voice` | one of them is captioned: whoever has the longer line. The other voice is never cut through |
| Cold open | `boundaries.py`, `cold_open` | a whole pay-off line of 3 s or less in front of the clip, only where a style asks for it (`cold_open_s`) and only when the line makes sense alone, is not the opening again, and is not a punchline or the end of a sad story. The usual answer is none |
| Emphasis | `emphasis.py` | one word, name or quantity in a sentence at most: a number, a name or the word the line turns on ("in twos, not in tens"). No candidate, no emphasis |
| Framing | `framing.py` | hold, cut on speaker or scene change, pan only when the face leaves the dead zone. A switch lands 3 frames before the voice. A wordless laugh between two lines goes to the listener. Edit joins change the shot size so they read as a cut |
| Screens | `activity.py`, `framing.py` | one light look at the source (2 small frames a second) finds the line that was just typed. The screen opens at full width, goes in on that line, and comes out for a new slide. The top edge never runs through a line of text |
| Captions | `captions.py`, `textrules.py` | optimal page breaks by phrase cost: at clauses, never after a word that leans on the next one; names and quantities stay together; a page ends where the picture layout and the caption height change; every word is placed by measured width |
| Placement | `plan.py`, `free_y` | captions, titles and cards look for the nearest height that hides no eyes or mouth. Under a title the picture sits lower and looser, and a cut brings it back when the title goes |
| Title text | `plan.py`, `_headline` | the opening line; the shorter title when that line is longer than three lines; cut at a phrase with an ellipsis when neither fits. Hesitations are left out |
| Cards | `textrules.py`, `deserves_a_card` | a phrase, a year, a price or a turning word. A bare number under three digits ("23", "twenty ninth") keeps the marker and gets no card. House rule |
| Joins | `boundaries.py`, `split_edits` | where a pause was shortened inside one shot, the picture changes 0.1 s before the sound; where the camera changes to a new speaker, the voice comes up to 0.25 s before the picture. Only where the borrowed frames show nobody talking and no cut. `Cut.picture_lead_s` holds it |
| Ad label | `plan.py`, `_label_spot` | under the captions, else the nearest place off every head (hair counts), title, card, caption, slide, score line and program bar. One place per layout: it moves with a picture cut to another layout and never otherwise |
| Check | `validate.py` | refuses overlaps, gaps, crops outside the source, stretched or unreadable text, anything outside the safe area. The planner uses the same reading limit, so it cannot make a page the check refuses |

Layouts: `single`, `split2` (stacked; two columns on square), `stack_content` (webcam + game; the game keeps its full width, webcam included, when something that never moves, such as hearts or a score, sits above the webcam), `stack_screen` (screen + speaker below),
`screen` (screen alone, taking turns with the speaker), `letterbox_blur`, `full`. A panel may leave part of the frame free:
`compose.py` carries the picture on past its edge, or shows the style's paper.

`CropKey.ease` describes the travel from that key to the next one: `hold` stays and then jumps, `smooth` and `linear` move.
`CropKey.cause`, `Panel.role` and `Cut.reason` say why each is there. A first cut with the reason `cold_open` is the one cut that may be out of source order.

## Corrections to one clip (`tweaks.py`)
`build_plan(..., tweaks=Tweaks(...))`, kept in `EditPlan.tweaks`. The planner, the validator, the renderer and QA all read the look with `style_of(plan)`.

| Tweak | Asked for by |
|---|---|
| `caption_shift_ms`, `caption_bed`, `caption_y`, `calm` (fewer words a page) | captions late, too faint, on somebody's face or text, too fast |
| `loose` (no punch-ins, screens whole) | a face or a screen cut by the frame |
| `quality` | soft picture |
| `keep` (source seconds that may not be cut) | words taken out that mattered |
| `crop_side` left or right | a person: which side of a wide picture, or which of two people |

## Styles (`config/styles/*.json`) and profiles (`config/profiles/*.json`)
Data only. Each style has `9:16`, `1:1` and `16:9` overrides and a `rules` block that names a source or says "house rule".

| Style | Type | The spoken word | The key word | Camera | Screens | Title |
|---|---|---|---|---|---|---|
| `podcast_clean` | Be Vietnam Pro | line is there from the start and brightens | the speaker's colour | size change on joins and key lines | screen above, speaker below | left, soft scrim |
| `kinetic_bold` | Anton | words land one by one | own line, larger, in colour | punch-ins, also on shouts | as podcast, closer | slam |
| `documentary_subtle` | Spectral | no device: a film subtitle | italics | 5% push per shot | screen with the speaker below, then the speaker alone, in turns; opens on the speaker when there is a title | chapter title, drawn rule |
| `gaming_stack` | Chakra Petch | thin bar under the word | skewed plate | webcam over the full-width game | game keeps its score | stacked tags |
| `classroom_cards` | Barlow | no device: ink on paper | marker stroke, or a card | paper page, pinned slide, teacher below | screen on a card | lesson title stays |

Neither the spoken-word device nor the emphasis ever moves a word or its neighbours (0 px, tested for all five).

There is no progress bar or chapter device by default (`progress: false`). A bar tells the viewer how much is left without telling them
anything about the subject, and on clips of 20 to 50 seconds the lesson title and the cards already say where one is. House rule.

Fonts are from `github.com/google/fonts` (SIL OFL 1.1), unmodified, licence beside each family.

### Sources
| Rule | Source |
|---|---|
| Two lines, 20 characters per second, do not split names, break before prepositions | Netflix English timed text guide I.10, I.14: https://partnerhelp.netflixstudios.com/hc/en-us/articles/217350977 |
| Reels: 14% top, 35% bottom, 6% sides | Meta ads guide: https://www.facebook.com/business/ads-guide/update/image/instagram-reels |
| Shorts safe area | https://support.google.com/google-ads/answer/9128498. The numbers are in its picture; we read them through a secondary page |
| TikTok safe area | official templates only, measured by a third party (see `tiktok.json`) |
| Snapchat safe area | **unverified**: the official page did not load here |
| X | publishes no safe area; the strictest of the others is used |
| 16:9 safe area | EBU R 95, 5%: https://tech.ebu.ch/docs/r/r095.pdf |
| Upload format | https://support.google.com/youtube/answer/1722171 |
| -14 LUFS | independent measurement, not a YouTube spec: https://productionadvice.co.uk/youtube-loudness/ |
| True peak -1 dBTP | EBU R 128: https://tech.ebu.ch/docs/r/r128v4_0.pdf |
| Ad label in the picture, plain words, enough time to read | FTC Disclosures 101: https://ftc.gov/business-guidance/resources/disclosures-101-social-media-influencers/ |

House rules, chosen by eye on twelve moments of our own test footage and not taken from a study: face height (30% of the frame, 26% under a title),
eyes at 34% of the height, 3 frames of picture before the voice, one emphasis in a sentence, 14 characters at a glance, 30 characters a second as the
hard limit, the 2.2 s laugh, every pause length, every zoom size, ad label at 34 px on a 1080 px short side.

The FTC page also advises saying it aloud as well as showing it. The renderer only shows it.

## Rendering facts worth knowing
- Every kept piece is a whole number of frames and the sound is cut at the same samples, so nothing drifts.
- ffmpeg's `ass` filter always uses the BT.601 matrix. Colours are pre-corrected for BT.709 output.
- `afftdn` delays sound by exactly 25 ms; the renderer takes it back. The sync test runs with it on.
- ffmpeg decodes and encodes; `compose.py` makes the picture in between with OpenCV, in 4:2:0 planes. Holds rest on whole source pixels and cost
  one resize. A move enlarges the area it travels through once and samples that at sub-pixel positions.
- Loudness is measured after the limiter and corrected, up to four rounds.
- `h264_nvenc`, on a Mac `h264_videotoolbox`, is chosen only when a trial encode works; otherwise x264. VideoToolbox's quality 65 for crf 18 is a guess until somebody measures it. A named encoder that fails falls back.
- The mp4 keeps the edit list ffmpeg writes for AAC priming, because removing it would shift the sound.

## Camera smoothness, measured
Soft dots are located in every composed frame and compared with where the path says they are (`tests/integration/test_render.py`).

| Path, before the encoder | Worst error | Steps backwards |
|---|---|---|
| ffmpeg `scale` + `crop` (what a simple renderer does; measured after encoding) | 1.82 px | 4909 |
| this renderer, 3% push over 10 s | 0.050 px | 0 |
| this renderer, 5% push over 10 s | 0.048 px | 0 |
| this renderer, 12% push over 5 s | 0.053 px | 0 |

After x264 at CRF 18 the same dots read 0.30 px at worst and 0.10 px at the 99th percentile. That is codec noise; the path itself is unchanged.

## What it takes from the analysis
- `cuts`: only camera cuts end a shot. A new slide beside a webcam keeps the framing.
- `shots`: say whether a small face in a corner is a webcam. Without them the old guess by size and place is used.
- `regions.is_game`: a picture that moves by itself is a game, whatever the shot is called. Older analyses without it fall back to the look at the file.
- `regions`: the webcam crop stays inside its window, and the slide is shown without the desktop round it once a slide
  change has shown where it is. Without a region the webcam is cropped tightly round the face.
- `turns`: name the speakers when the transcript has none.

## Known limits
- Captions are English-minded: phrase rules, fillers and emphasis lists are English, and the fonts cover Latin script only.
- When the face detector loses a webcam face for more than half a shot, the shot falls back to a layout without it.
- A laugh is told from sound without words between two lines. Music or a crowd in the same place would be held just the same.
- Where a line was typed, and whether a score sits above a webcam, is read from the source file by the planner. Without the file the screen
  is shown whole. A line that appears in less than half a second of source time is found up to half a second late.
- A game shown whole beside its webcam shows the player's face twice, once small. Losing the score was judged worse.
- Caption size on upright video is a house rule (70 px for `podcast_clean` on a 1080 px frame). We found no published number for it on 2026-12-24.
- A webcam window of 400 px enlarged to 1080 px looks soft; the plan warns (`soft_picture`).
- `split2` handles two people. Three or more fall back to the active speaker or the wide shot.
- There is no saliency model: faceless wide footage is shown whole over a blurred surround (or centre-cropped, by style).

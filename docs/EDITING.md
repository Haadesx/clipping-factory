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
| Ends | `boundaries.py` | open on a sentence start, close on a sentence end, a breath on both sides, never a sliver of another shot |
| Dead air | `boundaries.py` | pauses are shortened, not removed. A pause after a question or before a punchline of four words or fewer keeps more. Laughter and sound that is not silence stay. Fillers go only when there is air around them. Never inside a word (tested) |
| Emphasis | `emphasis.py` | numbers, names, contrast words, sentence ends, loud words, plus the supplied list; spaced by `min_gap_s` |
| Framing | `framing.py` | hold, cut on speaker or scene change, pan only when the face leaves the dead zone. Edit joins change the shot size so they read as a cut |
| Captions | `captions.py` | optimal page breaks by phrase cost; names and quantities stay together; every word is placed by measured width |
| Placement | `plan.py`, `free_y` | captions, titles and cards look for the nearest height that hides no eyes or mouth |
| Check | `validate.py` | refuses overlaps, gaps, crops outside the source, stretched or unreadable text, anything outside the safe area |

Layouts: `single`, `split2` (stacked; two columns on square), `stack_content` (webcam + game or screen), `letterbox_blur`, `full`.

`CropKey.ease` describes the travel from that key to the next one: `hold` stays and then jumps, `smooth` and `linear` move.
`CropKey.cause`, `Panel.role` and `Cut.reason` say why each is there.

## Styles (`config/styles/*.json`) and profiles (`config/profiles/*.json`)
Data only. Each style has `9:16`, `1:1` and `16:9` overrides and a `rules` block that names a source or says "house rule".

| Style | Type | Words | Camera | Title |
|---|---|---|---|---|
| `podcast_clean` | Be Vietnam Pro | phrase shown, spoken word in the speaker's colour | size change on joins and key lines | left, soft scrim |
| `kinetic_bold` | Anton | words land one by one, key word on its own larger line | frequent punch-ins | slam |
| `documentary_subtle` | Spectral | phrase brightens as spoken, key term in italics | 5% push per shot | chapter title, drawn rule |
| `gaming_stack` | Chakra Petch | skewed plate jumps to the spoken word | webcam over game, caption on the seam | stacked tags |
| `classroom_cards` | Barlow | ink on a paper strip, colour runs through | title band, uncropped screen, teacher | lesson title stays; keyword cards |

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

The FTC page also advises saying it aloud as well as showing it. The renderer only shows it.

## Rendering facts worth knowing
- Every kept piece is a whole number of frames and the sound is cut at the same samples, so nothing drifts.
- ffmpeg's `ass` filter always uses the BT.601 matrix. Colours are pre-corrected for BT.709 output.
- `afftdn` delays sound by exactly 25 ms; the renderer takes it back. The sync test runs with it on.
- Moving crops use `perspective` for sub-pixel motion. It is the slowest filter; still crops do not pay for it.
- Loudness is measured after the limiter and corrected, up to four rounds.
- `h264_nvenc` is chosen only when a trial encode works; otherwise x264. A named encoder that fails falls back.
- The mp4 keeps the edit list ffmpeg writes for AAC priming, because removing it would shift the sound.

## What it takes from the analysis
- `cuts`: only camera cuts end a shot. A new slide beside a webcam keeps the framing.
- `shots`: say whether a small face in a corner is a webcam. Without them the old guess by size and place is used.
- `regions`: the webcam crop stays inside its window, and the slide is shown without the desktop round it once a slide
  change has shown where it is. Without a region the webcam is cropped tightly round the face.
- `turns`: name the speakers when the transcript has none.

## Known limits
- Captions are English-minded: phrase rules, fillers and emphasis lists are English, and the fonts cover Latin script only.
- When the face detector loses a webcam face for more than half a shot, the shot falls back to a layout without it.
- A caption page that runs across a picture cut keeps one height for its whole life.
- `split2` handles two people. Three or more fall back to the active speaker or the wide shot.
- There is no saliency model: faceless wide footage is shown whole over a blurred surround (or centre-cropped, by style).

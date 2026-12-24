# Pilot, 2026-12-24

The whole line, run through the command line and the worker as an operator would: six self-made videos (52 minutes: two podcasts,
two game streams, two talks), two selectors, five editing styles. Timings and memory: `BENCHMARKS.md`.

**What this shows:** the parts work together, recover from being killed, and give clips worth looking at from footage like this.
**What it does not show:** that anybody watches, or how real camera footage does. The people in the videos are drawn and the voices synthetic.

## Set-up
- `pipeline.mode: research`. In production mode the first `run` was refused for all six videos: no person had confirmed the footage
  permission. That is right, and a program must not confirm it. Research mode makes and checks clips and packages none, so
  **approval, export and posting were not part of the pilot**; unit tests cover them.
- `single_llm` answered from recorded development answers (`dev-strong-baseline`), not from a live model. One window of four in
  *Orbit Salvage* had no recording, and code covered it. Why that one request differs from the recorded one was not found out.
- Per video: 4 clips from `single_llm` and 3 from `deterministic`. Styles: `podcast_clean`, `kinetic_bold`, `gaming_stack`,
  `documentary_subtle`, `classroom_cards`.
- Round 1 ran on code frozen before the pilot. Its faults were fixed, then the same twelve orders ran again from nothing (round 2).

## Result
| | Round 1 | Round 2, after fixes |
|---|---|---|
| Videos / orders | 6 / 12 | 6 / 12 |
| Clips rendered (moments asked for: 42) | 38 | 29 (the same moment is no longer made twice) |
| Quality check passed at the first try | 27 | 27 |
| Changed by the automatic revision and then passed | 2 | 2 |
| Held after revision | 4 | 0 |
| Refused as a duplicate | 5 | 0 |
| **Passed in the end** | **29 of 38** | **29 of 29** |

"Passed" means nothing failed except `integrity.rights`, which stays open until a person confirms the permission.

What the revision did: moved the end so that a sentence that took the point back is in (twice in round 1, once in round 2), showed the whole screen (once, round 2).
What it could not mend in round 1: a caption 9 px outside the free area (tried twice, then stopped), a title wider than the frame, a cut
screen, and "ha ha ha" in the captions, which the second listening did not hear as words.

## Builder's rating
**Rated by the agent that built this, from the contact sheets and the transcript. It is not an independent judgement**, nobody else rated, and
the sound was checked by the program only. "Light fix" is a trim, a title or a text correction.

| | Post as is | Light fix | No |
|---|---|---|---|
| Round 1, all 38 | 18 | 13 | 7 |
| Round 1, the 29 that passed | 15 | 10 | 4 |
| Round 2, all 29 | **19** | **6** | **4** |
| Round 2, chosen by `single_llm` (23) | 19 | 4 | 0 |
| Round 2, chosen by `deterministic` (6) | 0 | 2 | 4 |

- **The model's choice decides more than the editing.** Every "no" was chosen by code: chat before the start, housekeeping, a ramble without an end.
  In round 1, code's 18 picks gave 5 post as is, 6 light fix, 7 no; the good ones were moments the model had also found.
- **The quality check does not know what is dull.** All four "no" passed with 88 to 94 points. It finds broken clips, not boring ones.

### Round 2, clip by clip
The four `documentary_subtle` clips were made once more by the final code (round 3), because one fix of round 2 made them worse and was taken back; those are the ones rated.

| # | Clip | Style | Rating | Why |
|---|---|---|---|---|
| 01 | The most dangerous thing in your living room | podcast_clean | light fix | "two hundred / and thirty strings" is split over two pages |
| 02 | They delivered the piano to the wrong house | podcast_clean | post as is | a story with a last line |
| 03 | He asked me to tune every note but one | podcast_clean | post as is | the strongest ending of all |
| 04 | Say the price and stop talking | podcast_clean | post as is | one usable idea |
| 05 | I baked a wooden spoon into a loaf | kinetic_bold | post as is | quick, funny, ends well |
| 06 | I didn't tell anyone it was the last day | kinetic_bold | post as is | quiet, complete |
| 07 | Our best month ever is what killed us | kinetic_bold | post as is | held in round 1 for 9 px |
| 08 | Write down the day you'll quit | kinetic_bold | post as is | question, answer, reason |
| 09 | You've been waiting for that | podcast_clean | no | chat, no point |
| 10 | Why this game makes me so angry | gaming_stack | post as is | the reason comes last |
| 11 | One flame left against the big moth | gaming_stack | post as is | the win is on screen |
| 12 | You're looking at the wrong thing | gaming_stack | post as is | a tip that works |
| 13 | 40 hours in, a secret door | gaming_stack | post as is | held in round 1 for a laugh |
| 14 | What did you get? | gaming_stack | no | 58 s of chat |
| 15 | One viewer for ten months | gaming_stack | post as is | moving, short |
| 16 | This is where I always die | gaming_stack | post as is | tension on screen; the layout broke in round 1 |
| 17 | Move first, shoot second | gaming_stack | post as is | shown while it is said |
| 18 | My mum plays on easy mode | gaming_stack | post as is | the layout broke in round 1 |
| 19 | If you hear a squeak ... | gaming_stack | no | ramble, no end |
| 20 | They went to bed on the 4th and woke up on the 15th | documentary_subtle | post as is | the slide proves it |
| 21 | The birthday that didn't exist | documentary_subtle | post as is | a story with a turn at the end |
| 22 | Why January is cold (not the distance) | documentary_subtle | post as is | a wrong belief put right |
| 23 | The second that breaks computers | documentary_subtle | post as is | odd fact, dry last line |
| 24 | Very efficient. | classroom_cards | light fix | opens on, and is named after, the end of the sentence before |
| 25 | Let me make that bigger | classroom_cards | no | housekeeping, empty screen |
| 26 | 0.99999, and so on, not one. | classroom_cards | light fix | useful advice, starts in the middle, useless title |
| 27 | Two nights looking for one penny | classroom_cards | light fix | a personal story under a code screen that has nothing to do with it |
| 28 | They renamed human genes because of a spreadsheet | classroom_cards | light fix | the same; after the revision the code is tiny and the face is there twice |
| 29 | A computer cannot add 0.1 and 0.2 | classroom_cards | light fix | captions read "0.3 000 0" and "in 2s, not in 10s" |

## Faults found and mended between the rounds
| Fault | Now |
|---|---|
| A long opening line became a title that ran off the frame | the short title is used instead, or the line is cut; never more than three lines |
| Both selectors made the same moment | one clip per moment and profile, whatever the style |
| A key line stood 9 px outside the free area with its outline | the outline counts in the width |
| Laughter in the captions failed the text check | laughs are no words |
| A "game over" that stands still was laid out like a slide: score cut, face twice | beside one webcam the picture is what it is most of the time |
| Cards that said "1", "4", "23", "Twenty" | small bare numbers get no card |
| "Show the whole screen" still left part of it out | it shows all of it |
| "write£19.99" | written apart |

One change was tried and taken back: filling the paper strip under a small speaker pushed the captions onto the face.

## Recovery
The worker was ended with `kill -9` three times in round 1 on purpose: in analyse, in render, and in render again. Each time no child process
was left two seconds later, the next worker put the job back, kept the finished stages (2, 1 and 4) and finished the clip. No clip was lost
and none was made twice by it. In round 2 the shell that had started the worker was stopped by its time limit during a transcription; the next worker went on in the same way.

## Work for a person
In this pilot: none, because nothing was packaged. For a real order, by design: confirm the permission (once per permission), look at and approve every clip (each with
the passphrase), post by hand while publishing is off, say where it was posted, bring in the numbers. **How long that takes was not measured.** It is the
largest cost in `ECONOMICS.md`, so it is the first thing to time.

## Still open
- Code alone chooses badly. Use a model, or expect to throw most of it away.
- When two selectors find the same moment the earlier one stays, not the better one (24).
- A story told over a shared screen should show the speaker, not the screen (27, 28).
- The recogniser writes spoken digits oddly (29); `revise --word heard=right` mends it by hand.
- `classroom_cards` leaves a strip of paper under a speaker who is alone in the picture.
- Seen now, so no longer unseen: the holdout videos. New ones are needed before the next claim about footage nobody tuned on.

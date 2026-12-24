# Dashboard and HTTP API

One page for one person. It answers three questions in five seconds: does it run, what needs me, what can I watch.
Everything on it comes from `service.Factory` or from small read-only queries in `api/queries.py`. It decides nothing itself.

## Start
```
pip install -e '.[api]'
clipfactory operator set-passphrase --name YOUR_NAME     # once, in a terminal
clipfactory serve                                        # prints the address, http://localhost:8710; --port for another one
python -m clipfactory.api agent-token                    # only when an agent should use the HTTP API; shown once
```
Settings, all optional, in the config file:
```yaml
stages:
  api:
    host: 127.0.0.1
    port: 8710
    allowed_hosts: []        # names the page is opened under, when a proxy stands in front
    https: false             # true: that proxy speaks HTTPS, and cookies never travel over plain HTTP
    agent_folders: []        # the agent may add files from here; watch folders count too
    look_days: 30            # how long a browser may look after a sign-in
```
**On a phone.** Keep `host` as it is. Put a proxy with HTTPS in front on the same machine (a private network's own proxy, Caddy, nginx), name it in `allowed_hosts` and set `https: true`.
The server refuses to listen on another address without `https: true`, because the passphrase would travel in the open. Do not put it on the public internet: it was built for one person on a private network.

## Who may do what
| | Look | `add` `run` `retry` | Approve, reject, change, pause, stop, confirm, allow |
|---|---|---|---|
| Nobody | no | no | no |
| Agent, by token | yes | yes; `add` only from the hand-over folders | no |
| Person who signed in | yes, `look_days` long | after a recent passphrase | after a recent passphrase (`approval.session_minutes`) |

The last column also holds everything after the approval: folder, post text, "I posted this", view counts, money, comparing and the test with 100 clips.
A file that could not be added stays on Now and Videos until it comes in or a person presses "Forget it". One that the agent named outside its folders is shown too, and cannot be tried again.

| Risk | What stands against it |
|---|---|
| Another site uses the open session | `SameSite=Strict` cookie, a secret in a header with every change, the `Origin` is compared, JSON only |
| A name on the internet that points to this machine | the `Host` must be on the list, else 421 |
| Script from outside or in a title | policy without inline code or foreign addresses, trusted types; text from the server only becomes text |
| Guessing | 8 tries a minute for everybody together, then the waiting times of `operator` |
| Reading other files | files are found by content id and only finished videos, pictures, frames and captions are given out; the page's own files are a fixed list |
| A stolen cookie | useless for decisions after `session_minutes`; the approval token never leaves the server; a new passphrase or a restart ends all sessions |
| Approving something else than was watched | the id of the file on the screen is sent with the answer; another file is refused |
| Leaks | no secret in answers, events or logs; bad requests are not repeated; paths of the machine are cut out |

Every change writes one event `audit.<what>`: who, which role, what came of it, a refusal by the service included. The seconds a person spent on a clip are kept with the answer.
What a passphrase is worth when agent and factory share a unix account: `docs/OPERATIONS.md`, "Who can approve".

## Addresses
| | |
|---|---|
| `GET /api/session`, `POST`, `DELETE` | who am I, sign in `{passphrase}`, sign out |
| `GET /api/status[/ID]`, `/api/review[/CLIP]`, `/api/doctor`, `/api/report/KIND`, `/api/opportunities` | the service's answers, `{ok, state, data, blocked_by, next}` |
| `POST /api/add`, `/api/run`, `/api/retry` | the verbs that change something |
| `POST /api/clips/ID/decide` `{outcome, render_sha256, reasons, note, seconds}`, `/api/clips/ID/revise` `{style, trim: {head_s, tail_s}, words, ...}` | people only |
| `POST /api/clips/ID/export` `{platform}`, `/text` `{platform, text_hash}`, `/posted` `{platform, url, posted_at, privacy}` | people only: the folder to post from, a yes to new words, where it was posted |
| `POST /api/numbers` `{text, format, captured_at}` | people only: view counts from a CSV; `format` as in `docs/LEARNING.md`. The only request that may have 3 MB instead of 64 KB |
| `POST /api/money/received` `{amount, evidence, source, clip_id, on}`, `/api/prefer` `{winner, loser}`, `/api/rating-pack`, `/api/dismiss` `{id}` | people only |
| `GET /api/view/post/CLIP`, `/api/view/compare`, `/api/rating-sheet.csv` | what a post needs; two clips; the empty sheet for the raters |
| `POST /api/pause`, `/api/resume`, `/api/cancel`, `/api/permissions/confirm` `{ids, note}`, `/api/exceptions`, `/api/terms` | people only |
| `GET /api/view/NAME` | what one page shows |
| `GET /media/ID`, `/media/ID/captions.vtt` | a file by its SHA-256, with ranges |
| `GET /api/events` | live: `happened` (id, kind, subject; no contents) and `pulse` (is the worker alive, what is it on). Goes on after `Last-Event-ID` or `?after=` |

Codes: 400 wrong use, 401 sign in, 403 not you or type the passphrase again, 404 not there, 409 refused or blocked (read `blocked_by`), 421 wrong name, 429 wait, 503 too many live pages.

## Pages
| Page | What it is for |
|---|---|
| Now | what waits for you, what is stuck, whether it runs. On a phone the first screen is the next clip with its answers under the thumb |
| Review | watch, approve, reject with a reason, change (length, look, caption words, title), what was changed and by whom |
| At work | what is being made, what waits and why |
| Videos | every video and what stands in its way; permissions have a page of their own behind it |
| Approved | "Post it": the words with copy buttons, the files, the checklist, "I posted this". Then view counts from a table |
| Compare | which of two is better; the test with 100 clips |
| Money | four kinds that are never added up, "Money arrived" with its proof, what it costs |
| Campaigns, Machine | the ranked list; health, room, switches, and the rest one click away |

**Comparing.** The page shows two videos and nothing else about them. The server decides whether an answer is blind: it is not when this person has already approved or rejected one of the two. Only blind answers teach.
What nobody can know: whether you remember a clip that you looked at in Review without answering.

**The test with 100 clips** (`docs/commercial/VALIDATION_30_DAYS.md`, E1) mixes 100 clips that the factory chose with 30 for comparison, numbers them and writes the empty sheet into `validation/e1` in the data folder. It is dealt once. Clips that a person changed are left out.
The plan asks for clips from *random* windows. The factory has no random choice; the 30 are from `--selector windows`, a simple rule by sound and picture, and `key.json` calls them that. That is probably a harder rival than chance, so read the result with that in mind.

## Design intent
**The place.** An editing room, not an office. Its walls are neutral grey so that the only strong colour is the picture; the dark theme is the same room with the lights down, not black.

- **The bin.** Finished clips hang from a rail, as strips did over a trim bin, until someone has looked at them. More than fit in a row hang from the next one; nothing hides at the side. It is the one thing to remember, and it is the first thing on the page. Names are on paper tape.
- **The grease pencil.** An approved take gets a circle drawn on the picture, the way an assistant marks the take to print; a rejected one is struck out. Besides progress bars nothing else moves. It takes half a second, and stands still under "reduce motion".
- **Colour is a word.** Green is a person's yes, red is a no or broken, yellow is "look here". A button that only leads on is ink. Nothing is coloured for decoration.
- **Type.** Barlow Condensed for what you would write on a slate; Be Vietnam Pro for everything you read. Both ship with the project.
- **Words.** What it is doing, in plain verbs: listening, choosing moments, making the video. A finding says what you would see or hear ("the words come 0.2 seconds too late") and what you can do; the measurement is one click away. Every obstacle has its reason and one thing to do, with the button for it.
- **Honest blanks.** No sample numbers. "None", "not known" and what would fill the gap. Money that is estimated, pending, approved and received is never added up.
- **Old news is marked.** Without a sign of life for 16 seconds the page says so and tells the time of what it shows. What was read stays; it comes back by itself.

The one chart is the usual time of each stage: bars in a table, in the order of the work, one hue, the number at the end of each bar. The rest reads faster as a sentence.

**Phone.** The picture first, the answers under the thumb, sheets from below. **Keys** on the Review page: space, A, R, C, arrows, M, `?`.

## How it is made
Plain modules and one style sheet; no build, no package, nothing from another server. `js/dom.js` draws: a page is a function from data to elements, and the difference is applied, so a refresh does not disturb a playing video, an open drawer or a half-typed word.
Something happened: the page reads again. It does not poll.

## Tests
`pytest tests/unit/api` for roles, forged requests, names, ranges, paths, leaks, the live line and what the pages are told.
`npm install --prefix tests/e2e && pytest tests/e2e/test_page.py` walks through the real page and the real server in jsdom, which has no layout and does not play video.

**In real browsers** (`tests/e2e/browser`, workflow `browser.yml`): Chrome, Firefox and WebKit, at a desk and on a phone, light and dark. Sign in, play, seek, approve, take it back, reject, change, compare two versions, post, counts, money. It fails on any error or blocked item in the console, and keeps a picture of every page as an artifact.
The clips in it are real H.264 files cut from the sample video; what was heard and what the check said are stand-ins. Playing and seeking are only required of Chrome, because the other two may lack H.264 on a build machine.
It is skipped unless `CLIPFACTORY_BROWSER` is set. **It has not run yet:** the machine this was written on may not start a browser, so the first run in CI is the first proof. A phone of your own, Safari above all, is still worth five minutes.

## Not there
- Payout statements (`operator reconcile`) and permissions from a file (`operator import`) are for the terminal.
- Ratings of the 100-clip test are typed into the sheet; `python -m clipfactory.analytics.validation result` reads it.
- The start and the end of a clip move in steps of half a second; there is no timeline to drag.

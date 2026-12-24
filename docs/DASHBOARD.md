# Dashboard and HTTP API

One page for one person. It answers three questions in five seconds: does it run, what needs me, what can I watch.
Everything on it comes from `service.Factory` or from small read-only queries in `api/queries.py`. It decides nothing itself.

## Start
```
pip install -e '.[api]'
clipfactory operator set-passphrase --name YOUR_NAME     # once, in a terminal
python -m clipfactory.api                                # http://localhost:8710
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

Every change writes one event `audit.<what>`: who, which role, what came of it, a refusal by the service included. Answers to clips also record the seconds a person spent.
What a passphrase is worth when agent and factory share a unix account: `docs/OPERATIONS.md`, "Who can approve".

## Addresses
| | |
|---|---|
| `GET /api/session`, `POST`, `DELETE` | who am I, sign in `{passphrase}`, sign out |
| `GET /api/status[/ID]`, `/api/review[/CLIP]`, `/api/doctor`, `/api/report/KIND`, `/api/opportunities` | the service's answers, `{ok, state, data, blocked_by, next}` |
| `POST /api/add`, `/api/run`, `/api/retry` | the verbs that change something |
| `POST /api/clips/ID/decide` `{outcome, render_sha256, reasons, note, seconds}`, `/api/clips/ID/revise` `{style, trim: {head_s, tail_s}, words, ...}` | people only |
| `POST /api/pause`, `/api/resume`, `/api/cancel`, `/api/permissions/confirm` `{ids, note}`, `/api/exceptions`, `/api/terms` | people only |
| `GET /api/view/NAME` | what one page shows |
| `GET /media/ID`, `/media/ID/captions.vtt` | a file by its SHA-256, with ranges |
| `GET /api/events` | live: `happened` (id, kind, subject; no contents) and `pulse` (is the worker alive, what is it on). Goes on after `Last-Event-ID` or `?after=` |

Codes: 400 wrong use, 401 sign in, 403 not you or type the passphrase again, 404 not there, 409 refused or blocked (read `blocked_by`), 421 wrong name, 429 wait, 503 too many live pages.

## Design intent
**The place.** An editing room, not an office. Its walls are neutral grey so that the only strong colour is the picture; the dark theme is the same room with the lights down, not black.

- **The bin.** Finished clips hang from a rail, as strips did over a trim bin, until someone has looked at them. It is the one thing to remember, and it is the first thing on the page. Names are on paper tape.
- **The grease pencil.** An approved take gets a circle drawn on the picture, the way an assistant marks the take to print; a rejected one is struck out. Besides progress bars nothing else moves. It takes half a second, and stands still under "reduce motion".
- **Colour is a word.** Green is a person's yes, red is a no or broken, yellow is "look here". A button that only leads on is ink. Nothing is coloured for decoration.
- **Type.** Barlow Condensed for what you would write on a slate; Be Vietnam Pro for everything you read. Both ship with the project.
- **Words.** What it is doing, in plain verbs: listening, choosing moments, making the video. Every obstacle has its reason and one thing to do, with the button for it.
- **Honest blanks.** No sample numbers. "None", "not known" and what would fill the gap. Money that is estimated, pending, approved and received is never added up.
- **Old news is marked.** Without a sign of life for 16 seconds the page says so and tells the time of what it shows. What was read stays; it comes back by itself.

The one chart is the usual time of each stage: bars in a table, in the order of the work, one hue, the number at the end of each bar. The rest reads faster as a sentence.

**Phone.** The picture first, the answers under the thumb, sheets from below. **Keys** on the Review page: space, A, R, C, arrows, M, `?`.

## How it is made
Plain modules and one style sheet; no build, no package, nothing from another server. `js/dom.js` draws: a page is a function from data to elements, and the difference is applied, so a refresh does not disturb a playing video, an open drawer or a half-typed word.
Something happened: the page reads again. It does not poll.

## Tests
`pytest tests/unit/api` for roles, forged requests, names, ranges, paths, leaks, the live line and what the pages are told.
`npm install --prefix tests/e2e && pytest tests/e2e` walks through the real page and the real server in jsdom, which has no layout and does not play video.

**Not tested in a real browser yet.** The machine this was built on has none and does not allow installing one. The pages were looked at through an HTML layout engine (WeasyPrint) with stand-ins for buttons and video.
Before relying on it, check in Chrome, Safari and Firefox, on a phone too: playing and seeking, comparing two versions, the sheets, the bar at the foot, the security policy's messages in the console.

## Not there
Posting folders, post texts to edit, importing numbers and payouts, rating pairs of clips: the service object has no method for them. A person posts by hand as in `docs/PUBLISHING.md`.

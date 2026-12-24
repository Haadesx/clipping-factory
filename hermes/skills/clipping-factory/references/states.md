# Every state

`who` in `blocked_by`: `operator` = the person, `agent` = you, `factory` = a bug.

## After `add`
| state | means | you |
|---|---|---|
| `added` | copied, checked, tied to the permission | `run USE_ID` |
| `already_added` | the same file and permission were there; nothing was doubled | `run USE_ID` |
| `queued` | a big file; the worker copies and checks it. The `use_id` is valid now | `run USE_ID` now, it waits for the file |
| `blocked` | the permission or creator is unknown, expired or does not cover this | report `why` and `fix` |
| `quarantined` | the file is broken, cut off or has no picture. The original was not touched | report; `retry ID` after they replaced it |
| `busy` | the file is still being written | tell them; add it again later |
| `not_found` | no file at that path | ask for the right path |

## `status` without an id
| state | means | you |
|---|---|---|
| `working` | something runs; `data.worker.doing` says what | report |
| `waiting` | the machine is needed elsewhere; `data.worker.waiting` says why | report, it goes on by itself |
| `stopped` | work is queued and no worker runs | tell the person to start the worker |
| `blocked` | all that is left waits for a person | report every line of `blocked_by` |
| `paused` | the person paused it | leave it |
| `idle` | nothing to do. `data.failed` and `data.quarantined` may still list something | report those |

`data.alarms` and `data.look_soon` are for the person. Pass them on.

## `status` of a video or a job
`queued`, `running`, `done`, `done_with_failures`, `failed`, `cancelled`, `blocked`, `added` (nothing was run yet),
`several_uses` (the same file under several permissions; pick the `use_id` the person means, or ask).

## `status` or `review` of a clip
| state | means | you |
|---|---|---|
| `planned`, `rendered` | being made, or failed on the way: look at `blocked_by` | wait, or `retry` once |
| `awaiting_approval` | finished and checked | give the person the `watch` path |
| `qa_failed` | the quality check holds it; `data.quality.reasons` says why | report the reasons |
| `approved`, `rejected` | the person decided | nothing |
| `published`, `submitted`, `retired` | closed | nothing |

## After `retry`
`queued` (it runs again), `nothing_to_do` (nothing failed), or a state from `add` for a quarantined file.

## After `quickstart`
`running` (it goes on by itself; ask again in a few minutes), `finished` (three `watch` paths), `failed` or `stopped` (report `why`;
the same command starts it again and keeps what was finished).

## Anywhere
| state | means | you |
|---|---|---|
| `usage` | a wrong word or number in your command | correct it once with what `fix` lists |
| `not_found` | no such id | `status` |
| `needs_person` | asks for a passphrase | tell the person |
| `changed` | something moved on meanwhile | `status ID`, then decide again |
| `bad_config` | the config file has an error | report; do not edit it |
| `healthy` | `doctor` found nothing bad; lines with status `note` are worth a word | report |
| `unhealthy` | `doctor` found something bad | report each line with status `bad` and its `fix` |
| `error` | a bug | `doctor` once, then report the `why` text |

## When a person is needed
Always for: approving or rejecting, permissions, campaign terms, the passphrase, starting or stopping the worker, the config
file, disk space, keys, money, publishing. Tell them once what is needed. Do not repeat it on every look unless they ask.

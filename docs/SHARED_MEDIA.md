# Sharing with an original-content factory

Another factory on the same network makes long videos. This one cuts clips from them. They share files and machines, not code, databases or accounts, so that either can break, be
upgraded or be switched off without the other noticing.

## Rules
- Each has its own unix account, data folder, database, settings, services and logs. Nobody opens the other's database.
- They meet in one folder. The other side writes there, we only read.
- We never start, stop or swap a program of the other side, and never wait for it. What it did not deliver is simply not there.
- What crosses is checked by the receiver. A permission is never taken from the sender.

| When this breaks | the other side |
|---|---|
| our worker, database or disk quota | writes its videos as always; manifests wait in the folder |
| the other factory | clips from videos we already have go on; the inbox finds nothing new |
| the shared folder is gone | our inbox says so once per look and ends without an error |
| one bad manifest | gets a receipt with the reason; the next one is handled |

## Clips from a finished long video: built
The other side puts the video into the folder, then a manifest beside it:

```json
{"format": "clipfactory.manifest/1", "id": "episode-42", "video": "episode-42.mp4", "sha256": "<64 hex digits>", "title": "Why bridges hum",
 "clips": 3, "third_party_content": "none", "made_by": "longform", "niche": "education"}
```
| Field | |
|---|---|
| `format`, `id`, `video`, `sha256`, `title` | required. `video` is relative to the manifest and must lie in the shared folder |
| `third_party_content` | required: `none`, `some` or `unknown`: music, pictures or footage of others. Anything but `none` waits for a person |
| `clips` (3), `style` (`auto`), `niche`, `made_by`, `finished_at` | optional. Any other field is refused, so a typo cannot pass unseen |

The file is called `NAME.clipjob.json`. The video must be complete **before** the manifest appears, and the manifest must appear in one step: write it under another name on the same disk, then
rename it. From Python or a shell this does both:

```
python scripts/shared_inbox.py write /srv/shared/episode-42.mp4 --title "Why bridges hum" --clips 3 --third-party-content none --made-by longform
```

Our side, once:
```yaml
# ~/.config/clipfactory/inbox.yaml (or /etc/clipfactory/inbox.yaml)
folder: /srv/shared
creator: self                # whose footage this folder holds
grant: own-channel           # the permission it stands for, confirmed by you
most_clips: 5                # a manifest that asks for more gets this many
runs_per_day: 5              # the rest waits for tomorrow
```
Then `systemctl --user start clipfactory-inbox.timer` (every two minutes; `enable` it to keep it after a reboot), or run `clipfactory-inbox --rules FILE` yourself. Each manifest is handled once; a
corrected one counts as new. What became of it is in `<data>/inbox/*.json` (`started` with a `job_id`, `added`, `waiting`, `refused`, with the reason). Do not put the same folder under `pipeline.watch`.

**Needs work on the other side:** call the `write` command as the last step of a finished film, and copy the files over when that factory renders on another computer (video first, then
the manifest).

## The other things two factories could share
| What | How it works today | Needs work on the other side |
|---|---|---|
| **Model routing** | Each has its own routes and may use the same model server. On a server that holds one model at a time both must name the same model id. Our own processes take turns through a lease; other programs are not part of it | use the same id, or agree on hours (`resources.windows`) |
| **GPU permit** | `resources.yield_to_files`: while that file exists we start nothing heavy. `yield_to_programs` does the same for a program name, `vram_free_mb` and `gpu_max_busy` watch the card | create the file before heavy GPU work and remove it at the end, also after a crash (`trap`). A file that stays behind stops us; `status` says why |
| **Media storage** | The shared folder. We copy a video into our own store, so the original can be moved or deleted once the receipt says `started` | clean up its own files |
| **Transcription** | Not shared. Ours costs seconds and is timed for captions. A `words` field in the manifest is possible later | - |
| **Rendering** | Not shared. Different tools and different jobs | - |
| **Quality checks** | Not shared. Each clip is checked here against its source. The other factory's score for the long video is not a score for a clip | - |
| **Publishing** | Separate, each behind its own approval. Nobody coordinates two uploads to one channel | agree on a calendar; a shared schedule is not built |
| **Analytics** | `clipfactory report quality\|throughput --json`; `python -m clipfactory.sdk events` for a common dashboard | read them |
| **Money** | Separate ledgers. `clipfactory report money\|costs --json` in micro-USD. Add up only `received`. Electricity of a shared machine is counted by both, so take it from one meter | export its own costs in the same units |

Tested: the manifest reader with hostile, damaged, repeated and corrected manifests and a crash in the middle, and once as a system service. Not tested: a real second factory.

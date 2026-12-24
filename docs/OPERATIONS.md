# Operations

One worker service does the work. Every command answers at once with one JSON object (short text at a terminal).
Try it first: `clipfactory quickstart` makes three clips from the sample video that comes with the factory. It needs no permission, passphrase, network, GPU or language model and leaves the
clips in `<data_dir>/quickstart`. At a terminal it shows what it does; for an agent it answers at once, and the same command asks how far it is.
(`clipfactory demo` does the same with a video it draws itself, or with one of yours; its clips stay unconfirmed.)

## Set up
1. Install ffmpeg 6 or newer and this package; run `python scripts/fetch_models.py` for speech, voices and faces.
2. Copy `config/clipfactory.example.yaml` to `config/clipfactory.local.yaml`, set `paths.data_dir`, and point `CLIPFACTORY_CONFIG` at the file.
3. `clipfactory config check`, then `clipfactory doctor`. Each line that is not `ok` has one fix.
4. At a terminal: `clipfactory operator setup`. It asks for a passphrase, records "my own footage" and confirms it with your yes, offers the sample's permission, takes the address of a model
   server (into the env file, never into the config) and starts the worker. Ctrl-C at any question is fine; run it again and it goes on. For most people this is all.
5. For footage of others, record who allows what, read the proof, confirm it (`"files": [SHA-256, ...]` limits a permission to exact files):
   ```
   clipfactory operator import rights.json
   clipfactory operator confirm own-footage --note "we filmed it ourselves"
   ```
   ```json
   {"creators": [{"id": "self", "name": "Our own studio"}],
    "grants": [{"id": "own-footage", "creator_id": "self", "permission": "owned", "third_party_content": "none"}]}
   ```
   Several permissions can be confirmed in one step. An import never confirms anything, whatever the file says.
6. Start the worker, if step 4 did not: `clipfactory-service start`, or from a checkout `clipfactory worker --background`.

## Every day
| Command | What it does |
|---|---|
| `add FILE --creator ID --grant ID` | copies the file, checks it, ties it to a permission; gives a `use_id` |
| `run USE_ID --clips 3` | queues the work; gives a `job_id`. People can add `--wait` |
| `status [ID]` | everything, or one video, job or clip: progress, files to watch, what is blocked and why |
| `review [CLIP]` | clips that wait for a decision, or one with its quality report |
| `retry ID` | failed work again; or, when nothing failed, what was made with something missing |
| `doctor` | what is missing or unhealthy, each with one fix |

More: `decide`, `revise`, `export`, `posted`, `approve-text`, `import-metrics`, `prefer`, `pause`, `resume`, `cancel`,
`report quality|costs|throughput|rights|money|models|learning`, `operator received`, `operator reconcile`, `opportunities`, `worker`, `demo`,
`config check`, `quickstart`, `operator ...`. Options everywhere: `--json`, `--text`, `--config FILE`.

Answers: `{ok, state, data, blocked_by: [{what, why, fix, who}], next: [command]}`. `blocked_by` can be filled while `ok` is true: the work was
accepted and something still stands in its way, such as no worker.

**From approval to money.** `decide CLIP approve` writes `<data_dir>/export/...` with the file, the text and a checklist. You post it yourself, then say where:
`posted CLIP PLATFORM LINK`. `import-metrics FILE --format FORMAT.json` reads views, `operator received 12.50 --evidence "payout 81" --source NAME --clip CLIP`
records money that arrived, and `operator reconcile STATEMENT --format FORMAT.json` compares a payout statement (`--record` books the exact matches).
A statement format names the columns: `{"provider": "acme", "payout_id": "ID", "amount": "Amount", "status": "Status", "paid_on": "Date"}`.
`revise --sign` and `prefer` put your choice on record; `report learning` says what they teach, and changes nothing.

| Exit code | Meaning |
|---|---|
| 0 | done |
| 1 | a bug; details on stderr |
| 2 | wrong use or a bad config |
| 3 | refused, or waiting for something: read `blocked_by` |
| 4 | nothing has that id |
| 5 | failed, cancelled or unhealthy |
| 6 | `--wait` gave up; the work goes on |

## The worker
`clipfactory worker` runs until SIGTERM. One per data directory; a second one refuses to start. The installer writes services for systemd and launchd (`DEPLOYMENT.md`);
`clipfactory-service start|stop|status` works with both. By hand under systemd:
```ini
[Service]
User=clipfactory
Environment=CLIPFACTORY_CONFIG=/etc/clipfactory/config.yaml
ExecStart=/opt/clipfactory/.venv/bin/clipfactory worker
Restart=always
TimeoutStopSec=30
```
- **Jobs.** `source` (prepare, transcribe, analyse, select), one `clip` job for each moment (plan, render, quality check, at most two more edits when the check says what to change), `package`, `ingest`.
  One heavy job (`source`, `clip`) at a time, `resources.light_jobs` small ones beside it. Each job is a process of its own.
- **Crash.** Finished stages are never repeated. At the start the worker kills leftovers of its predecessor, frees their work and removes half-made
  files. A failed try only counts when no stage was finished in it. After `queue.max_attempts` a job is set aside: `status` lists it under
  `failed`, `retry` brings it back.
- **Standing still.** A job that neither reports progress nor uses the CPU for `pipeline.stall_s` is killed with all its helpers and tried again.
  Stages that may wait for a language model get `pipeline.model_wait_s`. `pipeline.job_timeout_s` ends a job that runs in circles.
- **Stop.** SIGTERM gives jobs back to the queue without a lost try, within about 10 seconds. A half-done stage starts over.
- **Logs.** `<data_dir>/run/logs/<job>.log` for 14 days; what happened is in the database and `<data_dir>/events/`.

### When heavy work may start (`resources`)
| Setting | Meaning |
|---|---|
| `threads` | most threads for one job; 0 = half of the cores |
| `gpu` | `off`; `encode` (default): NVENC when nvidia-smi shows room and a test encode works, on a Mac VideoToolbox when its test encode works, else x264; `all`: speech and vision may use NVIDIA too |
| `vram_free_mb`, `gpu_max_busy` | below this free memory, or above this load, the GPU is left alone |
| `windows` | local times when heavy work may start, `["22:00-07:00"]` |
| `yield_to_files`, `yield_to_programs` | start nothing heavy while this file exists or this program runs |
| `cpu_max_busy`, `patience_s` | wait while others use the CPU, but not for ever |
| `ram_free_mb`, `artifacts.min_free_gb` | room that must be left |

All of these are looked at before a heavy job **starts**. A running one finishes. The worker only looks at other programs. It never stops, starts
or swaps them, and it does not ask an engine to load another model for its own sake.

## Blocked work
A blocked job is not an error. It waits, `status` names the permission, campaign or disk that is in the way, and the job is looked at again every
`pipeline.recheck_s`, or at once after `operator confirm` or `operator accept`. When everything left is blocked, `status` shows an alarm and the
event `alarm.idle_blocked` is written once.

- **A permission was checked too long ago:** rendering goes on, packaging waits. Read the source again, then `clipfactory operator confirm ID --note ...`.
- **A rule wants a person to look** (music from others, conditions): `clipfactory operator accept RULE SUBJECT --reason ...`. The rule name is in
  `blocked_by`. A block cannot be accepted away.
- **A bad file** (empty, cut off, no picture) is refused with a note under `quarantined`; your original is not touched. Put a good copy at the same
  path and `retry` the id.
- **The same recording in another file** stops before clips are made. `retry` uses it anyway.

## Who can approve
`decide`, `operator confirm`, `accept` and `accept-terms` ask for a passphrase at a terminal. There is no option or variable for it. We keep a salted
scrypt hash, wait longer after each wrong try from the fifth on, and bind an approval to the SHA-256 of the file that was shown. A new render
needs a new yes. Web pages can trade the passphrase for a token that expires (`Factory.authority.token`).

What that is worth depends on the unix accounts:

| Set-up | Stops | Does not stop |
|---|---|---|
| Agent and factory share an account (default) | mistakes, a model that calls `decide`, prompts that tell it to approve | an agent that writes to the database or replaces the approval file. `doctor` says so |
| Factory has its own account; the agent reaches it only through the HTTP API, or through `sudo` rules for the six verbs | the above, and any change to files, database or approval file | someone who learns the passphrase; root; a bug in the factory |

For the second set-up:
```
useradd --system --home /srv/clipfactory clipfactory
install -d -o clipfactory -g clipfactory -m 700 /srv/clipfactory/data
install -d -o clipfactory -g clipfactory -m 700 /srv/clipfactory/operator      # approval.credential_file: /srv/clipfactory/operator/approval.json
sudo -u clipfactory clipfactory operator set-passphrase --name YOUR_NAME
# /etc/sudoers.d/clipfactory
agent ALL=(clipfactory) NOPASSWD: /opt/clipfactory/bin/agent-verbs
```
`agent-verbs` is a small root-owned script that runs `add`, `run`, `status`, `review`, `retry` or `doctor` and nothing else, with a fixed
`CLIPFACTORY_CONFIG`. Do not allow the `clipfactory` command itself with free arguments: `--config` could name another data directory.
The config file must be writable by the operator only. A test shows that another account can neither read nor replace a file kept this way; the
`sudo` rules and the script have not been tried.

A process on the operator's own terminal can still read what is typed there. Do not type the passphrase in a session that an agent controls.

## Watch folders
```yaml
pipeline:
  settle_s: 10
  watch:
    - {path: /srv/inbox/self, creator_id: self, grant_id: own-footage, niche: podcast, run: true}
```
A video that has not changed for `settle_s` is added under that permission; with `run` three clips are queued. Originals stay where they are.

## Backups
`<data_dir>/clipfactory.db` holds all state. The worker copies it to `<data_dir>/backups` once a day while jobs go on, checks the copy and keeps 14
(`pipeline.backup_hours`, `pipeline.backups_kept`; `paths.backups` can be another disk, and should be). A database is also copied beside itself before
its tables are changed. A failed copy raises `alarm.backup_failed`. To go back: stop the worker, put a copy in place of `clipfactory.db`, remove
`clipfactory.db-wal` and `-shm`, start it. By hand use `Store.backup`, not `cp`, while the worker runs.

The files in `<data_dir>/artifacts` are named by their content and are **not** in these copies.

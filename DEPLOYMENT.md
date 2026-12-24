# Deployment

One command installs the factory on a Mac or a Linux machine, with or without an NVIDIA GPU. It needs no root, opens no port to the network, touches no other
service and starts nothing at boot or login unless you say so.

```
git clone https://github.com/Haadesx/clipping-factory.git && cd clipping-factory
./deploy/install.sh --dry-run        # what it would do
./deploy/install.sh                  # do it
```

**You need:** `git`, [uv](https://docs.astral.sh/uv/getting-started/installation/), `ffmpeg` 6 or newer with libx264 and libass, and 5 GB of disk (12 GB with GPU speech).
On Ubuntu 24.04: `sudo apt install ffmpeg`. On a Mac: macOS 15 or newer and `brew install uv ffmpeg-full`. The first run fetches about 600 MB of libraries and
500 MB of speech and face models and takes a few minutes.

## What goes where
| | `--scope user` (default) | `--scope system` |
|---|---|---|
| Programs | `~/.local/share/clipfactory/releases/<version>-<commit>/`, `current` points to the one in use | `/opt/clipfactory/...` |
| Commands | `~/.local/share/clipfactory/bin/` | `/opt/clipfactory/bin/` |
| Settings, keys | `~/.config/clipfactory/config.yaml`, `clipfactory.env` | `/etc/clipfactory/` |
| Data | `~/.local/share/clipfactory/data` (choose with `--data DIR`) | `/srv/clipfactory/data` |
| Runs as | you | its own account |

A release is built from a commit with the versions in `uv.lock` and never changed afterwards. Settings and data are never written over.

## After the first install
1. `clipfactory quickstart` makes three clips from the bundled sample, to see that it works here. It asks nothing.
2. `clipfactory operator setup`, in your own terminal: passphrase, your permission, a model server if you have one, and the worker starts. It can be stopped and run again.
3. Look through the settings. On a machine that does other work, `resources` matters most: `threads`, `windows`, `yield_to_programs`, `ram_free_mb`, and `vram_free_mb` with NVIDIA.
   Below `artifacts.min_free_gb` of free disk no work starts; the installer sets it to 50, or to a third of what is free when that is less.
4. Start and stop: `clipfactory-service start|stop|status`, the same on both systems. The dashboard: `clipfactory-service start api` (port 8710, this machine only).
5. Only if you want it at boot or login: `clipfactory-service enable`; on Linux also `loginctl enable-linger` when it should run without a login.

## On a Mac
**Nobody has run this on a Mac yet.** The macOS parts were written on Linux and tested there with stand-ins; the CI job "Install and sample clips (macOS)" installs it on
Apple silicon and makes the three sample clips. What it leaves in its artifacts is the evidence. A sleeping laptop, an external disk, the privacy questions below and the quality of VideoToolbox need a real Mac.

- **ffmpeg.** `brew install ffmpeg-full`. Homebrew's plain `ffmpeg` (9.1 on 2026-12-24) is built without libass, freetype, fontconfig and libzimg, so it cannot draw captions;
  its [formula][f1] says that other dependencies belong into [ffmpeg-full][f2], which has all four. `ffmpeg-full` is "keg-only": Homebrew installs it beside the plain one and
  outside `PATH`. The installer finds it and writes its folder into our commands. In a checkout put it on `PATH` yourself:
  `export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"`. `doctor` draws a test word and says so when that fails.
- **Same places** as on Linux: `~/.local/share/clipfactory` and `~/.config/clipfactory`. Logs are in `~/.local/share/clipfactory/logs`.
- **Encoding.** `gpu: encode` uses VideoToolbox when a test encode with the real settings works, and x264 otherwise. The setting that stands for x264's quality is our guess; compare one
  clip with `gpu: "off"` before you trust it.
- **Services** are launchd agents with the names `org.clipfactory.worker`, `.api` and `.backup`. Their files stay in `~/.local/share/clipfactory/launchd`; only `clipfactory-service enable`
  (or `--enable`) puts copies into `~/Library/LaunchAgents`, where macOS starts them at every login. macOS then shows a note about a new background item.
- **Limits.** The worker runs at low priority. macOS has no ceiling for memory as systemd has, so `resources.threads` and `ram_free_mb` are what protects your other programs.
- **Sleep.** While a video is worked on the Mac does not fall asleep by itself; closing the lid still stops it, and it goes on afterwards.
- **An external disk** works: `./deploy/install.sh --data "/Volumes/My Disk/clipfactory"`. When it is not connected, commands say so and the worker tries again every 30 seconds.
  A network folder (SMB, NFS, AFP, WebDAV, sshfs) is refused, because SQLite gets damaged there. The programs themselves cannot live under a path with a space.
- **Questions macOS asks.** A worker that launchd starts may need your permission for a removable disk, for Documents, Desktop or Downloads, and for the local network (a model server on
  another machine). The question names `python3.12`. See `docs/TROUBLESHOOTING.md`, "On a Mac".
- **Not on a Mac:** `--scope system`, the two-account set-up, GPU speech.

[f1]: https://github.com/Homebrew/homebrew-core/blob/HEAD/Formula/f/ffmpeg.rb
[f2]: https://github.com/Homebrew/homebrew-core/blob/HEAD/Formula/f/ffmpeg-full.rb

## Services on Linux
| Unit | Does | Installer starts it |
|---|---|---|
| `clipfactory-worker.service` | the work | with `--start` |
| `clipfactory-backup.timer` | daily: checks the copy of the database, keeps one a week, packs event files | with `--start` |
| `clipfactory-api.service` | dashboard and HTTP API on 127.0.0.1 | never |
| `clipfactory-mcp.service` | the six verbs over HTTP on 127.0.0.1:8711; only when an agent cannot use stdio | never |
| `clipfactory-inbox.timer` | reads manifests of another factory (`docs/SHARED_MEDIA.md`) | never |

- **Limits.** Three quarters of the cores, half of the memory (at most 32 GB), low CPU and disk priority, and first to be killed when memory runs out.
  A job that runs out of memory fails alone. Change them with `systemctl --user edit clipfactory-worker`. `IOWeight` has no effect in a user service unless
  your system hands the `io` controller to users; the low priority works anyway.
- **Walls.** System services see a read-only system, no home folders and only their data folder; `api` and `mcp` cannot be reached from outside even with a wrong
  setting. User services get the part of this that Linux allows without privileges.
- **Logs.** `journalctl --user -u clipfactory-worker`; journald limits their size. Job logs are in `<data>/run/logs` for 14 days, event files are packed after 7 days
  and removed after 180; the database keeps the events.

## Machine with an RTX 5090
The installer sees the card through `nvidia-smi` and adds faster-whisper with NVIDIA's cuBLAS and cuDNN (about 2 GB, under NVIDIA's own licence terms).
The settings start careful: `gpu: encode` uses NVENC only when a test encode works and 1500 MB are free, everything else stays on the CPU. Your language model is
never stopped or swapped. Before you allow more, measure once and keep the report:

```
P=~/.local/share/clipfactory; set -a; . ~/.config/clipfactory/clipfactory.env; set +a
CLIPFACTORY_CONFIG=~/.config/clipfactory/config.yaml CLIPFACTORY_MODELS=$P/models $P/current/.venv/bin/python $P/current/scripts/validate_rig.py \
    --video YOUR_OWN_TALK.mp4 --llm rig-qwen4
```
It checks NVENC against x264 (speed, SSIM, size), NVDEC, speech on CUDA (speed, memory, agreement with the CPU engine), life beside the loaded model, the operator
exam, seconds per clip and power draw. `--llm` names the model that is loaded now. When `whisper` and `neighbours` pass, `gpu: all` is worth a try.

## Two accounts: approval that an agent cannot fake
With one account the passphrase stops mistakes, not a determined program (`docs/SECURITY.md`). With two, the agent can run six verbs and nothing else.

```
sudo useradd --system --home-dir /srv/clipfactory --shell /usr/sbin/nologin clipfactory
sudo env "PATH=$PATH" ./deploy/install.sh --scope system
echo 'AGENT ALL=(clipfactory) NOPASSWD: /opt/clipfactory/bin/agent-verbs, /opt/clipfactory/bin/agent-mcp' | sudo install -m 440 /dev/stdin /etc/sudoers.d/clipfactory
sudo visudo -cf /etc/sudoers.d/clipfactory
sudo -u clipfactory /opt/clipfactory/bin/clipfactory operator setup
```
`AGENT` is the account the agent runs under. It must not have other `sudo` rights, and you must not type the passphrase in a session that it controls.
The agent then uses `sudo -n -u clipfactory /opt/clipfactory/bin/agent-verbs status`. Files it hands over must be readable for `clipfactory`; put them in a shared
folder such as `/srv/inbox`. Finished clips are visible to you in the dashboard, not to the agent as files.

## Upgrade and rollback
```
git pull && ./deploy/install.sh        # build, try on a copy of the database, stop our services, save the database, migrate, switch, start
./deploy/install.sh list
./deploy/install.sh rollback
```
If anything fails, the version before and its database come back by themselves. Three versions are kept. When the newer version changed the database layout, rollback
asks for `--restore-db`: the copy from before the upgrade returns, and what happened since is set aside in a file beside it, not merged.
Local changes that are not committed are not installed.

## Backups
The database holds all state, `<data>/backups` holds its copies: 14 days, 8 weeks, and one before each upgrade. Copy that folder to another disk; nothing here does.
The videos in `<data>/artifacts` are not in it. To go back: stop the worker, `clipfactory-maintain restore FILE`, start it. The present database is moved aside.

## Docker
```
export CLIPFACTORY_CONFIG_FILE=$PWD/deploy/docker/config.local.yaml; cp deploy/docker/config.yaml "$CLIPFACTORY_CONFIG_FILE"
dc="docker compose -f deploy/docker/compose.yaml"            # with a GPU add: -f deploy/docker/compose.nvidia.yaml
$dc build && $dc run --rm worker python scripts/fetch_models.py --dest /models && $dc up -d worker
$dc exec worker clipfactory doctor
```
Videos go into `deploy/docker/inbox` (or `CLIPFACTORY_INBOX`), which appears as `/inbox`. The GPU file asks for the `video` capability; without it a container has CUDA but no
NVENC. The container has a read-only system, no privileges and no published port, and does not come back after a reboot. It cannot see your other programs, so
`yield_to_programs` does nothing there; use `yield_to_files` or `windows`.

## Take it away
`clipfactory-service disable; clipfactory-service stop; clipfactory-service stop backup`, then delete `~/.local/share/clipfactory`, `~/.config/clipfactory` and on Linux
`~/.config/systemd/user/clipfactory-*`.
The data is inside that folder unless you chose another place with `--data`.

## What was tried, and what was not
Tried on 2026-12-24 on Ubuntu 24.04 without a GPU: install into an empty home, one real clip by the installed worker, upgrade with a new database layout, rollback with and
without the database, a version that fails before and after the switch, user and system services under a running systemd (start, crash and restart, upgrade while
running), the two-account set-up with `sudo`, the container on the CPU. The same video gave the same file, byte for byte, in all of them.
With `clipfactory-service` and the macOS road on Linux: the worker killed with `kill -9` at every step, launchd replaced by a stand-in of 40 lines.
Not tried: anything on a Mac, on a real GPU, the NVIDIA container, a real reboot with `--enable`, `IOWeight`, Debian, other distributions.

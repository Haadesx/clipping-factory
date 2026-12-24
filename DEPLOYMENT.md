# Deployment

One command installs the factory on a Linux machine, with or without an NVIDIA GPU. It needs no root, opens no port to the network, touches no other
service and starts nothing at boot unless you say so.

```
git clone https://github.com/Haadesx/clipping-factory.git && cd clipping-factory
./deploy/install.sh --dry-run        # what it would do
./deploy/install.sh                  # do it
```

**You need:** Linux with Python 3.10 or newer to run the installer, `git`, `ffmpeg` 6 or newer with libx264 (`sudo apt install ffmpeg` on Ubuntu 24.04),
[uv](https://docs.astral.sh/uv/getting-started/installation/), 5 GB of disk (12 GB with GPU speech). The first run fetches about 600 MB of libraries and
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
1. `clipfactory operator set-passphrase --name YOUR_NAME`, in your own terminal.
2. Record and confirm a permission: `docs/OPERATIONS.md`, "Set up".
3. Look through the settings. On a machine that does other work, `resources` matters most: `threads`, `windows`, `yield_to_programs`, `vram_free_mb`.
4. Start: `systemctl --user start clipfactory-worker clipfactory-backup.timer`. The dashboard: `clipfactory-api` (port 8710, this machine only).
5. Only if you want it at boot: `./deploy/install.sh --enable`, and `loginctl enable-linger` for a user service that should run without a login.

## Services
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
sudo -u clipfactory /opt/clipfactory/bin/clipfactory operator set-passphrase --name YOUR_NAME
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
`systemctl --user disable --now clipfactory-worker clipfactory-backup.timer`, delete `~/.config/systemd/user/clipfactory-*` and `~/.local/share/clipfactory`.
The data is inside that folder unless you chose another place with `--data`.

## What was tried, and what was not
Tried on 2026-12-24 on Ubuntu 24.04 without a GPU: install into an empty home, one real clip by the installed worker, upgrade with a new database layout, rollback with and
without the database, a version that fails before and after the switch, user and system services under a running systemd (start, crash and restart, upgrade while
running), the two-account set-up with `sudo`, the container on the CPU. The same video gave the same file, byte for byte, in all of them.
Not tried: anything on a real GPU, the NVIDIA container, a real reboot with `--enable`, `IOWeight`, Debian, other distributions.

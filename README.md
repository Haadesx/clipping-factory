# clipping-factory

Turns long videos **you may use** into finished vertical clips with captions, checks each one, and waits for your yes. Runs on your own Mac or Linux machine, alone or
operated by an agent such as [Hermes](https://github.com/NousResearch/hermes-agent). A language model helps but is not needed. It does not publish, spend or sign up for anything.

## Let Hermes do it
Paste this into a new Hermes chat on the machine that shall make the clips:

> Set up the clip factory on this machine. One step at a time; show me what each step prints, and stop when one fails.
> 1. `git clone https://github.com/Haadesx/clipping-factory.git ~/clipping-factory` (if it exists: `git -C ~/clipping-factory pull`)
> 2. `cd ~/clipping-factory && ./deploy/install.sh --dry-run`. Show me the list and wait for my yes. If it wants `uv` or another `ffmpeg`, show me its line and ask before you install it.
> 3. `./deploy/install.sh`, with 20 minutes of time or in the background. No sudo, no `--enable`.
> 4. `~/.local/share/clipfactory/bin/agent-verbs quickstart`. It answers at once and works by itself. Ask again with the same command every few minutes until `state` is `finished`, then give me the three files to watch.
> 5. `mkdir -p ~/.hermes/skills/media && cp -R ~/.local/share/clipfactory/current/hermes/skills/clipping-factory ~/.hermes/skills/media/`, then load the skill `clipping-factory`.
> 6. Stop, and ask me to run this in my own terminal: `~/.local/share/clipfactory/bin/clipfactory operator setup`
>
> Never ask me for the passphrase, never approve a clip for me, and stop no other program or model server.

## Or by hand
```
brew install uv ffmpeg-full          # macOS 15+. Ubuntu 24.04: sudo apt install ffmpeg pipx && pipx install uv
git clone https://github.com/Haadesx/clipping-factory.git && cd clipping-factory && ./deploy/install.sh
export PATH="$HOME/.local/share/clipfactory/bin:$PATH"
clipfactory quickstart               # three clips from the bundled sample; no questions, no model, 5 to 15 minutes
clipfactory operator setup           # once: passphrase, "my own footage", model server if you have one, worker
clipfactory add MY_VIDEO.mp4 --creator self --grant own-footage      # prints a use_id
clipfactory run USE_ID --clips 3
clipfactory review                   # the clips, where to watch them, and what the check said
clipfactory decide CLIP_ID approve   # writes the folder you post from
```
On a Mac plain `brew install ffmpeg` is not enough: it cannot draw captions ([why](DEPLOYMENT.md#on-a-mac)).

## Where it stands (2026-12-24)
| | |
|---|---|
| Works, tried on Linux | the whole line from file to checked clip, on six self-made test videos: 29 of 29 clips passed our own quality check ([pilot](docs/PILOT.md)) |
| Written, not yet proven | **macOS**: the parts were tested with stand-ins on Linux; the CI jobs for macOS are the proof, so look whether they are green. NVIDIA encoding, and a live language model |
| Not known | whether anybody watches the clips. Nothing has been posted, and nothing has earned money. Real camera footage has not been through the pilot |

Posting is by hand. The upload code is off, and needs a permission, a passed check, your approval and a switch in the config file.

## More
| You want to | Read |
|---|---|
| install, upgrade, roll back, start it at login, take it away | [DEPLOYMENT.md](DEPLOYMENT.md) |
| connect Hermes or another agent, with the models on another machine | [HERMES_INTEGRATION.md](HERMES_INTEGRATION.md) |
| run it every day | [docs/OPERATIONS.md](docs/OPERATIONS.md), [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) |
| know what an agent can and cannot do | [docs/SECURITY.md](docs/SECURITY.md) |
| know whether clipping makes money, with sources | [docs/commercial/GO_NO_GO.md](docs/commercial/GO_NO_GO.md) |
| change the code | [SPEC.md](SPEC.md), [docs/adr](docs/adr), [LESSONS.md](LESSONS.md) |

Research documents are dated snapshots of public sources, not legal advice, and describe third parties only from the pages they cite.

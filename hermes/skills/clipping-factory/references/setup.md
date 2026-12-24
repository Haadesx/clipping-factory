# Installing, when the person asks for it

On macOS (15 or newer) and Linux the same. Steps marked PERSON are theirs. The factory belongs on the machine that has the videos;
language models may be on another one.

1. `git clone https://github.com/Haadesx/clipping-factory.git ~/clipping-factory && cd ~/clipping-factory`
2. `./deploy/install.sh --dry-run` and show the person the list. Go on when they say yes. If it stops because something is missing
   (`uv`, or on a Mac `ffmpeg-full`; plain `ffmpeg` from Homebrew cannot draw captions), show its line and ask before you install it.
3. `./deploy/install.sh` takes several minutes: give it 20, or run it in the background. It ends with the lines of `doctor`.
4. `~/.local/share/clipfactory/bin/agent-verbs doctor`. Report every line that is not `good`, with its `fix`.
5. `~/.local/share/clipfactory/bin/agent-verbs quickstart`, and the same again every few minutes until `finished`. Give the person the
   three files. This works before step 6.
6. PERSON, in their own terminal: `~/.local/share/clipfactory/bin/clipfactory operator setup`. It asks for a passphrase, for their yes to
   "my own footage", for the address of a model server if there is one, and starts the worker. It ends with a line for you.

Never add `--enable` (start at boot or login) unless the person asked for that in words. Never use sudo for this. If a step fails, show
the last lines and stop. The installer puts the old version back by itself.

Later, for the person: `clipfactory-service start`, `stop`, `status`, and `enable` for every login. An upgrade is `git pull` and
`./deploy/install.sh`; copy this skill again afterwards if it was copied and not linked.

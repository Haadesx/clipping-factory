# Installing, when the person asks for it

You may do steps 1 to 4 when the person asked you to install the factory on this machine. Steps marked PERSON are theirs.

1. `git clone https://github.com/Haadesx/clipping-factory.git && cd clipping-factory`
2. `./deploy/install.sh --dry-run` and show the person the list. Go on when they say yes.
3. `./deploy/install.sh` It ends with the lines of `doctor` and says what is left.
4. `~/.local/share/clipfactory/bin/clipfactory doctor`. Report every line that is not `good`.
5. PERSON, in their own terminal: `clipfactory operator set-passphrase --name THEIR_NAME`
6. PERSON: record the permission and confirm it (`docs/OPERATIONS.md`, "Set up").
7. PERSON: start the worker: `systemctl --user start clipfactory-worker`

Never add `--enable` (start at boot) unless the person asked for that in words. Never use sudo for this. If a step fails, show
the last lines and stop. The installer puts the old version back by itself.

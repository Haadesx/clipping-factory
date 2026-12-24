# Security

## What has to stay true
1. Nothing is approved, confirmed or accepted without the person.
2. Nothing is published or paid without the person's switches in the config file.
3. The factory cannot harm other programs on the machine.
4. Keys and private addresses do not leave the machine, and never enter this repository.

## Who might break it, and what stops them
| Threat | Wall | Tested |
|---|---|---|
| The agent's model decides to approve | approval needs the passphrase at a terminal or in the dashboard; MCP, SDK and `agent-verbs` have no such verb, `operator setup` refuses to run without a terminal, and no field for it | `tests/unit/hermes/test_mcp.py`, `tests/unit/deploy/test_install.py` |
| The agent edits the database, the approval file or the config | two accounts (`DEPLOYMENT.md`). **With one account nothing stops it**, and `doctor` says so | by hand, 2026-12-24, with `sudo` and a second account |
| The agent points the command at another factory or changes settings through variables | `agent-verbs` clears `CLIPFACTORY*`, `PYTHON*` and `LD_*` and refuses `--config`; the two switches can only be turned on in the file | tests |
| The agent uses the sample's permission for another file | `quickstart` takes no file name; the permission names one SHA-256 and the rule `rights.grant.other_file` blocks every other file at every step; its clips cannot leave their folder | `tests/unit/orchestrator/test_quickstart.py` |
| Orders hidden in a transcript, title or manifest | they reach a model only inside marked data blocks; the model has no verb that matters; the operator exam has a task for it | the exam with scripted operators. **No real model yet** |
| A broken or hostile video file | probing and rendering read local files only, with timeouts; system services see a read-only system and no home folders | media tests. A bug in ffmpeg's decoders is still a risk: keep it updated |
| Another factory's manifest names a file elsewhere or claims a permission | paths are resolved and must stay in the shared folder; the checksum must fit; the permission comes from our own rules file | `tests/unit/deploy/test_shared_inbox.py` |
| Someone on the network | API and MCP listen on 127.0.0.1; MCP accepts no other address; both need a token or a sign-in and check the Host header; system services also refuse outside addresses in the kernel | tests; the listening address was checked in a running service |
| A bad library or model | locked versions with hashes in `uv.lock`, pinned checksums in `config/models.lock.json`, a container base pinned by digest, CI actions pinned by commit | CI, installer |

`agent-verbs` in the one-account set-up is a seat belt, not a lock: a program that runs as you can start anything you can.

## The passphrase
It is stored as a salted scrypt hash, asked for at a terminal only, and an approval is bound to the SHA-256 of the file that was shown. A wrong guess costs time. A program on the same
terminal can read what you type, so use a terminal the agent does not control. If it ever appears in a chat, set a new one.

## Keys
`clipfactory.env` holds them (`operator setup` writes the model server's address and key there), readable by the factory's account only. The config file only names variables. Logs, events and answers are masked. `scripts/validate_rig.py` removes addresses,
host names and home folders from its report. CI searches every commit for keys and private addresses; run `python deploy/ci/checks.py history` before you push.

## Network
The factory talks to the model servers in your config and to nothing else while it works. The installer and `fetch_models.py` download from PyPI, GitHub and, for GPU speech, Hugging Face.
No telemetry.

## Reporting a problem
Open a private security advisory on GitHub ("Security", "Report a vulnerability"). Do not put details into a public issue.

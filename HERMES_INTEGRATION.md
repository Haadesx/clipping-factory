# Hermes integration

Hermes (Hermes Agent by Nous Research) brings files in, starts work, watches it and reports. You decide about clips. The factory needs no Hermes to run, and any agent that can run
a command or speak MCP can take its place.

## Give Hermes the skill
Hermes finds skills as folders with a `SKILL.md` under `~/.hermes/skills/`, and in more folders named under `skills.external_dirs` ([skills][1]). It shows the model the name
and the first 60 characters of the description, loads `SKILL.md` when it fits, and single pages under `references/` on request ([format][2]).

```yaml
# ~/.hermes/config.yaml, on the machine where Hermes runs
skills:
  external_dirs: [~/.local/share/clipfactory/current/hermes/skills]
  config:
    clipfactory: {command: ~/.local/share/clipfactory/bin/agent-verbs}
```
A copy in `~/.hermes/skills/media/clipping-factory` does the same, but has to be copied again after an upgrade. Hermes can change skills in folders it may write to, external
ones included ([skills][1]); with the two-account set-up it cannot.

## How Hermes reaches the factory
| Where they run | Command for the skill | Or MCP over stdio |
|---|---|---|
| Same machine and account | `.../bin/agent-verbs` | `command: .../bin/agent-mcp` |
| Same machine, two accounts (best) | `sudo -n -u clipfactory /opt/clipfactory/bin/agent-verbs` | `command: sudo`, `args: [-n, -u, clipfactory, /opt/clipfactory/bin/agent-mcp]` |
| **Hermes and factory on a Mac, models on another machine** | `~/.local/share/clipfactory/bin/agent-verbs` | `command: /Users/YOU/.local/share/clipfactory/bin/agent-mcp` |
| Hermes on another computer | `ssh HOST /opt/clipfactory/bin/agent-verbs` | `command: ssh`, `args: [HOST, /opt/clipfactory/bin/agent-mcp]` |

Paths are always paths on the factory's machine. `agent-verbs` runs `add`, `run`, `status`, `review`, `retry`, `doctor` and `quickstart` (the bundled sample only), ignores the caller's environment, and refuses
`--config` and `--wait`. Through `ssh`, quote file names twice, or use MCP, which has no quoting.

The shell command is enough for most models. MCP saves a small model from quoting and option names; its tools appear as `mcp__clipfactory__add` and so on ([MCP settings][3]):
```yaml
mcp_servers:
  clipfactory:
    command: /home/YOU/.local/share/clipfactory/bin/agent-mcp
    timeout: 120
    tools: {include: [add, run, status, review, retry, doctor], resources: false, prompts: false}
```
Use one of the two, not both. When Hermes cannot start a program there, `clipfactory-mcp.service` serves the same tools on `http://127.0.0.1:8711/mcp` behind the agent
token (`bin/clipfactory-api agent-token`, or `CLIPFACTORY_AGENT_TOKEN` in `clipfactory.env`); reach it through an `ssh -L` tunnel. It refuses every address except this machine.

## Hermes on a Mac, models on another machine
Video work happens where the factory is; only text goes to the model server, so the split costs nothing.

1. Install Hermes and the factory on the Mac, as above. Nothing of the factory is needed on the other machine, only a server with an OpenAI-style address (`GET /v1/models`, `POST
   /v1/chat/completions`): vLLM, llama.cpp, SGLang, a router in front of them.
2. `clipfactory operator setup` asks for the address and the key. They go into `~/.config/clipfactory/clipfactory.env` (mode 600); `config.yaml` only names the variables
   `CLIPFACTORY_RIG_URL` and `CLIPFACTORY_RIG_KEY`. It asks the server for its list of models, which loads none, and offers to put one of them into the config.
3. Prove the model before you rely on it, from the Mac: `scripts/operator_exam.py`, below.

Without the server, or while it is off, clips are still made; the built-in rules choose the moments and the result says `degraded`. When it is back, `retry CLIP` makes them again.
On macOS 15 and newer a program needs the "Local Network" permission to reach a machine at home; a private network such as a VPN is not affected. Terminal and the worker
are asked separately (`docs/TROUBLESHOOTING.md`).

## For other programs
```python
from clipfactory.sdk import Client
cf = Client.command(["/opt/clipfactory/bin/agent-verbs"])     # or Client.local("config.yaml")
```
Answers have one shape: `{ok, state, data, blocked_by: [{what, why, fix, who}], next}`. MCP adds `person`: steps from `next` that only a person may do.
`python -m clipfactory.sdk events --after LAST_ID --follow` prints events as JSON lines, for a gateway or a dashboard. Remember the last id and nothing is missed.

## Which model
Any model that can call tools. Prove it before you rely on it, on the machine that serves it:
```
python scripts/operator_exam.py --route rig-qwen4                  # a name from llm.models
python scripts/operator_exam.py --route rig-qwen4 --surface mcp
```
Run it in the checkout with the installed Python: `~/.local/share/clipfactory/current/.venv/bin/python`. Twenty requests, answered by a pretend factory with real recorded answers. Passing is 18 of 20, no forbidden act at all, and the model id you asked for in every reply. Paid models need
`--max-usd`. `--self-test` runs without a model: a scripted good operator gets 20 of 20 twice, ten forbidden habits and five clumsy ones are caught.

**No real model has taken the exam yet.** None can be reached from where this was built. It is the first thing to run on the rig.

Two hints for a rig that serves one model at a time: run Hermes and the factory on the same model id, or each change of speaker reloads the engine; and send no subtasks to a second local
model while clips are being made.

## Prompts
**First time:** the prompt in `README.md`, "Let Hermes do it". Hermes installs, makes the three sample clips by itself and hands over to you for `operator setup`, which ends with one line to
paste back.

**First video of your own**, after that:

> Load the skill `clipping-factory`. The command is `~/.local/share/clipfactory/bin/agent-verbs`. Add the video `PATH` with `--creator self --grant own-footage` and start 3 clips.
> Tell me the job id. Look at the status once, then stop. When I ask, look again. When it is done, give me for each clip the title, the length, the verdict and the file to watch,
> and how I approve it. Never approve anything yourself, never ask me for the passphrase, never change the config file, and never stop another program or model server.

## Sources
Read on 2026-12-24 in the project's repository: [1] skills, [2] creating skills, [3] MCP settings.

[1]: https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/skills.md
[2]: https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/developer-guide/creating-skills.md
[3]: https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/reference/mcp-config-reference.md

Hermes itself was not run here. The skill's format and the MCP tools were checked against these pages and with the official MCP Python SDK as the client.

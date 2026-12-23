# Model providers

Any model, or none. Code asks for a *task*; configuration decides who answers; a checked object comes back, or
`NoProvider`, and then the caller takes its deterministic path.

```python
from clipfactory.providers import LLM, NoProvider

llm = LLM(cfg, store, events=events)
try:
    moments, usage = llm.complete("propose_moments", {...}, images=None)
except NoProvider:                     # also covers BudgetExceeded
    moments = deterministic_windows()
```

Wrong variables or a text longer than the task allows raise `TaskInputError`. That is a bug in the caller, so nothing
falls back. Every request is written to `llm_usage` by `LLM` itself; do not record the returned `usage` again.

## The three files
| File | Says |
|---|---|
| `config/tasks.yaml` | what a task needs: input and output schema, prompt, capabilities, context limit, timeout, retries, repair turns, cost ceilings, validators, minimum measured quality |
| `config/clipfactory.yaml`, `llm:` | providers, models, prices, routes, budget. Example: `config/clipfactory.example.yaml` |
| environment | keys and private addresses |

Changing provider is an edit to `llm.routes`. Order: `llm.routes.<task>`, else the task's own `fallback`, else
`llm.routes.default`.

## What happens in one call
1. Skip a model that lacks a capability, has too small a context, was measured below `quality.min_eval`, is cooling down after failures, or does not fit the budget. A model with no measurement runs, and `usage.unmeasured` says so.
2. Ask. Take the JSON out of the reply: leading think blocks, code fences and surrounding prose are dropped. Text that was cut short is never completed by guesswork.
3. Validate against the schema, then the task's validators. Problems go back once, in words, for a corrected answer.
4. Still wrong, or down, slow or rate limited: next model. End of route: `NoProvider`, with what was tried.

| Failure | Here | Then |
|---|---|---|
| connection refused, 5xx | `retries` more tries with backoff | next model; 3 in a row pause this model for 60 s |
| timeout | no second try | next model; counts towards the pause |
| 429 | wait if `Retry-After` is 5 s or less | next model; provider left alone until then |
| 401, 403, 402 | no retry | provider paused for 15 min |
| context too long, 400 | no retry (400 first tries the simpler output modes) | next model |

Health is kept per process. Budget, usage and engine turns are shared by all processes through the database.

**Who really answered.** The model id in the server's reply is stored beside the one requested. A difference sets
`usage.model_mismatch`, writes an `llm.model_mismatch` event and, with `on_mismatch: reject`, moves on. If an API
answers under a legitimate other name, list it under `accept_reported`. CLIs do not say who answered
(`usage.model_reported` is false).

**One engine at a time.** With `single_engine: true`, our processes agree through a lease: calls for the same model run
together, another model waits until the first goes quiet or has had `engine_max_hold_s`. For batches use
`llm.complete_many([Call(...), ...])`: it groups by model id, starts with the loaded one, and saves fallbacks for a
second round. Other programs on the same server are not part of this agreement.

**Money.** `billing: api` uses the price table (USD per million tokens), including cached input and peak hours. Before a
paid call its worst case is set aside, so parallel workers cannot jointly overspend; a paid call that timed out counts
at that worst case. The day starts at 00:00 UTC. `billing: electricity` is watts x time x tariff, per request, so
parallel requests over-count; it is reported but not limited by the budget. `billing: subscription` costs 0 per call.

## Structured output
`structured: auto` tries `json_schema`, then `json_object`, then the prompt alone, and remembers what worked. The schema
is in the prompt in every mode.

| Server | Documented support | Source (read 2026-12-23) |
|---|---|---|
| DeepSeek API | `text` and `json_object` only; the prompt must contain the word "json"; content can come back blank | [JSON output](https://api-docs.deepseek.com/guides/json_mode/), [chat completions](https://api-docs.deepseek.com/api/create-chat-completion/) |
| vLLM | `response_format: {type: json_schema, json_schema: {name, schema}}`; thoughts arrive in `message.reasoning` when a reasoning parser is on | [structured outputs](https://docs.vllm.ai/en/latest/features/structured_outputs/) |
| llama.cpp server | `json_object`, `json_schema`, and the OpenAI wrapper form; `chat_template_kwargs: {"enable_thinking": false}`; thoughts in `message.reasoning_content` | [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) |
| the owner's Basalt engine | not checked; `auto` finds out | - |

DeepSeek details used in the example: model ids `deepseek-flash` and `deepseek-v4-pro`, thinking on unless switched off,
prices doubled in peak hours ([pricing](https://api-docs.deepseek.com/quick_start/pricing/)), blank keep-alive lines
while waiting ([rate limit](https://api-docs.deepseek.com/quick_start/rate_limit/)). Prices change: `checked_on` says
when ours were read.

## Subscription CLIs
Allowed: starting **your own, officially installed CLI, signed in by you**, and reading what it prints. Not allowed, and
not built: reading its stored login, copying its token, or calling the service behind it with those credentials.

**Check the provider's terms before you route anything there.** Some plans exclude automated or commercial use, or use
through other software. This project has not checked any plan's terms for you.

| CLI | Non-interactive form | Notes | Source (read 2026-12-23) |
|---|---|---|---|
| Command Code | `cmd -p`, prompt on stdin, `--model`, `--output-format json` (last line holds `finalText`) | file writes and shell commands are blocked by default; never add `--yolo` | [headless mode](https://commandcode.ai/docs/core-concepts/headless) |
| OpenCode | `opencode run --model provider/model`, prompt on stdin | permission requests are rejected unless `--auto` is given; do not give it | [commands](https://opencode.ai/docs/cli/commands/); stdin and permissions from the source: [run.ts](https://github.com/anomalyco/opencode/blob/dev/packages/cli/src/run/run.ts), [noninteractive.ts](https://github.com/anomalyco/opencode/blob/dev/packages/cli/src/run/noninteractive.ts) |

The program is started without a shell, in an empty temporary directory, with a short list of environment variables
(more by name in `env_pass`), and is killed with its children on timeout. These are coding agents and may still read
files elsewhere, so do not route tasks with untrusted transcripts to a CLI that has file or shell permissions.
Neither CLI was run while building this; try each one by hand first.

## Keys
`api_key_env: NAME` or `api_key_cmd: [program, arg]`. A literal key in the file is refused, a key is never sent over plain
http to a public host, and keys are masked in errors and events. `tests/unit/core/test_secrets_in_repo.py` fails when a
key or a private address is about to be committed.

## The owner's rig
In the example as provider `rig`: model ids, context sizes and the one-engine rule come from the pipeline state brief of
2026-12-17. Set `CLIPFACTORY_RIG_URL` (ending in `/v1`) and `CLIPFACTORY_RIG_KEY`. The 750 W and 0.20 USD/kWh are
assumptions. Nothing here has been run against the rig yet.

## No model running
Provider kind `replay` plays recorded answers (`mode: record` with an `upstream` makes them). Recordings contain the
prompt, so keep them as private as the footage. `routes: {default: [none]}` turns language models off.

## Adding a task
Add a schema (in `providers/schemas.py`, or name yours as `clipfactory.module:Class`), an entry in `tasks.yaml`, and if
needed a check with `@validator("name")`. Put text from outside in `{{ data: name }}` slots: it is fenced and declared to
be material, which lowers the risk of instructions hidden in a transcript but does not remove it. Use
`llm.fingerprint(task)` in the stage key.

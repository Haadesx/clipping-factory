# Models, cost and limits

## Which model does what
You do not choose a model for each job. The owner's config lists routes; the factory asks the first model that is up and
falls back to the next, and in the end to rules without any model. `clipfactory doctor`, line `language models`, says which are ready.

| Work | Done by |
|---|---|
| speech to text, faces, cuts, framing, captions, rendering | programs, no language model |
| choosing moments, hooks, titles, judging the story | the routes in the config |
| your own thinking | your model. A mid-size local model is enough for this skill |

- `run --selector auto` (default) uses the routes. `--selector code` uses no language model. Use `code` only when the person asks.
- A model server that holds one model at a time must not be made to switch while the factory works. If you hand out subtasks,
  keep them on the model that is loaded.
- A clip marked `degraded` with "no language model" is not broken. When the model is back, `retry` makes it better.

## Cost
- Local models cost electricity. Paid models have a daily limit in the config (`llm.budget.daily_usd`). At the limit the factory
  falls back by itself. That is not an error, and you never raise it.
- One `run` with 3 clips is the normal size. Ask before more than 10 clips from one video.

## Money
- `estimated`, `pending` and `approved` are not income. Only `received` is. Never add them up.
- You never pay, buy, sign up, accept terms, submit to a campaign or enter a key.
- Work that someone pays for needs `add ... --campaign ID --paid`. Only the person can say that it is paid.

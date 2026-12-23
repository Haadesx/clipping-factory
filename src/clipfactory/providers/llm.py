"""``LLM.complete(task, variables)``: a checked pydantic object and what it cost, or ``NoProvider``.

For each model in the task's route, in order: is it able, healthy, affordable and free? Then ask, parse, validate and
if needed ask once for a repair. Anything short of a valid answer moves on to the next model. The end of every route
is ``none``, which raises ``NoProvider`` so the caller takes its deterministic path.

Every request sent is one row in ``llm_usage`` with the model asked for and the model the server says answered.
Do not record the returned usage again.
"""
from __future__ import annotations

import os
import random
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from ..core.config import (
    CommandProvider,
    Config,
    ConfigError,
    ModelConfig,
    OpenAICompatProvider,
    Price,
    ReplayProvider,
)
from ..core.db import Store
from ..core.events import Events
from ..core.ids import content_hash, new_id
from ..core.models import MICRO, Usage
from .base import (
    Adapter,
    Attempt,
    BudgetExceeded,
    ChatRequest,
    ChatResult,
    Image,
    NoProvider,
    ProviderError,
    TaskInputError,
)
from .command import Command
from .health import Breaker
from .jsonx import NoJson, extract_json
from .openai_compat import OpenAICompat
from .replay import Replay
from .tasks import TaskSpec, load_tasks

IMAGE_TOKENS = 1200                                      # planning figure for one frame; the server's count replaces it


class LLMUsage(Usage):
    """Totals over every request this call made; ``provider`` and ``model`` are the ones that answered."""
    call_id: str = ""
    route: str = ""
    billing: str = "api"
    requested_model: str = ""
    model_reported: bool = False                         # False: the provider does not say who answered
    model_mismatch: bool = False
    tokens_estimated: bool = False
    unmeasured: bool = False                             # the task sets min_eval and this model has no score for it
    repaired: bool = False
    fallbacks: list[str] = []


@dataclass(frozen=True)
class Call:
    task: str
    variables: Mapping[str, Any] | BaseModel
    images: Sequence[Any] | None = None


@dataclass
class _Job:
    spec: TaskSpec
    messages: list[dict[str, str]]
    variables: BaseModel
    images: list[Image]
    chain: list[str]
    call_id: str = field(default_factory=lambda: new_id("llm"))
    attempts: list[Attempt] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    api_micros: int = 0
    cost_micros: int = 0
    wall_s: float = 0.0
    estimated: bool = False
    answer: tuple[BaseModel, LLMUsage] | None = None


class LLM:
    def __init__(self, cfg: Config, store: Store, *, events: Events | None = None, tasks: Mapping[str, TaskSpec] | None = None,
                 env: Mapping[str, str] | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.cfg, self.store, self.events, self.sleep = cfg.llm, store, events, sleep
        self.env = os.environ if env is None else env
        self.tasks = dict(tasks) if tasks is not None else load_tasks(cfg.llm.tasks_file or "config/tasks.yaml")
        for source, routes in (("llm.routes", self.cfg.routes), ("tasks", {k: t.fallback or [] for k, t in self.tasks.items()})):
            for task, chain in routes.items():
                if task != "default" and task not in self.tasks:
                    raise ConfigError(f"{source} names a task '{task}' that tasks.yaml does not define")
                if unknown := [a for a in chain if a != "none" and a not in self.cfg.models]:
                    raise ConfigError(f"{source}.{task} names '{unknown[0]}', which is not listed under llm.models")
        self.breaker = Breaker(self.cfg.breaker.failures, self.cfg.breaker.cooldown_s)
        self._adapters: dict[str, Adapter] = {}
        self._limits = {k: threading.BoundedSemaphore(p.max_parallel) for k, p in self.cfg.providers.items()}
        self._guard = threading.RLock()

    def close(self) -> None:
        for a in self._adapters.values():
            a.close()

    def __enter__(self) -> LLM:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -------------------------------------------------------------- public
    def complete(self, task_name: str, variables: Mapping[str, Any] | BaseModel, images: Sequence[Any] | None = None) -> tuple[Any, LLMUsage]:
        job = self._prepare(Call(task_name, variables, images))
        for alias in job.chain:
            self._try(job, alias)
            if job.answer:
                return job.answer
        raise self._give_up(job)

    def complete_many(self, calls: Sequence[Call]) -> list[tuple[Any, LLMUsage] | Exception]:
        """Many calls with as few model swaps as possible; results in the order given, errors in place.

        Each round gives every open call its next model and works through them model by model, starting with the one
        already loaded. A call that fails waits for the next round, so a fallback never swaps an engine mid-batch.
        """
        out: list[Any] = [None] * len(calls)
        jobs: dict[int, _Job] = {}
        for i, call in enumerate(calls):
            try:
                jobs[i] = self._prepare(call)
            except (TaskInputError, KeyError) as e:
                out[i] = e
        turn = dict.fromkeys(jobs, 0)
        while jobs:
            groups: dict[str, list[int]] = {}
            for i, job in jobs.items():
                groups.setdefault(job.chain[turn[i]] if turn[i] < len(job.chain) else "", []).append(i)
            for i in groups.pop("", []):
                out[i] = self._give_up(jobs.pop(i))
            loaded = {f"{p}/{self.store.permit_group(f'engine:{p}')}" for p, c in self.cfg.providers.items() if c.single_engine}
            for alias in sorted(groups, key=lambda a: (self._engine(a) not in loaded, self._engine(a))):
                members = groups[alias]
                with ThreadPoolExecutor(min(len(members), self.cfg.providers[self.cfg.models[alias].provider].max_parallel)) as pool:
                    list(pool.map(lambda i, a=alias: self._try(jobs[i], a), members))
                for i in members:
                    turn[i] += 1
                    if jobs[i].answer:
                        out[i] = jobs.pop(i).answer
        return out

    def route(self, task_name: str) -> list[str]:
        """Model aliases in order, without the closing ``none``."""
        spec = self.tasks[task_name]
        chain = self.cfg.routes.get(task_name) or spec.fallback or self.cfg.routes.get("default") or []
        return [a for a in chain if a != "none"]

    def fingerprint(self, task_name: str) -> str:
        """Put this in a stage key: it changes when the prompt, the checks, the route or a model in it changes."""
        models = [self.cfg.models[a] for a in self.route(task_name)]
        return content_hash([self.tasks[task_name], [(m.provider, m.model, m.extra_body) for m in models]])

    def status(self) -> list[dict[str, Any]]:
        """For ``doctor`` and the dashboard. Reads settings and breaker state; sends nothing."""
        out = []
        for alias, m in self.cfg.models.items():
            p, why = self.cfg.providers[m.provider], None
            if isinstance(p, OpenAICompatProvider):
                missing = [n for n in (p.base_url_env, p.api_key_env) if n and not self.env.get(n)]
                why = f"{' and '.join(missing)} not set" if missing else None
            why = why or self.breaker.blocked(m.provider) or self.breaker.blocked(self._engine(alias))
            out.append({"alias": alias, "provider": m.provider, "model": m.model, "billing": m.billing, "ready": why is None, "why": why,
                        "used_by": [t for t in self.tasks if alias in self.route(t)]})
        return out

    # -------------------------------------------------------------- one call
    def _prepare(self, call: Call) -> _Job:
        if call.task not in self.tasks:
            raise KeyError(f"no task called '{call.task}' in tasks.yaml")
        spec = self.tasks[call.task]
        messages, variables = spec.messages(call.variables)
        job = _Job(spec, messages, variables, [Image.of(i) for i in call.images or []], self.route(call.task))
        tokens = _estimate(messages, len(job.images), 3.6)
        if tokens > spec.context_limit:
            raise TaskInputError(f"about {tokens} tokens for '{spec.name}', which allows {spec.context_limit}; split the text into windows")
        return job

    def _give_up(self, job: _Job) -> NoProvider:
        money = bool(job.attempts) and all(a.outcome == "budget" for a in job.attempts)
        error = (BudgetExceeded if money else NoProvider)(job.spec.name, job.attempts, job.call_id)
        if job.chain:
            self._emit("llm.no_provider", job, "error", attempts=[f"{a.route}: {a.reason}" for a in job.attempts])
        return error

    def _try(self, job: _Job, alias: str) -> None:
        """Ask one model. Sets ``job.answer`` or notes why not."""
        model = self.cfg.models[alias]
        if why := self._unsuitable(job, model):
            job.attempts.append(Attempt(alias, "skipped", why))
            return
        try:
            self._converse(job, alias, model)
        except _Budget as e:
            job.attempts.append(Attempt(alias, "budget", str(e)))
        except _Skip as e:
            job.attempts.append(Attempt(alias, "skipped", str(e)))
        except ProviderError as e:
            job.attempts.append(Attempt(alias, e.kind, str(e)))
        else:
            return
        self._emit("llm.fallback", job, "warning", route=alias, reason=job.attempts[-1].reason, outcome=job.attempts[-1].outcome)

    def _unsuitable(self, job: _Job, model: ModelConfig) -> str | None:
        need = set(job.spec.capabilities) | ({"vision"} if job.images else set())
        if missing := need - set(model.capabilities):
            return f"the model lacks {', '.join(sorted(missing))}"
        score, least = model.evals.get(job.spec.name), job.spec.quality.min_eval
        if least is not None and score is not None and score < least:
            return f"measured {score:.2f} on this task, needs {least:.2f}"
        size = _estimate(job.messages, len(job.images), model.chars_per_token) + min(job.spec.max_output, model.max_output)
        return f"needs about {size} tokens, the model holds {model.context}" if size > model.context else None

    def _converse(self, job: _Job, alias: str, model: ModelConfig) -> None:
        spec, messages, repairs = job.spec, list(job.messages), 0
        while True:
            result, mismatch = self._send(job, alias, model, messages)
            if result.finish_reason == "length":
                raise ProviderError("truncated", f"the answer was cut off at {min(spec.max_output, model.max_output)} tokens")
            if result.finish_reason == "content_filter":
                raise ProviderError("refused", "the provider's content filter stopped the answer")
            output, problems = _check(spec, result.text, job.variables)
            if output is not None:
                break
            if repairs >= spec.repair_turns:
                raise ProviderError("invalid_output", "; ".join(problems)[:400])
            repairs += 1
            if result.text.strip():
                messages = [*job.messages, {"role": "assistant", "content": result.text[:12_000]},
                            {"role": "user", "content": "That reply cannot be used:\n- " + "\n- ".join(problems[:12]) +
                             "\nSend the whole corrected JSON object again, and nothing else."}]
        job.attempts.append(Attempt(alias, "ok"))
        least = spec.quality.min_eval
        job.answer = output, LLMUsage(
            provider=model.provider, model=result.reported_model or model.model, task=spec.name, prompt_tokens=job.prompt_tokens,
            completion_tokens=job.completion_tokens, cost_micros=job.cost_micros, wall_s=round(job.wall_s, 3), ok=True, call_id=job.call_id,
            route=alias, billing=model.billing, requested_model=model.model, model_reported=result.reported_model is not None,
            model_mismatch=mismatch, tokens_estimated=job.estimated, unmeasured=least is not None and spec.name not in model.evals,
            repaired=repairs > 0, fallbacks=[a.route for a in job.attempts[:-1]])

    def _send(self, job: _Job, alias: str, model: ModelConfig, messages: list[dict[str, str]]) -> tuple[ChatResult, bool]:
        """One answered request, retrying outages in place."""
        spec, tries = job.spec, 0
        engine = self._engine(alias)
        while True:
            for key in (model.provider, engine):
                if why := self.breaker.blocked(key):
                    raise _Skip(why)
            try:
                return self._request(job, alias, model, messages)
            except ProviderError as e:
                tries += 1
                wait = self._learn(e, model.provider, engine, tries)
                if wait is None or tries > spec.retries:
                    raise
                self.sleep(wait)

    def _learn(self, e: ProviderError, provider: str, engine: str, tries: int) -> float | None:
        """Update health from a failure. Returns how long to wait before another try here, or None for 'do not'."""
        b = self.cfg.breaker
        if e.kind in ("auth", "billing", "misconfigured"):
            self.breaker.block(provider if e.kind != "misconfigured" else engine, b.hard_cooldown_s, str(e)[:160])
            return None
        if e.kind == "rate_limit":
            wait = e.retry_after_s if e.retry_after_s is not None else 2.0 ** tries * random.uniform(0.5, 1.0)
            if wait <= b.max_rate_limit_wait_s:
                return wait
            self.breaker.block(provider, wait, "rate limited")
            return None
        if e.kind in ("timeout", "unavailable"):
            self.breaker.failure(engine, str(e)[:160])
            if e.kind == "timeout":
                return None                              # the same question would take as long again
            wait = e.retry_after_s if e.retry_after_s is not None else 0.5 * 2 ** tries * random.uniform(0.5, 1.0)
            return wait if wait <= max(b.max_rate_limit_wait_s, 2.0) else None
        return None

    def _request(self, job: _Job, alias: str, model: ModelConfig, messages: list[dict[str, str]]) -> tuple[ChatResult, bool]:
        spec = job.spec
        max_tokens = min(spec.max_output, model.max_output)
        guess = _estimate(messages, len(job.images), model.chars_per_token)
        worst = _api_micros(model.price, guess, 0, max_tokens, self.store.clock()) if model.billing == "api" and model.price else 0
        adapter = self._adapter(model.provider)
        with self._engine_slot(job, model):
            hold = self._hold(job, worst) if model.billing == "api" else None
            engine = self._engine(alias)
            if why := self.breaker.start(engine):
                self.store.release_hold(hold)
                raise _Skip(why)
            began, error, result = time.monotonic(), None, None
            try:
                result = adapter.chat(ChatRequest(
                    task=spec.name, model=model.model, messages=messages, json_schema=spec.output_model.model_json_schema(),
                    max_tokens=max_tokens, timeout_s=spec.timeout_s, temperature=spec.temperature, thinking=spec.thinking, images=job.images,
                    extra_body=model.extra_body))
            except ProviderError as e:
                error = e
            except BaseException:
                self.breaker.neutral(engine)
                self.store.release_hold(hold)
                raise
            wall = time.monotonic() - began
        if error is None:
            self.breaker.success(engine)
            self.breaker.success(model.provider)
        else:
            self.breaker.neutral(engine)
        return self._account(job, alias, model, result, error, wall, guess, worst, hold)

    def _account(self, job: _Job, alias: str, model: ModelConfig, result: ChatResult | None, error: ProviderError | None, wall: float,
                 guess: int, worst: int, hold: str | None) -> tuple[ChatResult, bool]:
        prompt = done = cost = 0
        reported, mismatch, estimated = None, False, False
        if result:
            estimated = result.prompt_tokens is None or result.completion_tokens is None
            prompt = result.prompt_tokens if result.prompt_tokens is not None else guess
            done = result.completion_tokens if result.completion_tokens is not None else int(
                len(result.text + result.reasoning) / model.chars_per_token) + 1
            reported = result.reported_model
            mismatch = reported is not None and reported not in (model.model, *model.accept_reported)
        elif error and error.maybe_billed:
            prompt, estimated = guess, True
        if model.billing == "electricity":
            cost = int((Decimal(str(model.watts)) * Decimal(str(wall)) / 3_600_000 * self.cfg.electricity_usd_per_kwh * MICRO).to_integral_value(ROUND_CEILING))
        elif model.billing == "api" and model.price:
            cost = _api_micros(model.price, prompt, result.cached_tokens, done, self.store.clock()) if result else worst if error and error.maybe_billed else 0
        if mismatch and error is None and model.on_mismatch == "reject":
            error = ProviderError("model_mismatch", f"asked for {model.model}, the server answered with {reported}")
        self.store.add_usage(
            Usage(provider=model.provider, model=reported or model.model, task=job.spec.name, prompt_tokens=prompt, completion_tokens=done,
                  cost_micros=cost, wall_s=round(wall, 3), ok=error is None),
            call_id=job.call_id, route=alias, requested_model=model.model, reported_model=reported, mismatch=mismatch, billing=model.billing,
            tokens_estimated=estimated, error=f"{error.kind}: {error}"[:300] if error else None, hold=hold)
        job.prompt_tokens += prompt
        job.completion_tokens += done
        job.cost_micros += cost
        job.api_micros += cost if model.billing == "api" else 0
        job.wall_s += wall
        job.estimated |= estimated
        if mismatch:
            self._emit("llm.model_mismatch", job, "warning", route=alias, requested=model.model, reported=reported)
        if error:
            raise error
        assert result
        return result, mismatch

    # -------------------------------------------------------------- money
    def _hold(self, job: _Job, worst: int) -> str:
        spec, budget = job.spec, self.cfg.budget
        if spec.max_cost_usd is not None and job.api_micros + worst > spec.max_cost_usd * MICRO:
            raise _Budget(f"could cost ${(job.api_micros + worst) / MICRO:.4f}, the ceiling for one call is ${spec.max_cost_usd:g}")
        caps = [Decimal(str(x)) for x in (spec.daily_cost_usd, budget.per_task_daily_usd.get(spec.name)) if x is not None]
        hold = self.store.hold_budget(spec.name, worst, daily_micros=int(budget.daily_usd * MICRO),
                                      task_micros=int(min(caps) * MICRO) if caps else None, ttl_s=2 * spec.timeout_s + 60)
        if hold is None:
            raise _Budget("today's budget for paid calls is used up or too small for this one")
        return hold

    # -------------------------------------------------------------- engines and adapters
    def _engine(self, alias: str) -> str:
        m = self.cfg.models[alias]
        return f"{m.provider}/{m.model}"

    @contextmanager
    def _engine_slot(self, job: _Job, model: ModelConfig) -> Iterator[None]:
        """Within ``max_parallel``; and on a one-engine server, only together with calls for the same model, machine-wide."""
        p = self.cfg.providers[model.provider]
        if not p.single_engine:
            with self._limits[model.provider]:
                yield
            return
        name, holder = f"engine:{model.provider}", f"{os.getpid()}:{threading.get_ident()}:{job.call_id}"
        give_up, pause = time.monotonic() + p.engine_wait_s, 0.02
        while (permit := self.store.acquire_permit(name, holder, ttl_s=2 * job.spec.timeout_s + 60, capacity=p.max_parallel, group=model.model,
                                                   max_group_s=p.engine_max_hold_s)) is None:
            if time.monotonic() >= give_up:
                raise _Skip(f"the server was busy with {self.store.permit_group(name) or 'other calls'} for {p.engine_wait_s:g} s")
            self.sleep(pause * random.uniform(0.7, 1.3))
            pause = min(pause * 1.5, 1.0)
        try:
            yield
        finally:
            self.store.release_permit(permit)

    def _adapter(self, name: str) -> Adapter:
        with self._guard:
            if name not in self._adapters:
                p = self.cfg.providers[name]
                if isinstance(p, OpenAICompatProvider):
                    self._adapters[name] = OpenAICompat(name, p, self.env)
                elif isinstance(p, CommandProvider):
                    self._adapters[name] = Command(name, p, self.env)
                else:
                    assert isinstance(p, ReplayProvider)
                    self._adapters[name] = Replay(name, p, self._adapter(p.upstream) if p.upstream else None)
            return self._adapters[name]

    def _emit(self, kind: str, job: _Job, level: str, **data: Any) -> None:
        if self.events:
            self.events.emit(kind, job.call_id, level=level, task=job.spec.name, **data)


class _Skip(Exception):
    pass


class _Budget(Exception):
    pass


# ---------------------------------------------------------------------- pure helpers
def _check(spec: TaskSpec, text: str, variables: BaseModel) -> tuple[BaseModel | None, list[str]]:
    try:
        value = extract_json(text)
    except NoJson as e:
        return None, [str(e)]
    try:
        output = spec.output_model.model_validate(value)
    except ValidationError as e:
        return None, [f"{'.'.join(map(str, x['loc'])) or 'top level'}: {x['msg']}"
                      for x in e.errors(include_url=False, include_input=False, include_context=False)]
    problems = spec.problems(output, variables)
    return (None, problems) if problems else (output, [])


def _estimate(messages: Sequence[Mapping[str, str]], images: int, chars_per_token: float) -> int:
    text = "".join(m["content"] for m in messages)
    plain = sum(1 for ch in text if ch < "\u2e80")       # CJK and later scripts run near one token a character
    return int(plain / chars_per_token + (len(text) - plain) * 1.1) + 8 * len(messages) + images * IMAGE_TOKENS + 1


def _api_micros(price: Price, prompt: int, cached: int, completion: int, at: float) -> int:
    cached = min(cached, prompt)
    per_cached = price.cached_input if price.cached_input is not None else price.input
    total = price.input * (prompt - cached) + per_cached * cached + price.output * completion
    if price.peak:
        now = datetime.fromtimestamp(at, UTC)
        if not (price.peak.weekdays_only and now.weekday() >= 5) and any(a <= now.time() < b for a, b in price.peak.windows_utc):
            total *= price.peak.multiplier
    return int(total.to_integral_value(ROUND_CEILING))


def load(config: str | Path | None, store: Store, events: Events | None = None) -> LLM:
    return LLM(Config.load(config), store, events=events)

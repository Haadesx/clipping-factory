import json
import os
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest

from clipfactory.providers import BudgetExceeded, Call, NoProvider, TaskInputError
from clipfactory.providers.openai_compat import retry_after

from .conftest import GOOD, VARS, http, reply, status

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
PRICE = {"input": 1, "cached_input": 0.1, "output": 2}


def modes(server):
    return [r.get("response_format", {}).get("type", "prompt") for r in server.requests]


# ------------------------------------------------------------------ the plain path
def test_a_valid_answer_and_its_record(build, server, store):
    llm = build({"p": http(server, api_key_env="KEY")}, {"m": {"provider": "p"}}, env={"KEY": "k1"})
    out, usage = llm.complete("categorise", VARS)
    assert out.category == "sport"
    assert (usage.model, usage.prompt_tokens, usage.completion_tokens, usage.model_mismatch, usage.repaired) == ("m", 100, 10, False, False)
    assert server.headers[0]["Authorization"] == "Bearer k1"
    sent = server.requests[0]
    assert sent["response_format"]["json_schema"]["schema"]["title"] == "Category" and sent["temperature"] == 0
    row = store.usage()[0]
    assert row["ok"] == 1 and row["requested_model"] == row["reported_model"] == "m" and row["call_id"] == usage.call_id


def test_bad_input_is_not_a_provider_problem(build, server):
    llm = build({"p": http(server)}, {"m": {"provider": "p"}})
    with pytest.raises(TaskInputError):
        llm.complete("categorise", {})
    with pytest.raises(TaskInputError, match="split the text"):
        llm.complete("categorise", {**VARS, "transcript": "word " * 20_000})
    with pytest.raises(KeyError):
        llm.complete("ghost", {})
    assert server.requests == []


# ------------------------------------------------------------------ structured output
def test_steps_down_to_what_the_server_supports_and_remembers(build, server):
    def picky(body):
        return reply(GOOD)(body) if "response_format" not in body else status(400)(body)
    server.script = picky
    llm = build({"p": http(server)}, {"m": {"provider": "p"}})
    llm.complete("categorise", VARS)
    assert modes(server) == ["json_schema", "json_object", "prompt"]
    llm.complete("categorise", VARS)
    assert modes(server)[3:] == ["prompt"]


def test_a_400_with_another_cause_teaches_nothing(build, server):
    server.script = [status(400), status(400), status(400), reply(GOOD)]
    llm = build({"p": http(server)}, {"m": {"provider": "p"}})
    with pytest.raises(NoProvider):
        llm.complete("categorise", VARS)
    llm.complete("categorise", VARS)
    assert modes(server)[-1] == "json_schema"


def test_context_overflow_goes_straight_to_the_next_model(build, server, other):
    server.script = [status(400, {"error": "maximum context length is 10 tokens"})]
    llm = build({"p": http(server), "q": http(other)}, {"m": {"provider": "p"}, "n": {"provider": "q"}})
    _, usage = llm.complete("categorise", VARS)
    assert len(server.requests) == 1 and usage.route == "n" and usage.fallbacks == ["m"]


def test_fixed_mode_and_reasoning_controls(build, server):
    llm = build({"d": http(server, structured="json_object", reasoning_control="deepseek"),
                 "v": http(server, reasoning_control="chat_template_kwargs"), "e": http(server, reasoning_control="reasoning_effort")},
                {"a": {"provider": "d"}, "b": {"provider": "v"}, "c": {"provider": "e", "extra_body": {"seed": 7}}},
                {"categorise": ["a"], "judge_moment": ["b"], "write_hook": ["c"]})
    llm.complete("categorise", VARS)
    for call in (("judge_moment", {"transcript": "x"}), ("write_hook", {"transcript": "x"})):
        with pytest.raises(NoProvider):
            llm.complete(*call)
    first = {r["model"]: r for r in reversed(server.requests)}
    assert first["a"]["response_format"] == {"type": "json_object"} and first["a"]["thinking"] == {"type": "disabled"}
    assert first["b"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert first["c"]["reasoning_effort"] == "none" and first["c"]["seed"] == 7


@pytest.mark.parametrize("make", [
    reply("<think>is it news? {\"category\": \"news\"}</think>\n" + json.dumps(GOOD)),
    reply("Here you are:\n```json\n" + json.dumps(GOOD) + "\n```"),
    reply(json.dumps(GOOD), reasoning_content="It could be {\"category\": \"news\"}"),
    reply("", reasoning_content=json.dumps(GOOD)),
    reply("", reasoning=json.dumps(GOOD)),
])
def test_thinking_models(build, server, make):
    server.script = [make]
    out, usage = build({"p": http(server)}, {"m": {"provider": "p"}}).complete("categorise", VARS)
    assert out.category == "sport" and not usage.repaired


def test_a_draft_inside_reasoning_is_not_an_answer(build, server):
    server.script = [reply("", reasoning_content="maybe " + json.dumps(GOOD))]
    with pytest.raises(NoProvider, match="empty"):
        build({"p": http(server)}, {"m": {"provider": "p"}}).complete("categorise", VARS)


# ------------------------------------------------------------------ repair
def test_broken_json_is_repaired_in_one_turn(build, server, store):
    server.script = [reply('{"category": "sport", "reason": '), reply(GOOD)]
    out, usage = build({"p": http(server)}, {"m": {"provider": "p"}}).complete("categorise", VARS)
    assert out.category == "sport" and usage.repaired and usage.prompt_tokens == 200
    turn = server.requests[1]["messages"]
    assert [m["role"] for m in turn] == ["system", "user", "assistant", "user"] and "no complete JSON" in turn[3]["content"]
    assert len(store.usage(call_id=usage.call_id)) == 2


def test_schema_and_rule_violations_are_named_in_the_repair(build, server):
    server.script = [reply({"category": "sport"}), reply(GOOD)]
    llm = build({"p": http(server)}, {"m": {"provider": "p"}})
    llm.complete("categorise", VARS)
    assert "reason: Field required" in server.requests[1]["messages"][3]["content"]
    server.requests.clear()
    server.script = [reply({**GOOD, "category": "cooking"}), reply(GOOD)]
    llm.complete("categorise", VARS)
    assert "must be one of sport, news" in server.requests[1]["messages"][3]["content"]


def test_an_unrepairable_answer_falls_back(build, server, other, store):
    server.script = [reply("I would rather not.")]
    llm = build({"p": http(server), "q": http(other)}, {"m": {"provider": "p"}, "n": {"provider": "q"}})
    out, usage = llm.complete("categorise", VARS)
    assert len(server.requests) == 2 and usage.route == "n" and out.category == "sport"
    from clipfactory.core.events import Events
    assert [e.kind for e in Events(store).tail()] == ["llm.fallback"]


@pytest.mark.parametrize("make", [reply('{"category": "spo', finish="length"), reply("no", finish="content_filter")])
def test_cut_off_or_filtered_answers_are_not_repaired(build, server, make):
    server.script = [make]
    with pytest.raises(NoProvider):
        build({"p": http(server)}, {"m": {"provider": "p"}}).complete("categorise", VARS)
    assert len(server.requests) == 1


# ------------------------------------------------------------------ outages
def test_an_outage_walks_the_whole_chain_to_none(build, server, other, store):
    server.script, other.script = [status(503)], [lambda _: None]
    llm = build({"p": http(server), "q": http(other), "gone": {"kind": "openai_compat", "base_url": "http://127.0.0.1:9/v1"}},
                {"m": {"provider": "p"}, "n": {"provider": "q"}, "o": {"provider": "gone"}})
    with pytest.raises(NoProvider) as e:
        llm.complete("categorise", VARS)
    assert [a.route for a in e.value.attempts] == ["m", "n", "o"] and {a.outcome for a in e.value.attempts} == {"unavailable"}
    assert not isinstance(e.value, BudgetExceeded) and len(server.requests) == 2      # one retry each
    assert "llm.no_provider" in [r["kind"] for r in store.conn.execute("SELECT kind FROM events")]


def test_route_none_never_calls_anything(build, server):
    llm = build({"p": http(server)}, {"m": {"provider": "p"}}, {"default": ["none"]})
    with pytest.raises(NoProvider, match="route is 'none'"):
        llm.complete("categorise", VARS)
    assert server.requests == []


def test_swapping_the_provider_is_config_only(build, server, other):
    parts = {"p": http(server), "q": http(other)}, {"m": {"provider": "p"}, "n": {"provider": "q"}}
    assert build(*parts, {"default": ["m"]}).complete("categorise", VARS)[1].provider == "p"
    assert build(*parts, {"default": ["m"], "categorise": ["n"]}).complete("categorise", VARS)[1].provider == "q"
    a, b = build(*parts, {"default": ["m"]}), build(*parts, {"default": ["n"]})
    assert a.fingerprint("categorise") != b.fingerprint("categorise")
    assert a.fingerprint("categorise") == build(*parts, {"default": ["m"]}).fingerprint("categorise")


@pytest.mark.parametrize("drip", [False, True])
def test_timeout_falls_back_without_a_second_try(build, server, other, drip):
    def slow(body):
        time.sleep(0.8)
        return reply(GOOD)(body)
    server.script = slow
    if drip:                                             # keep-alive blanks must not hold the clock open
        import socket
        raw = socket.create_server(("127.0.0.1", 0))

        def serve():
            c, _ = raw.accept()
            c.recv(65536)
            c.sendall(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n\r\n")
            try:
                for _ in range(100):
                    c.sendall(b"\n")
                    time.sleep(0.05)
            except OSError:
                pass
        threading.Thread(target=serve, daemon=True).start()
        p = {"kind": "openai_compat", "base_url": f"http://127.0.0.1:{raw.getsockname()[1]}/v1"}
    else:
        p = http(server)
    llm = build({"p": p, "q": http(other)}, {"m": {"provider": "p"}, "n": {"provider": "q"}}, tasks={"categorise": {"timeout_s": 0.3}})
    began = time.monotonic()
    _, usage = llm.complete("categorise", VARS)
    assert usage.fallbacks == ["m"] and time.monotonic() - began < 2 and (drip or len(server.requests) == 1)


def test_the_breaker_stops_asking_then_probes_once(build, server, store):
    server.script = [status(500)]
    llm = build({"p": http(server)}, {"m": {"provider": "p"}}, breaker={"failures": 2, "cooldown_s": 60}, tasks={"categorise": {"retries": 0}})
    now = [0.0]
    llm.breaker.clock = lambda: now[0]
    for _ in range(4):
        with pytest.raises(NoProvider):
            llm.complete("categorise", VARS)
    assert len(server.requests) == 2 and llm.status()[0]["ready"] is False
    now[0] = 61
    with pytest.raises(NoProvider):
        llm.complete("categorise", VARS)
    assert len(server.requests) == 3                     # the probe failed, closed for another minute
    with pytest.raises(NoProvider, match="trying again"):
        llm.complete("categorise", VARS)
    now[0], server.script = 130, [reply(GOOD)]
    assert llm.complete("categorise", VARS) and llm.status()[0]["ready"]


def test_rate_limit_short_waits_here_long_moves_on(build, server, other):
    waited = []
    server.script = [status(429, retry_after=1), reply(GOOD), status(429, retry_after=300)]
    llm = build({"p": http(server), "q": http(other)}, {"m": {"provider": "p"}, "n": {"provider": "q"}})
    llm.sleep = waited.append
    assert llm.complete("categorise", VARS)[1].route == "m" and waited == [1.0]
    assert llm.complete("categorise", VARS)[1].route == "n" and waited == [1.0]
    assert llm.complete("categorise", VARS)[1].route == "n" and len(server.requests) == 3      # left alone until then


def test_retry_after_forms():
    assert retry_after("7") == 7 and retry_after(None) is None and retry_after("soon") is None
    assert 50 < retry_after(format_datetime(datetime.now(UTC) + timedelta(seconds=60), usegmt=True)) <= 60


@pytest.mark.parametrize("code", [401, 402])
def test_a_refused_key_or_empty_account_is_not_hammered(build, server, code):
    server.script = [status(code, {"error": "bad key " + "sk-" + "a1B2" * 8})]
    llm = build({"p": http(server)}, {"m": {"provider": "p"}, "m2": {"provider": "p"}})
    with pytest.raises(NoProvider) as e:
        llm.complete("categorise", VARS)
    assert len(server.requests) == 1 and "a1B2" not in str(e.value)


def test_a_missing_key_is_said_and_skipped(build, server, other):
    llm = build({"p": http(server, api_key_env="NOPE"), "q": http(other)}, {"m": {"provider": "p"}, "n": {"provider": "q"}})
    assert llm.complete("categorise", VARS)[1].route == "n"
    assert server.requests == [] and "NOPE not set" in llm.status()[0]["why"]


@pytest.mark.parametrize("raw", [b"<html>login</html>", b"{}", b'{"choices": []}', b"[1]"])
def test_a_200_that_is_no_completion_counts_as_an_outage(build, server, raw):
    server.script = [lambda _: (200, {}, raw)]
    with pytest.raises(NoProvider) as e:
        build({"p": http(server)}, {"m": {"provider": "p"}}).complete("categorise", VARS)
    assert e.value.attempts[0].outcome == "unavailable"


# ------------------------------------------------------------------ who answered
def test_a_silent_model_swap_is_flagged(build, server, store):
    server.script = [reply(GOOD, model="cheaper-model")]
    llm = build({"p": http(server)}, {"m": {"provider": "p", "model": "asked-for"}})
    _, usage = llm.complete("categorise", VARS)
    assert usage.model_mismatch and usage.model == "cheaper-model" and usage.requested_model == "asked-for"
    assert store.usage(mismatch=1)[0]["reported_model"] == "cheaper-model"
    event = store.conn.execute("SELECT json FROM events WHERE kind='llm.model_mismatch'").fetchone()
    assert json.loads(event[0])["requested"] == "asked-for"


def test_mismatch_can_be_accepted_or_rejected(build, server, other, store):
    server.script = [reply(GOOD, model="x-0813")]
    llm = build({"p": http(server)}, {"m": {"provider": "p", "accept_reported": ["x-0813"]}})
    assert llm.complete("categorise", VARS)[1].model_mismatch is False
    llm = build({"p": http(server), "q": http(other)}, {"m": {"provider": "p", "on_mismatch": "reject"}, "n": {"provider": "q"}})
    assert llm.complete("categorise", VARS)[1].fallbacks == ["m"]
    assert "model_mismatch" in store.usage(ok=0)[0]["error"]


# ------------------------------------------------------------------ choosing
def test_capability_context_and_measured_quality_decide(build, server):
    llm = build({"p": http(server)}, {
        "blind": {"provider": "p"},
        "small": {"provider": "p", "capabilities": ["json", "vision"], "context": 512},
        "weak": {"provider": "p", "capabilities": ["json", "vision"], "evals": {"qc_frames": 0.2}},
        "good": {"provider": "p", "capabilities": ["json", "vision"], "evals": {"qc_frames": 0.8}},
    }, tasks={"qc_frames": {"quality": {"min_eval": 0.5}}})
    server.script = [reply({"answer": "ok", "evidence": "clean"})]
    out, usage = llm.complete("qc_frames", {"question": "is the caption cut off?"}, images=[PNG])
    assert out.answer == "ok" and usage.route == "good" and usage.fallbacks == ["blind", "small", "weak"] and not usage.unmeasured
    parts = server.requests[0]["messages"][1]["content"]
    assert parts[0]["type"] == "text" and parts[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_an_unmeasured_model_runs_but_says_so(build, server):
    llm = build({"p": http(server)}, {"m": {"provider": "p"}}, tasks={"categorise": {"quality": {"min_eval": 0.9}}})
    assert llm.complete("categorise", VARS)[1].unmeasured


def test_images_need_vision_even_if_the_task_forgot(build, server):
    with pytest.raises(NoProvider, match="lacks vision"):
        build({"p": http(server)}, {"m": {"provider": "p"}}).complete("categorise", VARS, images=[PNG])


# ------------------------------------------------------------------ money
def test_api_cost_with_cache_and_peak_hours(build, server, clock):
    def cached(body):
        code, h, out = reply(GOOD, usage=(1000, 50))(body)
        out["usage"]["prompt_tokens_details"] = {"cached_tokens": 400}
        return code, h, out
    server.script = cached
    price = {**PRICE, "peak": {"multiplier": 2, "windows_utc": [["01:00", "04:00"]]}}
    llm = build({"p": http(server)}, {"m": {"provider": "p", "billing": "api", "price": price}})
    assert llm.complete("categorise", VARS)[1].cost_micros == 2 * (600 + 40 + 100)     # Tuesday 03:20 UTC
    clock.t += 3600
    assert llm.complete("categorise", VARS)[1].cost_micros == 740


def test_local_models_cost_electricity_only(build, server, store):
    server.script = lambda b: (time.sleep(0.1), reply(GOOD)(b))[1]
    llm = build({"p": http(server)}, {"m": {"provider": "p", "billing": "electricity", "watts": 3_600_000}},
                electricity_usd_per_kwh=0.01, budget={"daily_usd": 0})
    _, usage = llm.complete("categorise", VARS)
    assert 1000 <= usage.cost_micros < 5000 and store.llm_spent_micros() == 0           # 0.1 s at 1 kWh/s, a cent each


def test_the_daily_budget_stops_paid_calls_but_not_local_ones(build, server, other, store, clock):
    server.script = [reply(GOOD, usage=(4000, 300))]
    models = {"paid": {"provider": "p", "billing": "api", "price": PRICE}, "local": {"provider": "q"}}
    llm = build({"p": http(server), "q": http(other)}, models, budget={"daily_usd": 0.01})
    routes = [llm.complete("categorise", VARS)[1].route for _ in range(4)]
    assert routes == ["paid", "paid", "local", "local"] and store.llm_spent_micros() == 9200
    only = build({"p": http(server)}, {"paid": models["paid"]}, budget={"daily_usd": 0.01})
    with pytest.raises(BudgetExceeded, match="budget"):
        only.complete("categorise", VARS)
    clock.t += 86400
    assert only.complete("categorise", VARS)[1].route == "paid"


def test_task_budget_and_per_call_ceiling(build, server):
    paid = {"paid": {"provider": "p", "billing": "api", "price": PRICE}}
    llm = build({"p": http(server)}, paid, budget={"daily_usd": 1, "per_task_daily_usd": {"categorise": 0.0001}})
    with pytest.raises(BudgetExceeded):
        llm.complete("categorise", VARS)
    llm = build({"p": http(server)}, paid, tasks={"categorise": {"max_cost_usd": 0.0001}})
    with pytest.raises(BudgetExceeded, match="ceiling"):
        llm.complete("categorise", VARS)
    assert server.requests == []


def test_a_timed_out_paid_call_counts_at_its_worst_case(build, server, store):
    server.script = lambda b: (time.sleep(0.5), reply(GOOD)(b))[1]
    llm = build({"p": http(server)}, {"m": {"provider": "p", "billing": "api", "price": PRICE}}, tasks={"categorise": {"timeout_s": 0.1}})
    with pytest.raises(NoProvider):
        llm.complete("categorise", VARS)
    row = store.usage()[0]
    assert row["cost_micros"] > 600 and row["tokens_estimated"] == 1 and store.conn.execute("SELECT count(*) FROM llm_holds").fetchone()[0] == 0


def test_missing_token_counts_are_estimated_and_marked(build, server):
    server.script = [reply(GOOD, usage=None)]
    _, usage = build({"p": http(server)}, {"m": {"provider": "p"}}).complete("categorise", VARS)
    assert usage.tokens_estimated and usage.prompt_tokens > 50 and usage.completion_tokens > 5


# ------------------------------------------------------------------ one engine at a time
@pytest.fixture
def real_time(store):
    store.clock = time.time                              # turn-taking needs a clock that moves


def swaps(server):
    order = [r["model"] for r in server.requests]
    return sum(a != b for a, b in zip(order, order[1:], strict=False))


def test_a_batch_is_grouped_by_model(build, server, real_time):
    llm = build({"rig": http(server, single_engine=True, max_parallel=4)}, {"a": {"provider": "rig"}, "b": {"provider": "rig"}},
                {"categorise": ["a"], "judge_moment": ["b"]})
    judge = {"complete": True, "clarity": 5, "tension": 5, "payoff": 5, "novelty": 5, "misleading_without_context": False, "reason": "r"}
    server.script = lambda b: (time.sleep(0.01), reply(GOOD if b["model"] == "a" else judge)(b))[1]
    calls = [Call("categorise", VARS), Call("judge_moment", {"transcript": "x"})] * 6 + [Call("categorise", {})]
    out = llm.complete_many(calls)
    assert [type(o[0]).__name__ for o in out[:12]] == ["Category", "Judgement"] * 6 and isinstance(out[12], TaskInputError)
    assert swaps(server) == 1 and server.overlaps == [] and server.peak > 1
    server.requests.clear()
    llm.complete_many(calls[:12])
    assert server.requests[0]["model"] == "b" and swaps(server) == 1                    # starts with the loaded one


def test_fallbacks_in_a_batch_wait_for_the_next_round(build, server, real_time):
    n = iter(range(1000))
    server.script = lambda b: reply("nope" if b["model"] == "a" and next(n) % 2 else GOOD)(b)
    llm = build({"rig": http(server, single_engine=True)}, {"a": {"provider": "rig"}, "b": {"provider": "rig"}}, tasks={"categorise": {"repair_turns": 0}})
    out = llm.complete_many([Call("categorise", VARS)] * 8)
    assert sorted(o[1].route for o in out) == ["a"] * 4 + ["b"] * 4 and swaps(server) == 1


def test_a_batch_reports_failures_in_place(build, server):
    server.script = [status(400)]
    out = build({"p": http(server)}, {"m": {"provider": "p"}}).complete_many([Call("categorise", VARS)] * 2)
    assert all(isinstance(o, NoProvider) for o in out)


def test_independent_callers_never_overlap_two_models(build, server, real_time):
    server.script = lambda b: (time.sleep(0.03), reply(GOOD)(b))[1]
    llms = [build({"rig": http(server, single_engine=True, max_parallel=2, engine_max_hold_s=0.05)}, {m: {"provider": "rig"}}) for m in "aabb"]
    errors = []

    def work(x):
        try:
            for _ in range(4):
                x.complete("categorise", VARS)
        except Exception as e:
            errors.append(e)
    threads = [threading.Thread(target=work, args=(x,)) for x in llms]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and len(server.requests) == 16 and server.overlaps == []


def test_a_busy_engine_is_given_up_on(build, server, other, store):
    store.acquire_permit("engine:rig", "someone", ttl_s=1000, group="z")
    llm = build({"rig": http(server, single_engine=True, engine_wait_s=0.05), "q": http(other)}, {"a": {"provider": "rig"}, "n": {"provider": "q"}})
    assert llm.complete("categorise", VARS)[1].route == "n" and server.requests == []


# ------------------------------------------------------------------ command line programs
def cli(code, **kw):
    return {"kind": "command", "argv": [sys.executable, "-c", code, "{model}"], **kw}


def test_a_cli_gets_the_prompt_on_stdin_and_little_else(build, tmp_path):
    code = ("import sys,os,json; p=sys.stdin.read(); assert 'he scored' in p and '## INSTRUCTIONS' in p; assert 'he scored' not in ' '.join(sys.argv);"
            "assert os.listdir('.')==[]; print('Sure:', json.dumps({'category':'sport','reason':sys.argv[1]+','.join(sorted(k for k in os.environ if 'KEY' in k))}))")
    llm = build({"c": cli(code, env_pass=["MY_KEY"])}, {"m": {"provider": "c"}}, env={"PATH": os.environ["PATH"], "MY_KEY": "1", "OTHER_KEY": "2"})
    out, usage = llm.complete("categorise", VARS)
    assert out.reason == "mMY_KEY" and usage.model_reported is False and usage.tokens_estimated


def test_cli_ndjson_and_exit_codes(build, server):
    code = "import json; print(json.dumps({'type':'event'})); print('noise'); print(json.dumps({'finalText': json.dumps({'category':'sport','reason':'r'})}))"
    assert build({"c": cli(code, output="ndjson")}, {"m": {"provider": "c"}}).complete("categorise", VARS)[0].category == "sport"
    llm = build({"c": cli("import sys; sys.stderr.write('slow down'); sys.exit(5)", exit_codes={5: "auth"}), "p": http(server)},
                {"m": {"provider": "c"}, "n": {"provider": "p"}})
    assert llm.complete("categorise", VARS)[1].fallbacks == ["m"]
    assert "slow down" in llm.status()[0]["why"]
    with pytest.raises(NoProvider, match="cannot start"):
        build({"c": {"kind": "command", "argv": ["/no/such/program"]}}, {"m": {"provider": "c"}}).complete("categorise", VARS)


def test_a_hanging_cli_is_killed_with_its_children(build, tmp_path):
    mark = tmp_path / "alive"
    code = f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time; time.sleep(1.5); open({str(mark)!r},\"w\")']); time.sleep(30)"
    llm = build({"c": cli(code)}, {"m": {"provider": "c"}}, tasks={"categorise": {"timeout_s": 0.5}})
    began = time.monotonic()
    with pytest.raises(NoProvider):
        llm.complete("categorise", VARS)
    assert time.monotonic() - began < 5
    time.sleep(1.8)
    assert not mark.exists()


# ------------------------------------------------------------------ recordings
def test_record_then_play_back_offline(build, server, tmp_path):
    d = str(tmp_path / "rec")
    model = {"m": {"provider": "r", "model": "x"}}
    build({"p": http(server), "r": {"kind": "replay", "dir": d, "mode": "record", "upstream": "p"}}, model).complete("categorise", VARS)
    assert len(server.requests) == 1
    llm = build({"r": {"kind": "replay", "dir": d}}, model)
    out, usage = llm.complete("categorise", VARS)
    assert out.category == "sport" and usage.prompt_tokens == 100 and usage.model == "x" and len(server.requests) == 1
    with pytest.raises(NoProvider, match="no recording"):
        llm.complete("categorise", {**VARS, "transcript": "something else"})

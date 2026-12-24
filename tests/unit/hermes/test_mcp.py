"""What an agent can and cannot reach through the MCP server and the Python SDK."""
import json
import os
import subprocess
import sys
from pathlib import Path

import anyio
import pytest

pytest.importorskip("mcp")
import httpx  # noqa: E402
from mcp import Client as McpClient  # noqa: E402
from mcp import StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

from clipfactory import mcp_server, sdk  # noqa: E402
from clipfactory.core.config import Config  # noqa: E402
from clipfactory.service import Factory  # noqa: E402

VERBS = {"add", "run", "status", "review", "retry", "doctor"}
FORBIDDEN = ("decide", "approve", "confirm", "accept", "passphrase", "credential", "token", "revise", "pause", "resume", "cancel", "publish", "enabled", "config", "campaign_terms", "import")


@pytest.fixture
def config(tmp_path) -> Path:
    p = tmp_path / "cfg.yaml"
    p.write_text(json.dumps({"paths": {"data_dir": str(tmp_path / "data")}, "artifacts": {"min_free_gb": 0}, "resources": {"gpu": "off"}}))
    return p


def ask(server, *calls):
    async def go():
        async with McpClient(server) as c:
            tools = (await c.list_tools()).tools
            return tools, [await c.call_tool(name, args) for name, args in calls]
    return anyio.run(go)


def test_exactly_the_six_verbs_and_no_way_to_decide(config):
    tools, _ = ask(mcp_server.build(sdk.Client.local(config)))
    assert {t.name for t in tools} == VERBS and len(tools) == 6
    for t in tools:
        for name in t.input_schema["properties"]:
            assert not any(bad in name for bad in FORBIDDEN), f"{t.name}({name})"
    assert {n for t in tools for n in t.input_schema["properties"]} == {"path", "creator", "grant", "title", "niche", "campaign", "url", "paid", "use_id", "clips", "style", "profile", "selector", "id", "clip_id"}


def test_there_are_no_resources_prompts_or_other_doors(config):
    async def go():
        async with McpClient(mcp_server.build(sdk.Client.local(config))) as c:
            assert (await c.list_resources()).resources == [] and (await c.list_prompts()).prompts == []
            assert (await c.list_resource_templates()).resource_templates == []
            for name in ("decide", "confirm_grants", "accept_terms", "accept_exception", "revise", "cancel", "import_records", "__init__", "store"):
                r = await c.call_tool(name, {})
                assert r.is_error, name
    anyio.run(go)


def test_answers_are_the_service_answers(config):
    _, (seen, nope, bad) = ask(mcp_server.build(sdk.Client.local(config)), ("status", {}), ("status", {"id": "clip_x"}), ("run", {"use_id": "use_x", "clips": 99}))
    with Factory(Config.load(config)) as f:
        want = f.status()
    got = seen.structured_content
    assert {k: got[k] for k in ("ok", "state", "data", "blocked_by")} == {k: want[k] for k in ("ok", "state", "data", "blocked_by")}
    assert nope.structured_content["state"] == "not_found" and not nope.is_error
    assert bad.is_error                                  # the schema allows 1 to 30


def test_steps_for_a_person_are_kept_apart():
    r = sdk.for_agent({"ok": True, "state": "awaiting_approval", "data": {}, "blocked_by": [], "next": ["clipfactory decide c1 approve", "clipfactory review", "clipfactory worker", "Watch /x.mp4", ""]})
    assert r["next"] == ["clipfactory review"] and r["person"] == ["clipfactory decide c1 approve", "clipfactory worker", "Watch /x.mp4", ""]


def test_an_argument_cannot_smuggle_a_credential(config):
    """Unknown arguments must not travel on to the service."""
    seen = []
    client = sdk.Client(lambda verb, args: seen.append((verb, args)) or sdk.trouble("x", "x", "x"))
    ask(mcp_server.build(client), ("review", {"clip_id": "c", "credential": "a quiet test phrase", "actor": "me"}), ("retry", {"id": "c", "outcome": "approve"}))
    assert all(set(args) <= {"clip_id", "id"} for _, args in seen)


def test_stdio_as_an_agent_starts_it(config):
    server = StdioServerParameters(command=sys.executable, args=["-m", "clipfactory.mcp_server", "--config", str(config)], env={k: v for k, v in os.environ.items() if k in ("PATH", "PYTHONPATH", "HOME")})
    with open(os.devnull, "w") as quiet:
        tools, (r,) = ask(stdio_client(server, errlog=quiet), ("status", {}))
    assert {t.name for t in tools} == VERBS and r.structured_content["state"] == "idle"


# ------------------------------------------------------------------ http
TOKEN = "t" * 40


def test_http_needs_the_token_and_the_right_host(config, tmp_path):
    app = mcp_server.http_app(mcp_server.agent_tokens(tmp_path, TOKEN), sdk.Client.local(config), port=8711)
    hello = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    head = {"accept": "application/json, text/event-stream", "content-type": "application/json"}

    async def go():
        inner = app.app
        async with inner.router.lifespan_context(inner), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8711") as c:
            for bad in ({}, {"authorization": "Bearer wrong"}, {"authorization": TOKEN}, {"authorization": f"Bearer {TOKEN}x"}, {"authorization": f"bearer {TOKEN}"}):
                assert (await c.post("/mcp", json=hello, headers=head | bad)).status_code == 401
            good = {"authorization": f"Bearer {TOKEN}"}
            r = await c.post("/mcp", json=hello, headers=head | good)
            assert r.status_code == 200, r.text
            assert {t["name"] for t in r.json()["result"]["tools"]} == VERBS
            assert (await c.post("/mcp", json=hello, headers=head | good | {"host": "evil.example"})).status_code in (400, 403, 421)
            assert (await c.post("/mcp", json=hello, headers=head | good | {"origin": "https://evil.example"})).status_code == 403
    anyio.run(go)


def test_http_tokens(tmp_path):
    with pytest.raises(ValueError, match="no agent token"):
        mcp_server.agent_tokens(tmp_path)
    with pytest.raises(ValueError, match="at least 32"):
        mcp_server.agent_tokens(tmp_path, "short")
    import hashlib
    f = tmp_path / "operator" / "agent-token.json"
    f.parent.mkdir()
    f.write_text(json.dumps({"sha256": hashlib.sha256(b"cfa_one").hexdigest()}))
    check = mcp_server.agent_tokens(tmp_path)
    assert check("cfa_one") and not check("cfa_two") and not check("")
    f.write_text(json.dumps({"sha256": hashlib.sha256(b"cfa_two").hexdigest()}))
    assert check("cfa_two") and not check("cfa_one")     # a new token ends the old one at once


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "8.8.8.8", "example.com", "localhost.example.com", ""])
def test_never_on_a_network(host, capsys):
    with pytest.raises(SystemExit):
        mcp_server.main(["--http", "--host", host])
    assert "ssh" in capsys.readouterr().err


# ------------------------------------------------------------------ sdk
def test_the_sdk_has_no_more_than_the_verbs_and_wait():
    public = {n for n in vars(sdk.Client) if not n.startswith("_")}
    assert public == VERBS | {"local", "command", "wait"}


def test_command_and_local_give_the_same_answers(config):
    line = [sys.executable, "-m", "clipfactory.cli", "--config", str(config)]
    a, b = sdk.Client.local(config), sdk.Client.command(line)
    for ask_ in (lambda c: c.status(), lambda c: c.status("nope"), lambda c: c.review(), lambda c: c.retry("nope"), lambda c: c.run("nope", clips=2, style="podcast_clean"),
                 lambda c: c.add("/no/such file.mp4", creator="self", grant="own", title="A = b", paid=True)):
        assert ask_(a) == ask_(b)
    assert b.add("/no/x.mp4", creator="self", grant="own")["state"] == "not_found"


def test_trouble_is_an_answer(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("nonsense: 1\n")
    assert sdk.Client.local(bad).status()["state"] == "bad_config"
    assert sdk.Client.command(["/no/such/program"]).status()["blocked_by"][0]["what"] == "command"
    assert "no JSON" in sdk.Client.command(["true"]).status()["blocked_by"][0]["why"]
    assert "no answer within" in sdk.Client.command(["sh", "-c", "sleep 5"], timeout_s=0.2).status()["blocked_by"][0]["why"]


def test_wait():
    states = iter(["queued", "running", "running", "blocked"])
    c = sdk.Client(lambda verb, args: {"ok": True, "state": next(states), "data": {}, "blocked_by": [], "next": []})
    assert c.wait("job", poll_s=0)["state"] == "blocked"
    c = sdk.Client(lambda verb, args: {"ok": True, "state": "running", "data": {}, "blocked_by": [], "next": []})
    assert c.wait("job", poll_s=0.01, timeout_s=0.05) == {"ok": False, "state": "timeout", "data": {}, "blocked_by": [], "next": []}


def test_events_as_lines(config):
    with Factory(Config.load(config)) as f:
        for i in range(3):
            f.events.emit("clip.made" if i else "job.done", f"c{i}", n=i)
    env = os.environ | {"CLIPFACTORY_CONFIG": str(config)}
    out = subprocess.run([sys.executable, "-m", "clipfactory.sdk", "events", "--kind", "clip."], capture_output=True, text=True, env=env, check=True).stdout
    rows = [json.loads(x) for x in out.splitlines()]
    assert [r["subject"] for r in rows] == ["c1", "c2"]
    assert [e["subject"] for e in sdk.events(config, after=rows[0]["id"])] == ["c2"]
    p = subprocess.Popen([sys.executable, "-m", "clipfactory.sdk", "events", "--follow", "--after", str(rows[1]["id"])], stdout=subprocess.PIPE, text=True, env=env)
    try:
        import time
        time.sleep(1.5)
        with Factory(Config.load(config)) as f:
            f.events.emit("clip.made", "late")
        assert json.loads(p.stdout.readline())["subject"] == "late"
    finally:
        p.kill()
        p.wait()

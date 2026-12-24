"""The factory as an MCP server with exactly six tools: add, run, status, review, retry, doctor.

    clipfactory-mcp                                  # stdio, for an agent on this machine or through ssh
    clipfactory-mcp --http --port 8711               # Streamable HTTP on 127.0.0.1, behind the agent token

Approving, confirming permissions, accepting terms, setting the passphrase and the publishing and earning switches are not
here and cannot be reached: the tools take no credential, no config path and no free arguments.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import ipaddress
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from clipfactory import __version__
from clipfactory.sdk import Client, Reply, for_agent

TOKEN_ENV = "CLIPFACTORY_AGENT_TOKEN"
MIN_TOKEN = 32
INSTRUCTIONS = """Makes short clips from long videos that the owner may use.
Order of work: add -> run -> status -> review. Work goes on in the background: run answers at once with a job_id; ask status about it later.
Read `state` and `blocked_by` in every answer. `next` holds steps for you, `person` holds steps that only a person may do: pass them on word for word.
Only a person approves clips and permissions. Never look for a way around that, and never stop or restart other programs."""


class Blocker(BaseModel):
    model_config = ConfigDict(extra="allow")

    what: str
    why: str
    fix: str
    who: str


class Answer(BaseModel):
    """Every tool answers in this shape."""
    ok: bool
    state: str
    data: dict[str, Any]
    blocked_by: list[Blocker] = Field(description="what stands in the way, why, one fix, and who can do it")
    next: list[str] = Field(description="steps you may do now")
    person: list[str] = Field(description="steps that only a person may do; pass them on")


def build(client: Client | None = None) -> MCPServer:
    cf = client or Client.local()
    server: MCPServer = MCPServer("clipfactory", instructions=INSTRUCTIONS, version=__version__, log_level="WARNING", subscriptions=False)
    reads, writes = ToolAnnotations(read_only_hint=True, open_world_hint=False), ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

    def answer(reply: Reply) -> Answer:
        return Answer.model_validate(for_agent(reply))

    @server.tool(annotations=writes)
    def add(path: Annotated[str, Field(description="absolute path of the video on the factory's machine")],
            creator: Annotated[str, Field(description="id of the owner of the footage, given by the person")],
            grant: Annotated[str, Field(description="id of the permission that covers it, given by the person; never invent one")],
            title: str | None = None, niche: Annotated[str | None, Field(description="podcast, education, gaming, ...")] = None,
            campaign: Annotated[str | None, Field(description="id of the campaign, if there is one")] = None,
            url: Annotated[str | None, Field(description="where the video came from")] = None,
            paid: Annotated[bool, Field(description="someone pays for these clips; needs campaign")] = False) -> Answer:
        """Bring in one video. It is copied, checked and tied to a permission. Gives a use_id for `run`. Adding the same file again is harmless."""
        return answer(cf.add(path, creator=creator, grant=grant, title=title, niche=niche, campaign=campaign, url=url, paid=paid))

    @server.tool(annotations=writes)
    def run(use_id: Annotated[str, Field(description="from add")], clips: Annotated[int, Field(ge=1, le=30)] = 3, style: str = "auto", profile: str = "shorts", selector: str = "auto") -> Answer:
        """Make clips from a video that was added. Answers at once with a job_id; the work takes minutes to hours. The same call again gives the same job."""
        return answer(cf.run(use_id, clips=clips, style=style, profile=profile, selector=selector))

    @server.tool(annotations=reads)
    def status(id: Annotated[str | None, Field(description="a use_id, job_id or clip_id; leave out for everything")] = None) -> Answer:  # noqa: A002
        """What is going on, what is blocked and why, and the paths of finished files. Ask once and report; do not ask again and again."""
        return answer(cf.status(id))

    @server.tool(annotations=reads)
    def review(clip_id: Annotated[str | None, Field(description="leave out for the list of clips that wait")] = None) -> Answer:
        """Clips that wait for a person's decision, or one clip with its quality report. This only shows; it never decides."""
        return answer(cf.review(clip_id))

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False))
    def retry(id: Annotated[str, Field(description="the id of what failed, was quarantined or was made with something missing")]) -> Answer:  # noqa: A002
        """Try failed work again, once. If it fails again, report it."""
        return answer(cf.retry(id))

    @server.tool(annotations=reads)
    def doctor() -> Answer:
        """What is missing or unhealthy on the machine, each with one fix."""
        return answer(cf.doctor())

    return server


# ------------------------------------------------------------------ http
def agent_tokens(data_dir: Path, env_token: str = "") -> Callable[[str], bool]:
    """Knows the agent token of the HTTP API (its hash is in ``<data_dir>/operator/agent-token.json``) and one from the environment."""
    if env_token and len(env_token) < MIN_TOKEN:
        raise ValueError(f"{TOKEN_ENV} must hold at least {MIN_TOKEN} characters; make one with: openssl rand -hex 32")
    file, fixed = data_dir / "operator" / "agent-token.json", hashlib.sha256(env_token.encode()).hexdigest() if env_token else None

    def known() -> list[str]:
        try:
            return [x for x in (fixed, json.loads(file.read_text())["sha256"]) if x]     # read each time: a new token ends the old one
        except (OSError, ValueError, KeyError):
            return [fixed] if fixed else []

    if not known():
        raise ValueError(f"there is no agent token; make one with: clipfactory-api agent-token, or set {TOKEN_ENV}")

    def check(token: str) -> bool:
        given = hashlib.sha256(token.encode()).hexdigest()
        return any([hmac.compare_digest(given, k) for k in known()])

    return check


class _Bearer:
    """Lets nobody in without the token. Pure ASGI, so nothing of the request is read before the check."""

    def __init__(self, app: Any, check: Callable[[str], bool]) -> None:
        self.app, self.check = app, check

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return None
        given = [v.decode("latin-1") for k, v in scope["headers"] if k == b"authorization"]
        if len(given) == 1 and given[0].startswith("Bearer ") and self.check(given[0][7:]):
            return await self.app(scope, receive, send)
        await send({"type": "http.response.start", "status": 401, "headers": [(b"www-authenticate", b"Bearer"), (b"content-length", b"0")]})
        await send({"type": "http.response.body", "body": b""})


def http_app(check: Callable[[str], bool], client: Client | None = None, *, port: int = 8711) -> Any:
    hosts = [f"{h}{p}" for h in ("127.0.0.1", "localhost", "[::1]") for p in ("", f":{port}")]
    app = build(client).streamable_http_app(json_response=True, stateless_http=True, max_request_body_size=256 * 1024,
                                            transport_security=TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=[]))
    return _Bearer(app, check)


def loopback(host: str) -> str:
    """This server is never offered to a network. Reach it from elsewhere through an ssh tunnel."""
    try:
        if ipaddress.ip_address(host).is_loopback:
            return host
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("only 127.0.0.1 or ::1; from another machine use ssh")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="clipfactory-mcp", description="The six verbs of the clip factory as an MCP server.")
    ap.add_argument("--http", action="store_true", help="serve HTTP on this machine instead of stdio; needs an agent token")
    ap.add_argument("--host", type=loopback, default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8711)
    ap.add_argument("--config")
    a = ap.parse_args(argv)
    client = Client.local(a.config)
    if not a.http:
        build(client).run()
        return 0
    from clipfactory.core.config import Config
    try:                                                 # a ConfigError is a ValueError
        app = http_app(agent_tokens(Config.load(a.config).paths.data_dir, os.environ.pop(TOKEN_ENV, "")), client, port=a.port)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    import uvicorn
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning", access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

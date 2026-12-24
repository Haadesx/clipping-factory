"""The HTTP face of the factory.

Looking needs a sign-in (a person) or a token (the agent). Changing anything needs a recent passphrase, except the six
verbs, which the agent may use. Every change leaves one ``audit.*`` event that names who asked and what came of it.
"""
import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import mimetypes
import tempfile
import threading
import time
from collections.abc import AsyncIterator, Callable, Mapping
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from clipfactory.core.config import Config
from clipfactory.core.db import ConflictError
from clipfactory.core.models import Clip
from clipfactory.core.secretscan import redact, redact_value
from clipfactory.distribution.review import Reason, ReviewError, Trim, trimmed
from clipfactory.editing.styles import root
from clipfactory.orchestrator.approval import NotAuthorised
from clipfactory.service import Factory, refuse

from .auth import AgentKey, Sessions, SlowDown, Who
from .queries import SHOWN, Views, clean, to_vtt, visible, worker_signs
from .settings import ApiSettings, settings

log = logging.getLogger(__name__)
PAGES = Path(__file__).resolve().parents[1] / "dashboard"
FONTS = {"text-500": "bevietnampro/BeVietnamPro-Medium.ttf", "text-600": "bevietnampro/BeVietnamPro-SemiBold.ttf", "slate-700": "barlowcondensed/BarlowCondensed-Bold.ttf"}
BODY_LIMIT = 64 * 1024
TABLE_LIMIT = 3 * 1024 * 1024                            # a table with view counts, and nothing else, may be bigger
MAX_STREAMS = 16
PULSE_S = 5.0
STATUS = {"not_found": 404, "usage": 400, "bad_config": 500, "needs_person": 403, "changed": 409}
QUIET = ("provenance.record",)                           # bookkeeping nobody needs to see live
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; media-src 'self'; connect-src 'self'; manifest-src 'self'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types 'none'")
HEADERS = {"content-security-policy": CSP, "x-content-type-options": "nosniff", "referrer-policy": "no-referrer", "x-frame-options": "DENY",
           "cross-origin-opener-policy": "same-origin", "cross-origin-resource-policy": "same-origin", "permissions-policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()"}


class Refused(Exception):
    def __init__(self, status: int, what: str, why: str, fix: str, state: str = "refused", headers: Mapping[str, str] | None = None) -> None:
        self.status, self.headers = status, dict(headers or {})
        self.reply = refuse(what, why, fix, state=state)
        super().__init__(why)


# ------------------------------------------------------------------ the outer wall
class Wall:
    """Checks the host name, caps the size of a request and puts the security headers on every answer, errors included."""

    def __init__(self, app: ASGIApp, names: set[str], https: bool) -> None:
        self.app, self.names, self.https = app, names, https

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        extra = [(k.encode(), v.encode()) for k, v in HEADERS.items()] + ([(b"strict-transport-security", b"max-age=31536000")] if self.https else [])

        started = False

        async def out(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                have = {k for k, _ in message["headers"]}
                message["headers"] = [*message["headers"], *(h for h in extra if h[0] not in have)]
                if b"cache-control" not in have:
                    message["headers"].append((b"cache-control", b"no-store"))
            await send(message)

        hosts = [v.decode("latin-1") for k, v in scope["headers"] if k == b"host"]
        if len(hosts) != 1 or host_name(hosts[0]) not in self.names:
            await PlainTextResponse("This name is not one this page answers to. See docs/DASHBOARD.md, allowed_hosts.", 421)(scope, receive, out)
            return
        size, bodyless = 0, scope["method"] in ("GET", "HEAD", "OPTIONS")
        most = TABLE_LIMIT if scope["path"] == "/api/numbers" else BODY_LIMIT
        for k, v in scope["headers"]:
            if k == b"content-length" and (not v.isdigit() or int(v) > (0 if bodyless else most)):
                await PlainTextResponse("Too big.", 413)(scope, receive, out)
                return

        async def bounded() -> Message:
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            return {"type": "http.disconnect"} if size > most else message

        try:
            await self.app(scope, bounded, out)
        except Exception:
            if not started:
                raise
            # A bug: ``_bug`` has answered and logged it with keys masked. Passing it on would log it once more, unmasked.


def host_name(value: str) -> str:
    try:
        return (urlsplit(f"//{value}").hostname or "").lower()
    except ValueError:
        return ""


# ------------------------------------------------------------------ what may be sent
class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=2000)


Id = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9_.:/-]+$")]
Sha = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class SignIn(Body):
    passphrase: str = Field(min_length=1, max_length=1000, repr=False)


class Add(Body):
    path: str = Field(min_length=1, max_length=4000)
    creator_id: Id
    grant_id: Id
    campaign_id: Id | None = None
    title: str | None = None
    niche: str | None = None
    url: str | None = None
    paid: bool = False


class Run(Body):
    use_id: Id
    clips: int = 3
    style: str = "auto"
    profile: str = "shorts"
    selector: str = "auto"


class One(Body):
    id: Id


class Decide(Body):
    outcome: Literal["approve", "reject", "revoke"]
    render_sha256: Sha                                   # what was on the screen; without it nobody can know what was approved
    reasons: list[Reason] = Field(default_factory=list, max_length=8)
    note: str | None = None
    seconds: float | None = Field(default=None, ge=0, le=86400)


class Revise(Body):
    style: str | None = None
    profile: str | None = None
    trim: Trim | None = None
    words: dict[str, str] | None = Field(default=None, max_length=50)
    hook: str | None = None
    title: str | None = None
    seed: int | None = None
    crop_side: Literal["left", "right"] | None = None
    reasons: list[Reason] = Field(default_factory=list, max_length=8)
    note: str | None = None
    seconds: float | None = Field(default=None, ge=0, le=86400)


class OnePlatform(Body):
    platform: Id | None = None


class Text(Body):
    platform: Id
    text_hash: Annotated[str, Field(min_length=8, max_length=128)]   # the words that were on the screen


class Posted(Body):
    platform: Id
    url: str = Field(min_length=8)
    account: str = Field(default="", max_length=100)
    posted_at: AwareDatetime | None = None
    privacy: Literal["private", "unlisted", "public"] | None = None


class Numbers(Body):
    text: str = Field(min_length=1, max_length=TABLE_LIMIT)
    format: dict[str, str | None] = Field(max_length=30)
    captured_at: AwareDatetime | None = None


class Received(Body):
    amount: str = Field(min_length=1, max_length=20)
    evidence: str = Field(min_length=3, max_length=300)
    source: str = Field(min_length=1, max_length=100)
    clip_id: Id | None = None
    campaign_id: Id | None = None
    on: AwareDatetime | None = None
    note: str | None = None


class Prefer(Body):
    winner: Id
    loser: Id


class Nothing(Body):
    pass


class Kind(Body):
    kind: Literal["all", "ingest", "sources", "clips", "packages", "source", "clip", "package"] = "all"


class Confirm(Body):
    ids: list[Id] = Field(min_length=1, max_length=200)
    note: str = Field(min_length=3)


class Accept(Body):
    rule: Id
    subject: Id
    reason: str = Field(min_length=3)


class Terms(Body):
    campaign_id: Id


# ------------------------------------------------------------------ the app
def create_app(cfg: Config, *, factory: Factory | None = None) -> FastAPI:
    own: ApiSettings = settings(cfg)
    f = factory or Factory(cfg)
    sessions, agent, views = Sessions(f.authority, own.look_days, cfg.approval.session_minutes), AgentKey(cfg.paths.data_dir), Views(f)
    cookie = "__Host-clipfactory" if own.https else "clipfactory"
    streams = threading.Semaphore(MAX_STREAMS)
    closing = asyncio.Event()

    @contextlib.asynccontextmanager
    async def life(_: FastAPI) -> AsyncIterator[None]:
        yield
        closing.set()
        if factory is None:
            f.close()

    app = FastAPI(title="clipping-factory", docs_url=None, redoc_url=None, openapi_url=None, lifespan=life)
    inner = app.build_middleware_stack
    app.build_middleware_stack = lambda: Wall(inner(), own.names, own.https)   # outermost, so that even the answer to a bug has the headers
    app.state.factory, app.state.sessions, app.state.agent = f, sessions, agent

    # -------------------------------------------------------------- answers
    def send(reply: Any, status: int = 200, headers: Mapping[str, str] | None = None) -> JSONResponse:
        return JSONResponse(redact_value(clean(json.loads(json.dumps(reply, default=str)), cfg.paths.data_dir)), status, dict(headers or {}))

    def answer(reply: dict[str, Any]) -> JSONResponse:
        return send(reply, 200 if reply["ok"] else STATUS.get(reply["state"], 409))

    @app.exception_handler(Refused)
    async def _refused(_: Request, e: Refused) -> JSONResponse:
        return send(e.reply, e.status, e.headers)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        where = ".".join(str(x) for x in e.errors()[0]["loc"] if x != "body") or "the request"   # never the value: it may be a passphrase
        return send(refuse(where, f"'{where}' is missing or has a value that is not accepted", "Correct it and send it again.", state="usage"), 400)

    @app.exception_handler(HTTPException)
    async def _http(_: Request, e: HTTPException) -> JSONResponse:
        return send(refuse("address", "there is nothing at this address" if e.status_code == 404 else "this cannot be done here", "Go to the start page.", state="not_found" if e.status_code == 404 else "usage"), e.status_code)

    @app.exception_handler(Exception)
    async def _bug(request: Request, e: Exception) -> JSONResponse:
        log.error("%s %s failed: %s", request.method, request.url.path, redact(f"{type(e).__name__}: {e}"))
        return send(refuse("factory", "something went wrong inside the factory", "This is a bug. The server's log has the details.", state="error"), 500)

    # -------------------------------------------------------------- who
    def who(request: Request) -> Who:
        """The agent by its token, a person by the cookie. A request that names a token never falls back to the cookie."""
        header = request.headers.get("authorization")
        if header is not None:
            kind, _, token = header.partition(" ")
            if kind.lower() == "bearer" and agent.matches(token.strip()):
                return Who("agent", "agent")
            raise Refused(401, "token", "this token is not valid", "Make a new one: python -m clipfactory.api agent-token", "sign_in")
        found = sessions.find(request.cookies.get(cookie))
        if found is None:
            raise Refused(401, "sign in", "nobody is signed in", "Sign in with your passphrase.", "sign_in")
        return found

    def same_page(request: Request) -> None:
        """A form on another site can send a cookie along, but not these."""
        if (request.headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
            raise Refused(415, "request", "only JSON is accepted", "Send application/json.", "usage")
        origin = request.headers.get("origin")
        if origin is not None and urlsplit(origin).netloc.lower() != request.headers["host"].lower():
            raise Refused(403, "request", "this request came from another site", "Use the dashboard's own page.", "refused")

    def changer(request: Request, me: Annotated[Who, Depends(who)]) -> Who:
        same_page(request)
        if me.role != "agent":
            if not hmac.compare_digest(request.headers.get("x-csrf", ""), me.csrf or ""):
                raise Refused(403, "request", "this request did not come from the page you signed in on", "Reload the page.", "refused")
        return me

    def verb(me: Annotated[Who, Depends(changer)]) -> Who:
        """For the six verbs: the agent, or a person who proved themselves recently."""
        return me if me.role == "agent" else person(me)

    def person(me: Annotated[Who, Depends(changer)]) -> Who:
        if me.role == "agent":
            raise Refused(403, "approval", "only a person can do this, and an agent asked", "Ask the operator to do it on the dashboard.", "needs_person")
        if me.role != "operator":
            raise Refused(403, "approval", "your sign-in is too old to change something", "Type your passphrase again.", "passphrase")
        return me

    Looker, Verb, Person = Annotated[Who, Depends(who)], Annotated[Who, Depends(verb)], Annotated[Who, Depends(person)]

    def act(me: Who, what: str, subject: str | None, do: Callable[[], dict[str, Any]], **about: Any) -> JSONResponse:
        """Do it, then write down who asked and what came of it, a refusal included."""
        reply = do()
        f.events.emit(f"audit.{what}", subject, level="info" if reply["ok"] else "warning", by=me.name, role=me.role, ok=reply["ok"], result=reply["state"], **about)
        return answer(reply)

    # -------------------------------------------------------------- signing in
    def about_me(me: Who | None) -> dict[str, Any]:
        return {"role": me.role if me else None, "name": me.name if me else None, "csrf": me.csrf if me else None, "decide_until": me.decide_until if me else None,
                "passphrase_set": f.authority.is_set, "now": time.time()}

    @app.get("/api/session")
    def session(request: Request) -> JSONResponse:
        return send(about_me(sessions.find(request.cookies.get(cookie))))

    @app.post("/api/session")
    def sign_in(request: Request, body: SignIn) -> JSONResponse:
        same_page(request)
        try:
            sid, made = sessions.sign_in(body.passphrase)
        except SlowDown as e:
            raise Refused(429, "passphrase", str(e), f"Try again in {e.seconds} seconds.", "wait", {"retry-after": str(e.seconds)}) from None
        except NotAuthorised as e:
            locked = "too many" in e.why
            f.events.emit("audit.sign_in", None, level="warning", ok=False, result="locked" if locked else "refused")
            raise Refused(429 if locked else 403, "passphrase", e.why, e.fix, "wait" if locked else "passphrase") from None
        sessions.sign_out(request.cookies.get(cookie))
        f.events.emit("audit.sign_in", None, by=made.name, ok=True, result="signed_in")
        reply = send(about_me(sessions.find(sid)))
        reply.set_cookie(cookie, sid, max_age=int(sessions.look_s), path="/", secure=own.https, httponly=True, samesite="strict")
        return reply

    @app.delete("/api/session")
    def sign_out(request: Request, me: Annotated[Who, Depends(changer)]) -> JSONResponse:
        sessions.sign_out(request.cookies.get(cookie))
        f.events.emit("audit.sign_out", None, by=me.name, ok=True)
        reply = send(about_me(None))
        reply.delete_cookie(cookie, path="/", secure=own.https, httponly=True, samesite="strict")
        return reply

    # -------------------------------------------------------------- the service: looking
    @app.get("/api/status")
    def status(_: Looker) -> JSONResponse:
        return answer(f.status())

    @app.get("/api/status/{some_id:path}")
    def status_of(some_id: str, _: Looker) -> JSONResponse:
        return answer(f.status(some_id))

    @app.get("/api/review")
    def review(_: Looker) -> JSONResponse:
        return answer(f.review())

    @app.get("/api/review/{clip_id}")
    def review_one(clip_id: str, _: Looker) -> JSONResponse:
        return answer(f.review(clip_id))

    @app.get("/api/doctor")
    def doctor(_: Looker) -> JSONResponse:
        return send(f.doctor())                          # unhealthy is an answer, not an error of this request

    @app.get("/api/report/{kind}")
    def report(kind: str, _: Looker) -> JSONResponse:
        return answer(f.report(kind))

    @app.get("/api/opportunities")
    def opportunities(_: Looker) -> JSONResponse:
        return answer(f.opportunities())

    # -------------------------------------------------------------- the service: the verbs that change something
    def allowed_folder(path: str) -> bool:
        """The agent names a file on this machine, so it may only name files where videos are handed over."""
        folders = [p.expanduser().resolve() for p in (*own.agent_folders, *(w.path for w in cfg.pipeline.watch))]
        real = Path(path).expanduser().resolve()
        return any(real.is_relative_to(x) for x in folders)

    @app.post("/api/add")
    def add(body: Add, me: Verb) -> JSONResponse:
        if me.role == "agent" and not allowed_folder(body.path):
            no = refuse("file", "the agent may only add files from the hand-over folders", "Put the file there, or name the folder under stages.api.agent_folders in the config.")
            f.note_refused(body.path, no["blocked_by"])   # without what was asked for, so that nobody can bring it in by "try again"
            return act(me, "add", None, lambda: no, file=Path(body.path).name)
        return act(me, "add", body.grant_id, lambda: f.add(body.path, **body.model_dump(exclude={"path"})), file=Path(body.path).name)

    @app.post("/api/run")
    def run(body: Run, me: Verb) -> JSONResponse:
        return act(me, "run", body.use_id, lambda: f.run(**body.model_dump()), clips=body.clips, style=body.style)

    @app.post("/api/retry")
    def retry(body: One, me: Verb) -> JSONResponse:
        return act(me, "retry", body.id, lambda: f.retry(body.id))

    # -------------------------------------------------------------- the service: people only
    @app.post("/api/clips/{clip_id}/decide")
    def decide(clip_id: str, body: Decide, me: Person) -> JSONResponse:
        if body.outcome == "reject" and not body.reasons:
            return answer(refuse("reason", "a rejection needs a reason, because the reasons are what the factory learns from", "Choose at least one.", state="usage"))
        return act(me, body.outcome, clip_id, lambda: f.decide(clip_id, body.outcome, credential=me.credential, reasons=[r.value for r in body.reasons], note=body.note, render_sha256=body.render_sha256, seconds=body.seconds),
                   render=body.render_sha256, reasons=[r.value for r in body.reasons], seconds=body.seconds)

    @app.post("/api/clips/{clip_id}/revise")
    def revise(clip_id: str, body: Revise, me: Person) -> JSONResponse:
        changes = body.model_dump(exclude_none=True, exclude={"trim", "reasons", "note", "seconds"})

        def go() -> dict[str, Any]:
            if body.trim is not None:
                clip = f.store.get(Clip, clip_id)
                if clip is None:
                    return refuse("id", f"nothing here is called {clip_id}", "Go back to the list.", state="not_found")
                try:
                    changes["start"], changes["end"] = trimmed(f.store, clip, body.trim)
                except (ReviewError, ConflictError) as e:
                    return refuse("trim", str(e), "Take off less, or reject the clip and say that the moment is wrong.", state="usage")
            return f.revise(clip_id, changes, credential=me.credential, reasons=[x.value for x in body.reasons], note=body.note, seconds=body.seconds)

        return act(me, "revise", clip_id, go, changes=body.model_dump(mode="json", exclude_none=True))

    @app.post("/api/dismiss")
    def dismiss(body: One, me: Person) -> JSONResponse:
        return act(me, "dismiss", body.id, lambda: f.dismiss(body.id))

    # -------------------------------------------------------------- after the approval: people only
    @app.post("/api/clips/{clip_id}/export")
    def export(clip_id: str, body: OnePlatform, me: Person) -> JSONResponse:
        return act(me, "export", clip_id, lambda: f.export(clip_id, body.platform), platform=body.platform)

    @app.post("/api/clips/{clip_id}/text")
    def approve_text(clip_id: str, body: Text, me: Person) -> JSONResponse:
        return act(me, "approve_text", clip_id, lambda: f.approve_text(clip_id, body.platform, credential=me.credential, text_hash=body.text_hash), platform=body.platform)

    @app.post("/api/clips/{clip_id}/posted")
    def posted(clip_id: str, body: Posted, me: Person) -> JSONResponse:
        return act(me, "posted", clip_id, lambda: f.posted(clip_id, body.platform, body.url.strip(), credential=me.credential, account=body.account.strip(), posted_at=body.posted_at, privacy=body.privacy),
                   platform=body.platform)

    @app.post("/api/numbers")
    def numbers(body: Numbers, me: Person) -> JSONResponse:
        """View counts from a table. The file goes away again; what was read stays."""
        def go() -> dict[str, Any]:
            with tempfile.TemporaryDirectory(prefix="numbers-") as d:
                path = Path(d) / "table.csv"
                path.write_text(body.text, encoding="utf-8", newline="")
                return f.import_metrics(path, {k: v for k, v in body.format.items() if v}, captured_at=body.captured_at)
        reply = act(me, "numbers", None, go)
        if reply.status_code == 409 and json.loads(reply.body)["state"] == "partly_imported":
            reply.status_code = 200                      # some rows went in; which did not is in the answer
        return reply

    @app.post("/api/money/received")
    def received(body: Received, me: Person) -> JSONResponse:
        return act(me, "received", body.clip_id or body.campaign_id, lambda: f.received(body.amount.strip().removeprefix("$"), evidence=body.evidence.strip(), source=body.source.strip(), credential=me.credential,
                                                                                    clip_id=body.clip_id, campaign_id=body.campaign_id, on=body.on, note=body.note), amount=body.amount, evidence=body.evidence)

    @app.post("/api/prefer")
    def prefer(body: Prefer, me: Person) -> JSONResponse:
        blind = not {body.winner, body.loser} & views.answered(me.name)       # we know what this person has seen; the page need not say
        return act(me, "prefer", body.winner, lambda: f.prefer(body.winner, body.loser, credential=me.credential, blind=blind), over=body.loser, blind=blind)

    @app.post("/api/rating-pack")
    def rating_pack(body: Nothing, me: Person) -> JSONResponse:
        return act(me, "rating_pack", None, lambda: f.rating_pack(credential=me.credential))

    @app.get("/api/rating-sheet.csv")
    def rating_sheet(_: Looker) -> Response:
        """Numbers and empty cells. Which clip is which stands in key.json, and that file is not given out."""
        try:
            text = (f.rating_folder / "rating_sheet.csv").read_text(encoding="utf-8")
        except OSError:
            raise HTTPException(404) from None
        return Response(text, media_type="text/csv; charset=utf-8", headers={"content-disposition": 'attachment; filename="rating_sheet.csv"'})

    @app.post("/api/pause")
    def pause(body: Kind, me: Person) -> JSONResponse:
        return act(me, "pause", body.kind, lambda: f.pause(body.kind))

    @app.post("/api/resume")
    def resume(body: Kind, me: Person) -> JSONResponse:
        return act(me, "resume", body.kind, lambda: f.resume(body.kind))

    @app.post("/api/cancel")
    def cancel(body: One, me: Person) -> JSONResponse:
        return act(me, "cancel", body.id, lambda: f.cancel(body.id))

    @app.post("/api/permissions/confirm")
    def confirm(body: Confirm, me: Person) -> JSONResponse:
        ids = list(dict.fromkeys(body.ids))
        return act(me, "confirm", ",".join(ids)[:200], lambda: f.confirm_grants(ids, credential=me.credential, note=body.note), permissions=ids, note=body.note)

    @app.post("/api/exceptions")
    def accept(body: Accept, me: Person) -> JSONResponse:
        return act(me, "accept", body.subject, lambda: f.accept_exception(body.rule, body.subject, credential=me.credential, reason=body.reason), rule=body.rule, reason=body.reason)

    @app.post("/api/terms")
    def terms(body: Terms, me: Person) -> JSONResponse:
        return act(me, "accept_terms", body.campaign_id, lambda: f.accept_terms(body.campaign_id, credential=me.credential))

    # -------------------------------------------------------------- pages of the dashboard
    pages: dict[str, Callable[[], dict[str, Any]]] = {"now": views.now, "review": views.review, "queue": views.queue, "sources": views.sources, "library": views.library, "money": views.money,
                                                      "opportunities": views.opportunities, "engine": views.engine}

    @app.get("/api/view/health")
    def health(_: Looker, fresh: bool = False) -> JSONResponse:
        return send(views.health.get(f, fresh))

    @app.get("/api/view/clip/{clip_id}")
    def one_clip(clip_id: str, _: Looker) -> JSONResponse:
        found = views.clip(clip_id)
        return send(found) if found else send(refuse("clip", "there is no clip with this id", "Go back to the list.", state="not_found"), 404)

    @app.get("/api/view/post/{clip_id}")
    def one_post(clip_id: str, _: Looker) -> JSONResponse:
        found = views.post(clip_id)
        return send(found) if found else send(refuse("clip", "there is no clip with this id", "Go back to the list.", state="not_found"), 404)

    @app.get("/api/view/compare")
    def compare(me: Looker, skip: Annotated[str, Query(max_length=4000)] = "") -> JSONResponse:
        return send(views.compare(me.name, skip.split(",") if skip else ()))

    @app.get("/api/view/{name}")
    def page(name: str, _: Looker) -> JSONResponse:
        if name not in pages:
            raise HTTPException(404)
        return send(pages[name]())

    # -------------------------------------------------------------- video, by content id
    @app.api_route("/media/{sha}", methods=["GET", "HEAD"])
    def media(sha: str, _: Looker) -> Response:
        path = visible(SHOWN, sha, f)
        if path is None:
            raise HTTPException(404)
        kind = mimetypes.guess_type(path.name)[0] or ""
        kind = kind if kind in ("video/mp4", "image/jpeg", "image/png") else "text/plain; charset=utf-8"
        return FileResponse(path, media_type=kind, headers={"cache-control": "private, max-age=31536000, immutable", "etag": f'"{sha}"'})

    @app.get("/media/{sha}/captions.vtt")
    def captions(sha: str, _: Looker) -> Response:
        path = visible(("captions",), sha, f)
        if path is None:
            raise HTTPException(404)
        return Response(to_vtt(path.read_text(encoding="utf-8", errors="replace")), media_type="text/vtt; charset=utf-8", headers={"cache-control": "private, max-age=31536000, immutable"})

    # -------------------------------------------------------------- live
    @app.get("/api/events")
    async def live(request: Request, _: Looker, after: int | None = None) -> Response:
        seen = request.headers.get("last-event-id") or ""
        start = int(seen) if seen.isdigit() else after
        if not streams.acquire(blocking=False):
            raise Refused(503, "live view", "too many pages are open", "Close some of them.", "busy", {"retry-after": "10"})

        async def flow() -> AsyncIterator[str]:
            last = start if start is not None else await run_in_threadpool(f.events.last_id)
            pulse, shown = 0.0, None
            try:
                yield "retry: 2000\n\n"
                while not closing.is_set() and not await request.is_disconnected():
                    try:
                        await run_in_threadpool(who, request)
                    except Refused:
                        yield "event: signed-out\ndata: {}\n\n"
                        return
                    for e in await run_in_threadpool(f.events.tail, last, limit=200):
                        last = e.id
                        if not e.kind.startswith(QUIET):
                            about = {"id": e.id, "kind": e.kind, "subject": e.subject, "at": e.at, "level": e.level}
                            yield f"id: {e.id}\nevent: happened\ndata: {json.dumps(redact_value(about))}\n\n"
                    signs = await run_in_threadpool(worker_signs, f)
                    doing = [{k: d.get(k) for k in ("job", "stage", "percent", "seconds")} for d in signs["doing"]]
                    now = {"running": signs["running"], "waiting": signs["waiting"], "doing": doing}
                    if now != shown or time.monotonic() - pulse > PULSE_S:
                        shown, pulse = now, time.monotonic()
                        yield f"event: pulse\ndata: {json.dumps(now | {'at': time.time()})}\n\n"
                    await asyncio.sleep(1.0)
            finally:
                streams.release()

        return StreamingResponse(flow(), media_type="text/event-stream", headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    # -------------------------------------------------------------- the page itself
    files = page_files()

    @app.get("/{name:path}")
    def static(name: str, request: Request) -> Response:
        """Only names that were on the list when we started; a path is never put together from the request."""
        found = files.get(name or "index.html")
        if found is None:
            raise HTTPException(404)
        body, kind, tag = found
        headers = {"etag": tag, "cache-control": "no-cache" if not name.startswith("fonts/") else "public, max-age=604800"}
        return Response(status_code=304, headers=headers) if request.headers.get("if-none-match") == tag else Response(body, media_type=kind, headers=headers)

    return app


def page_files() -> dict[str, tuple[bytes, str, str]]:
    kinds = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml", ".webmanifest": "application/manifest+json", ".png": "image/png"}
    found = {str(p.relative_to(PAGES)): p for p in PAGES.rglob("*") if p.suffix in kinds and p.is_file()}
    out = {name: (body := p.read_bytes(), kinds[p.suffix], f'"{hashlib.sha256(body).hexdigest()[:20]}"') for name, p in found.items()}
    for name, file in FONTS.items():
        body = (root() / "assets" / "fonts" / file).read_bytes()
        out[f"fonts/{name}.ttf"] = (body, "font/ttf", f'"{hashlib.sha256(body).hexdigest()[:20]}"')
    return out

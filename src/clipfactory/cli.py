"""``clipfactory``: a thin wrapper around ``service.Factory``.

Every command prints one JSON object when its output is not a terminal, or with ``--json``; short text otherwise.
Exit codes: 0 done; 1 a bug; 2 wrong use or config; 3 refused or waiting for something (see blocked_by); 4 not found;
5 failed or unhealthy; 6 ``--wait`` gave up.
"""
from __future__ import annotations

import getpass
import json
import os
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import typer

from clipfactory.core.config import Config, ConfigError

CODES = {"usage": 2, "bad_config": 2, "not_found": 4, "failed": 5, "unhealthy": 5, "cancelled": 5, "error": 1, "partly_imported": 5, "timeout": 6}
MORE = "More"
cli = typer.Typer(add_completion=False, no_args_is_help=True, pretty_exceptions_enable=False, rich_markup_mode=None,
                  help="Turns long videos you may use into short clips. Options for every command: --json, --text, --config FILE.",
                  epilog="Exit codes: 0 done, 1 bug, 2 wrong use, 3 refused or waiting (see blocked_by), 4 not found, 5 failed, 6 --wait gave up.")
operator = typer.Typer(no_args_is_help=True, help="Permissions, campaigns and the approval passphrase. The steps that count ask for the passphrase.")
config = typer.Typer(no_args_is_help=True, help="The config file.")
cli.add_typer(operator, name="operator", rich_help_panel=MORE)
cli.add_typer(config, name="config", rich_help_panel=MORE)


class _Out:
    as_json = True
    config: str | None = None


class Done(Exception):
    def __init__(self, code: int) -> None:
        self.code = code


# -------------------------------------------------------------- printing
def emit(reply: dict[str, Any], text: Callable[[dict[str, Any]], list[str]] | None = None) -> None:
    if _Out.as_json:
        print(json.dumps(reply, ensure_ascii=False, default=str))
    else:
        lines = text(reply["data"]) if text and reply["data"] else []
        print("\n".join([reply["state"].replace("_", " ").capitalize() + ("." if not lines else ":"), *(f"  {x}" for x in lines)]))
        for b in reply["blocked_by"]:
            print(f"  ! {b['why'][:1].upper()}{b['why'][1:].rstrip('.')}.\n    {b['fix']}")
        if reply["next"]:
            print("Next: " + "\n      ".join(reply["next"]))
    raise Done(0 if reply["ok"] else CODES.get(reply["state"], 3))


def _clip(c: dict[str, Any]) -> list[str]:
    head = f"{c['clip_id']}  {c['state'].replace('_', ' ')}" + (f"  {c['seconds']:.0f} s" if c.get("seconds") else "") + (f"  {c['title']}" if c.get("title") else "")
    return [head, *([f"  watch: {c['watch']}"] if c.get("watch") else []), *([f"  verdict: {c['verdict']}, {'; '.join(c.get('reasons', []))}"] if c.get("verdict") else [])]


def _job(j: dict[str, Any]) -> str:
    where = f", {j['stage']} {j['percent'] if j.get('percent') is not None else '?'}%" if j.get("stage") else ""
    return f"{j['kind']:8} {j['state']}{where}" + (f"  {j['clip_id']}" if j.get("clip_id") else "") + (f"  ({j['why']})" if j.get("why") else "")


def _status(d: dict[str, Any]) -> list[str]:
    if "worker" in d:
        w = d["worker"]
        out = ["worker: " + ("not running" if not w["running"] else f"waiting, {w['waiting']}" if w.get("waiting") else "running")]
        out += [f"  {x['kind']}: {x['stage'] or 'starting'} {x['percent'] if x['percent'] is not None else ''}% ({x['seconds']} s)" for x in w.get("doing", [])]
        out += [f"clips: {', '.join(f'{n} {s.replace(chr(95), chr(32))}' for s, n in d['clips'].items()) or 'none yet'}"]
        out += [f"alarm: {a['why']}" for a in d["alarms"]] + [f"failed: {x['kind']} {x['job_id']}: {x['why']}" for x in d["failed"]]
        return out + [f"quarantined: {Path(q['file']).name}: {q['why']}" for q in d["quarantined"]] + [f"soon: {x}" for x in d["look_soon"]]
    if "clip_id" in d:
        return [*_clip(d), *(f"  {_job(j)}" for j in d.get("jobs", []))]
    out = [d["title"]] if d.get("title") else []
    out += [_job(j) for j in (d.get("runs") or [d["job"]] if d.get("job") else [])] + [_job(j) for j in d.get("steps", [])]
    return out + ([d["why"]] if d.get("why") else []) + [x for c in d.get("clips", []) for x in _clip(c)]


def _flat(d: Any, indent: str = "") -> list[str]:
    if isinstance(d, dict):
        out = []
        for k, v in d.items():
            name = str(k).replace("_", " ")
            out += [f"{indent}{name}:", *_flat(v, indent + "  ")] if isinstance(v, (dict, list)) and v else [f"{indent}{name}: {'none' if v in (None, [], {}) else v}"]
        return out
    if isinstance(d, list):
        return [x for v in d for x in (_flat(v, indent) if isinstance(v, (dict, list)) else [f"{indent}- {v}"])]
    return [f"{indent}{d}"]


# -------------------------------------------------------------- helpers
def factory() -> Any:
    from clipfactory.service import Factory
    return Factory(Config.load(_Out.config))


def _at_terminal() -> bool:
    return sys.stdin.isatty() and sys.stderr.isatty()


def _passphrase(ask: str = "Passphrase: ") -> str | None:
    """Typed at a terminal or not at all: there is no option and no variable for it, so it cannot end up in a log."""
    return getpass.getpass(ask, stream=sys.stderr) if _at_terminal() else None


def _utc(t: datetime | None) -> datetime | None:
    return t.replace(tzinfo=UTC) if t is not None and t.tzinfo is None else t


# -------------------------------------------------------------- the six verbs
@cli.command()
def add(file: Path, creator: Annotated[str, typer.Option(help="who owns the footage")], grant: Annotated[str, typer.Option(help="the permission that covers it")],
        campaign: str | None = None, title: str | None = None, niche: Annotated[str | None, typer.Option(help="podcast, education, gaming, ...")] = None,
        url: str | None = None, paid: Annotated[bool, typer.Option("--paid", help="someone pays for these clips; needs --campaign")] = False) -> None:
    """Bring in a video. It is copied, checked and tied to a permission."""
    with factory() as f:
        emit(f.add(file, creator_id=creator, grant_id=grant, campaign_id=campaign, title=title, niche=niche, url=url, paid=paid), _flat)


@cli.command()
def run(use_id: str, clips: int = 3, style: str = "auto", profile: str = "shorts",
        selector: Annotated[str, typer.Option(help="auto, deterministic, single_llm, hybrid or windows")] = "auto",
        wait: Annotated[bool, typer.Option("--wait", help="stay until it is finished (for people)")] = False, timeout: Annotated[int, typer.Option(help="minutes to wait")] = 120) -> None:
    """Make clips from a video that was added. Answers at once with a job id."""
    with factory() as f:
        reply = f.run(use_id, clips=clips, style=style, profile=profile, selector=selector)
        if not (wait and reply["ok"]):
            emit(reply, _flat)
        if reply["blocked_by"]:
            emit(reply | {"ok": False, "state": "stopped"}, _flat)
        job, end, last = reply["data"]["job_id"], time.monotonic() + timeout * 60, ""
        while True:
            now = f.status(job)
            if now["state"] not in ("queued", "running"):
                emit(now, _status)
            if time.monotonic() > end:
                emit(now | {"ok": False, "state": "timeout"}, _status)
            line = "; ".join(_job(j) for j in [now["data"]["job"], *now["data"]["steps"]] if j["state"] == "running")
            if line and line != last and not _Out.as_json:
                print(f"  {line}", file=sys.stderr)
            last = line
            time.sleep(1.0)


@cli.command()
def status(id: Annotated[str | None, typer.Argument(help="a video, job or clip; leave out for everything")] = None) -> None:
    """What is going on, what is blocked and why."""
    with factory() as f:
        emit(f.status(id), _status)


@cli.command()
def review(clip_id: Annotated[str | None, typer.Argument()] = None) -> None:
    """Clips that wait for a decision, or one clip with its quality report."""
    with factory() as f:
        reply = f.review(clip_id)
        emit(reply, (lambda d: _flat(d)) if clip_id else (lambda d: [x for c in d["to_decide"] + d["held_by_quality_check"] for x in _clip(c)]))


@cli.command()
def retry(id: str) -> None:
    """Try failed work again, or make better what was made with something missing."""
    with factory() as f:
        emit(f.retry(id), _flat)


@cli.command()
def doctor() -> None:
    """What is missing or unhealthy, each with one fix."""
    with factory() as f:
        emit(f.doctor(), lambda d: [f"{ {'good': 'ok  ', 'note': 'note', 'bad': 'BAD '}[c['status']]} {c['what']}: {c['why']}" + (f"\n         {c['fix']}" if c.get("fix") else "") for c in d["checks"]])


# -------------------------------------------------------------- for people and services
@cli.command(rich_help_panel=MORE)
def decide(clip_id: str, outcome: Annotated[str, typer.Argument(help="approve, reject or revoke")], reason: Annotated[list[str] | None, typer.Option(help="may be given more than once")] = None,
           note: str | None = None, render: Annotated[str | None, typer.Option(help="the render_sha256 you watched")] = None) -> None:
    """Approve or reject a clip. Only a person at a terminal can; it asks for the passphrase."""
    with factory() as f:
        seen = f.review(clip_id)
        if seen["ok"] and _at_terminal():
            print("\n".join(_clip(seen["data"])), file=sys.stderr)
        sha = render or seen["data"].get("render_sha256")  # what was shown is what is approved, even if a new render lands meanwhile
        emit(f.decide(clip_id, outcome, reasons=reason or [], note=note, credential=_passphrase() if seen["ok"] else None, render_sha256=sha), _flat)


@cli.command(rich_help_panel=MORE)
def revise(clip_id: str, style: str | None = None, profile: str | None = None, start: float | None = None, end: float | None = None, hook: str | None = None, title: str | None = None,
           word: Annotated[list[str] | None, typer.Option(help="a caption correction, heard=right")] = None, seed: int | None = None,
           side: Annotated[str | None, typer.Option(help="which side of a wide picture, or which of two people: left or right")] = None,
           tweak: Annotated[list[str] | None, typer.Option(help="a small correction, name=value: caption_shift_ms, caption_bed, caption_y, calm, loose, quality")] = None,
           reason: Annotated[list[str] | None, typer.Option(help="why; may be given more than once")] = None, note: str | None = None,
           sign: Annotated[bool, typer.Option("--sign", help="put it on record as your answer; asks for the passphrase")] = False) -> None:
    """Edit the same moment again with something changed."""
    changes: dict[str, Any] = {k: v for k, v in {"style": style, "profile": profile, "start": start, "end": end, "hook": hook, "title": title, "seed": seed}.items() if v is not None}
    if word:
        changes["words"] = dict(w.split("=", 1) for w in word if "=" in w)
    if side:
        changes["crop_side"] = None if side == "auto" else side
    if tweak:
        changes["tweaks"] = {k: v == "yes" if v in ("yes", "no") else v for k, v in (x.split("=", 1) for x in tweak if "=" in x)}
    with factory() as f:
        emit(f.revise(clip_id, changes, credential=_passphrase() if sign else None, reasons=reason or [], note=note), _flat)


@cli.command(rich_help_panel=MORE)
def export(clip_id: str, platform: Annotated[str | None, typer.Argument()] = None) -> None:
    """Write the folder to post an approved clip from by hand."""
    with factory() as f:
        emit(f.export(clip_id, platform), _flat)


@cli.command(rich_help_panel=MORE)
def posted(clip_id: str, platform: str, link: Annotated[str, typer.Argument(help="the https link of the post")], account: str = "",
           at: Annotated[datetime | None, typer.Option(help="when, in UTC; left out, now")] = None, privacy: Annotated[str | None, typer.Option(help="private, unlisted or public")] = None) -> None:
    """Say that you posted a clip by hand, and where. Asks for the passphrase."""
    with factory() as f:
        emit(f.posted(clip_id, platform, link, credential=_passphrase(), account=account, posted_at=_utc(at), privacy=privacy), _flat)


@cli.command("approve-text", rich_help_panel=MORE)
def approve_text(clip_id: str, platform: str) -> None:
    """Approve post text that was written or changed after you approved the clip. Asks for the passphrase."""
    with factory() as f:
        seen = f.review(clip_id)
        mine = next((p for p in seen["data"].get("packages", []) if p["platform"] == platform), None)
        if mine and _at_terminal():
            print(f"{mine['title']}\n\n{mine['description']}\n", file=sys.stderr)
        emit(f.approve_text(clip_id, platform, credential=_passphrase() if mine else None, text_hash=mine["text_hash"] if mine else None), _flat)


@cli.command("import-metrics", rich_help_panel=MORE)
def import_metrics(file: Path, format: Annotated[Path, typer.Option(help="a JSON file that says which column holds what")],  # noqa: A002
                   at: Annotated[datetime | None, typer.Option(help="when the numbers were read, in UTC, if the file does not say")] = None) -> None:
    """Views and likes from a CSV export."""
    with factory() as f:
        emit(f.import_metrics(file, format, captured_at=_utc(at)), _flat)


@cli.command(rich_help_panel=MORE)
def prefer(winner: str, loser: str, reason: Annotated[list[str] | None, typer.Option()] = None,
           blind: Annotated[bool, typer.Option("--blind", help="you could not tell which method made which")] = False) -> None:
    """Say that one clip is better than another. Asks for the passphrase."""
    with factory() as f:
        emit(f.prefer(winner, loser, credential=_passphrase(), reasons=reason or [], blind=blind), _flat)


@cli.command(rich_help_panel=MORE)
def pause(kind: str = typer.Argument("all", help="all, ingest, sources, clips, packages")) -> None:
    """Start no new jobs. A running one finishes."""
    with factory() as f:
        emit(f.pause(kind), _flat)


@cli.command(rich_help_panel=MORE)
def resume(kind: str = typer.Argument("all")) -> None:
    """Go on after a pause."""
    with factory() as f:
        emit(f.resume(kind), _flat)


@cli.command(rich_help_panel=MORE)
def cancel(id: str) -> None:
    """Stop queued or running work of a job, clip or video."""
    with factory() as f:
        emit(f.cancel(id), _flat)


@cli.command(rich_help_panel=MORE)
def report(kind: Annotated[str, typer.Argument(help="quality, costs, throughput, rights, money, models or learning")]) -> None:
    """One report."""
    with factory() as f:
        emit(f.report(kind), _flat)


@cli.command(rich_help_panel=MORE)
def opportunities() -> None:
    """Campaigns and videos, best first, with what blocks them."""
    with factory() as f:
        emit(f.opportunities(), _flat)


@cli.command(rich_help_panel=MORE)
def worker(until_idle: Annotated[bool, typer.Option("--until-idle", help="stop when nothing is left to do")] = False,
           background: Annotated[bool, typer.Option("--background", help="start it and come back; it goes on when the terminal closes")] = False) -> None:
    """Do the work. Runs until it is told to stop (SIGTERM or Ctrl-C)."""
    from clipfactory.orchestrator.worker import AlreadyRunning, Worker
    from clipfactory.service import answer, refuse
    if background:
        from clipfactory.orchestrator.background import start
        ok, how = start(Config.load(_Out.config), _Out.config)
        emit(answer(True, "running", {"worker": how}) if ok else refuse("worker", how, "See: clipfactory doctor", state="failed"), _flat)
    try:
        Worker(Config.load(_Out.config)).run(until_idle=until_idle)
    except AlreadyRunning as e:
        emit(refuse("worker", str(e), "Use that one, or stop it first.", state="busy"))
    emit(answer(True, "stopped"))


@cli.command(rich_help_panel=MORE)
def serve(port: Annotated[int | None, typer.Option(min=0, max=65535, help="left out: the one in the config, 8710")] = None) -> None:
    """Open the dashboard: prints its address and runs until it is told to stop (SIGTERM or Ctrl-C)."""
    from clipfactory.service import answer, refuse
    try:
        from clipfactory.api.__main__ import CannotListen
        from clipfactory.api.__main__ import serve as go
    except ModuleNotFoundError as e:
        emit(refuse("dashboard", f"a part of the dashboard is not installed ({e.name})", "Install it: pip install 'clipfactory[api]'", state="bad_config"))
    cfg = Config.load(_Out.config)

    def ready(address: str) -> None:
        steps = [] if (cfg.approval.credential_file or cfg.paths.data_dir / "operator" / "approval.json").exists() else ["clipfactory operator set-passphrase --name YOUR_NAME"]
        if _Out.as_json:
            print(json.dumps(answer(True, "serving", {"address": address}, next=steps)), flush=True)
        else:
            print(f"Dashboard: {address}\nStop it with Ctrl-C." + ("\nNobody can sign in yet. In another terminal: " + steps[0] if steps else ""), flush=True)

    try:
        go(cfg, port, ready=ready)
    except CannotListen as e:
        emit(refuse("port", str(e), "Stop the other program, or choose another port: clipfactory serve --port 8711", state="busy"))


@cli.command(rich_help_panel=MORE)
def demo(video: Annotated[Path | None, typer.Option(help="your own video; left out, one is drawn")] = None, out: Path = Path("build/demo"), clips: int = 3) -> None:
    """Make clips from one self-made video with no network, GPU or language model."""
    from clipfactory.orchestrator.demo import demo as go
    emit(go(out, video=video, clips=clips, say=lambda s: print(s, file=sys.stderr)), _flat)


def _made(d: dict[str, Any]) -> list[str]:
    if "clips" not in d:
        return [d["why"]] if d.get("why") else []
    return [x for c in d["clips"] for x in (f"{c['title']}  ({c['seconds']:.0f} s, {c['verdict']}, {c['score']:.0f} points)", f"  watch: {c['watch']}")] + [
        f"{d['minutes']} minutes, encoded with {', '.join(d['encoder'])}", d["note"]]


@cli.command(rich_help_panel=MORE)
def quickstart(again: Annotated[bool, typer.Option("--again", help="throw the last ones away and make them once more")] = False,
               wait: Annotated[bool, typer.Option("--wait", help="stay until it is finished; at a terminal that is what happens anyway")] = False) -> None:
    """Make three clips from the sample video that comes with the factory. Needs no model, no permission and no passphrase."""
    from clipfactory.orchestrator import quickstart as q
    cfg = Config.load(_Out.config)
    if wait or _at_terminal():
        t0 = time.monotonic()
        emit(q.quickstart(cfg, again=again, say=lambda s: print(f"  {int(time.monotonic() - t0) // 60:3d}:{int(time.monotonic() - t0) % 60:02d}  {s}", file=sys.stderr, flush=True)), _made)
    emit(q.ask(cfg, config_file=_Out.config, again=again), _made)


@config.command("check")
def check() -> None:
    """Read the config, the tasks and the rule files, and say what is wrong."""
    from clipfactory.editing.styles import root
    from clipfactory.providers import load_tasks
    from clipfactory.rights.lint import lint_path
    from clipfactory.service import answer, blocker
    cfg = Config.load(_Out.config)
    issues = lint_path(root() / "config" / "rules")
    bad = [blocker(i.where, i.message, "Correct the rule file.") for i in issues if i.level == "error"]
    if cfg.llm.models:
        load_tasks(cfg.llm.tasks_file or "config/tasks.yaml")
    data = {"config": _Out.config or "built-in defaults or CLIPFACTORY_CONFIG", "data_dir": str(cfg.paths.data_dir.resolve()), "mode": cfg.pipeline.mode, "models": list(cfg.llm.models),
            "publishing": cfg.publishing.enabled, "rule_warnings": sum(i.level == "warning" for i in issues)}
    emit(answer(not bad, "good" if not bad else "bad_config", data, bad), _flat)


# -------------------------------------------------------------- the operator
@operator.command("set-passphrase")
def set_passphrase(name: Annotated[str, typer.Option(help="your name, as it goes on record")]) -> None:
    """Set the passphrase that approves clips and permissions. Only at a terminal."""
    from clipfactory.orchestrator.approval import NotAuthorised
    from clipfactory.service import answer, refuse
    if not _at_terminal():
        emit(refuse("terminal", "a passphrase can only be typed at a terminal", "Run this yourself in a terminal.", state="needs_person"))
    with factory() as f:
        try:
            old = _passphrase("Present passphrase: ") if f.authority.is_set else None
            new = _passphrase("New passphrase: ") or ""
            if new != _passphrase("Again: "):
                emit(refuse("passphrase", "the two were not the same", "Try again.", state="usage"))
            path = f.authority.set_passphrase(name, new, old)
        except NotAuthorised as e:
            emit(refuse("passphrase", e.why, e.fix, state="needs_person"))
        emit(answer(True, "set", {"file": str(path), "note": f.authority.weaknesses()}, next=["clipfactory doctor"]), _flat)


@operator.command()
def setup() -> None:
    """Everything a person does once: passphrase, permissions, model server, worker. Can be stopped and run again."""
    from clipfactory.orchestrator.approval import NotAuthorised
    from clipfactory.orchestrator.setup import Person, Setup
    from clipfactory.service import answer, refuse
    if not _at_terminal():
        emit(refuse("terminal", "the set-up asks a person, and there is no terminal here", "Run this yourself in a terminal.", state="needs_person"))
    file = _Out.config or os.environ.get("CLIPFACTORY_CONFIG")
    env = os.environ.get("CLIPFACTORY_ENV_FILE")

    def say(text: str) -> None:
        print(text, file=sys.stderr)

    def ask(question: str) -> str:
        print(question, end="", file=sys.stderr, flush=True)
        return input()

    try:
        with factory() as f:
            out = Setup(f, Person(say, ask, lambda q: getpass.getpass(q, stream=sys.stderr)), config_file=Path(file).expanduser().resolve() if file else None, env_file=Path(env) if env else None).run()
            bad = [c for c in f.doctor()["data"]["checks"] if c["status"] == "bad"]
    except NotAuthorised as e:
        emit(refuse("passphrase", e.why, e.fix, state="needs_person"))
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. What was finished is kept. Go on with: clipfactory operator setup", file=sys.stderr)
        raise Done(130) from None
    for c in bad:
        say(f"\nStill in the way: {c['what']}: {c['why']}\n  {c['fix']}")
    say(f"\nTell Hermes this:\n\n  {out['tell_hermes']}\n\nOr go on by hand: clipfactory add YOUR_VIDEO.mp4 --creator self --grant own-footage\n")
    emit(answer(not bad, "ready" if not bad else "unhealthy", out), lambda d: [])


@operator.command("import")
def import_(file: Path) -> None:
    """Record creators with their permissions, or campaigns, from a JSON file."""
    with factory() as f:
        emit(f.import_records(file), _flat)


@operator.command()
def confirm(grants: list[str], note: Annotated[str, typer.Option(help="what you read")]) -> None:
    """Say that you read the proof of these permissions today. Asks for the passphrase."""
    with factory() as f:
        emit(f.confirm_grants(grants, credential=_passphrase(), note=note), _flat)


@operator.command()
def accept(rule: str, subject: Annotated[str, typer.Argument(help="a permission, campaign, video, moment or clip id")], reason: Annotated[str, typer.Option()]) -> None:
    """Accept something a rule wants a person to look at. Asks for the passphrase."""
    with factory() as f:
        emit(f.accept_exception(rule, subject, credential=_passphrase(), reason=reason), _flat)


@operator.command("accept-terms")
def accept_terms(campaign: str) -> None:
    """Say that you accepted a campaign's terms. Asks for the passphrase."""
    with factory() as f:
        emit(f.accept_terms(campaign, credential=_passphrase()), _flat)


@operator.command()
def received(amount: Annotated[str, typer.Argument(help="US dollars, such as 12.50")], evidence: Annotated[str, typer.Option(help="payout id or statement line")],
             source: Annotated[str, typer.Option(help="who paid")], clip: str | None = None, campaign: str | None = None,
             on: Annotated[datetime | None, typer.Option(help="when, in UTC")] = None, note: str | None = None) -> None:
    """Record money that arrived. Asks for the passphrase."""
    with factory() as f:
        emit(f.received(amount, evidence=evidence, source=source, credential=_passphrase(), clip_id=clip, campaign_id=campaign, on=_utc(on), note=note), _flat)


@operator.command()
def reconcile(statement: Path, format: Annotated[Path, typer.Option(help="a JSON file that says which column holds what")],  # noqa: A002
              record: Annotated[bool, typer.Option("--record", help="put the exact matches in the ledger; asks for the passphrase")] = False) -> None:
    """Compare a payout statement with what is on file."""
    with factory() as f:
        emit(f.reconcile(statement, format, credential=_passphrase() if record else None, record=record), lambda d: d["report"].splitlines())


# -------------------------------------------------------------- entry
def main(argv: list[str] | None = None) -> int:
    usage: Any = getattr(typer, "TyperException", None)   # typer before 0.2x left this to click
    if usage is None:
        from click import ClickException as usage

    from clipfactory.core.secretscan import redact
    from clipfactory.service import refuse
    args = list(sys.argv[1:] if argv is None else argv)
    _Out.as_json, _Out.config = not sys.stdout.isatty(), None
    for flag, value in (("--json", True), ("--text", False)):
        while flag in args:
            args.remove(flag)
            _Out.as_json = value
    if "--config" in args and args.index("--config") + 1 < len(args):
        i = args.index("--config")
        _Out.config = args[i + 1]
        del args[i:i + 2]
    try:
        try:
            cli(args, standalone_mode=False, prog_name="clipfactory")
        except usage as e:
            if type(e).__name__ == "NoArgsIsHelpError":
                print(e)
                return 2
            emit(refuse("command", getattr(e, "format_message", e.__str__)(), "See: clipfactory --help", state="usage"))
        except ConfigError as e:
            emit(refuse("config", str(e), "Correct the config file, then run: clipfactory config check", state="bad_config"))
        except typer.Exit as e:
            return e.exit_code
        except (Done, KeyboardInterrupt):
            raise
        except Exception as e:  # noqa: BLE001 - an agent gets an answer it can read; the details go to stderr
            import traceback
            print(redact(traceback.format_exc()), file=sys.stderr)
            emit({"ok": False, "state": "error", "data": {}, "next": ["clipfactory doctor"],
                  "blocked_by": [{"what": "factory", "why": redact(f"{type(e).__name__}: {e}")[:500], "fix": "This is a bug. The details are on stderr.", "who": "factory"}]})
    except Done as e:
        return e.code
    except KeyboardInterrupt:
        return 130
    return 0


def app() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    app()

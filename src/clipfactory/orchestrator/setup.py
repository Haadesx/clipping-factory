"""``clipfactory operator setup``: everything a person has to do once, in one go at a terminal.

Each step is finished before the next one starts, and is skipped when it was done before, so it can be stopped with Ctrl-C
at any question and started again. Nothing here is available to an agent: the passphrase is typed at a terminal or not at all.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from clipfactory.core import host
from clipfactory.core.config import Config, ConfigError, OpenAICompatProvider
from clipfactory.core.models import Creator, PermissionClass, RightsGrant
from clipfactory.rights import Actor

from . import background, sample
from .approval import MIN_LENGTH, NotAuthorised

SELF, OWN = "self", "own-footage"
_URL = re.compile(r"https?://(\[[0-9a-fA-F:.]+\]|[\w.-]+)(:\d{1,5})?(/[\w./~-]*)?")
_ID = re.compile(r"[\w./:@+-]+")


@dataclass
class Person:
    """How we talk to whoever sits there. Tests put scripted answers in."""
    say: Callable[[str], None]
    ask: Callable[[str], str]
    secret: Callable[[str], str]

    def yes(self, question: str, default: bool) -> bool:
        while True:
            a = self.ask(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
            if a in ("", "y", "yes", "n", "no"):
                return default if not a else a[0] == "y"
            self.say("Please answer y or n.")


class Setup:
    def __init__(self, factory: Any, person: Person, *, config_file: Path | None, env_file: Path | None) -> None:
        self.f, self.p, self.config_file, self.env_file = factory, person, config_file, env_file
        self.registry, self.authority = factory.gate.registry, factory.authority
        self._words: str | None = None
        self.env_changed = False

    def run(self) -> dict[str, Any]:
        self.p.say("This takes about two minutes. Stop at any question with Ctrl-C and run it again later; what is done stays done.")
        self.passphrase()
        own, bundled = self.own_footage(), self.sample()
        server = self.model_server()
        worker, how = self.worker()
        return {"own_footage": own, "sample": bundled, "model_server": server, "worker": worker, "worker_note": how, "tell_hermes": self.line(own)}

    # -------------------------------------------------------------- 1. who decides
    def passphrase(self) -> None:
        self.p.say("\n1. Your passphrase. It approves clips and permissions. Never give it to an agent or type it into a chat.")
        if self.authority.is_set:
            self.p.say("   It is set already.")
            return
        name = ""
        while not name:
            name = self.p.ask("   Your name, as it goes on record: ").strip()
        while True:
            new = self.p.secret(f"   New passphrase, {MIN_LENGTH} characters or more, a short sentence is good: ")
            if len(new) < MIN_LENGTH:
                self.p.say(f"   That was shorter than {MIN_LENGTH} characters.")
            elif new != self.p.secret("   The same again: "):
                self.p.say("   The two were not the same.")
            else:
                break
        self.authority.set_passphrase(name, new)
        self._words = new
        self.p.say("   Set.")

    def _credential(self) -> str:
        """Asked for once, and only when a step needs it."""
        while self._words is None:
            words = self.p.secret("   Your passphrase: ")
            try:
                self.authority.check(words)
                self._words = words
            except NotAuthorised as e:
                self.p.say(f"   {e.why[:1].upper()}{e.why[1:]}. {e.fix}")
                if "wrong" not in e.why:                 # a waiting time or a broken file; asking on does not help
                    raise
        return self._words

    # -------------------------------------------------------------- 2. what may be cut
    def own_footage(self) -> bool:
        self.p.say("\n2. Your own videos.")
        grant = self.registry.repo.get_grant(OWN)
        if grant is not None and grant.human_confirmed:
            self.p.say(f"   On file and confirmed: --creator {grant.creator_id} --grant {OWN}")
            return True
        if grant is not None and grant.permission is not PermissionClass.OWNED:
            self.p.say(f"   There is a permission called {OWN}, but it says {grant.permission.value}. It stays as it is; see docs/OPERATIONS.md.")
            return False
        self.p.say("   With your yes the factory may cut every video that is added as yours. Say yes only if you make videos yourself\n"
                   "   and will add only those: nobody else's footage, music or show in them, and guests who agreed.")
        if not self.p.yes("   Record 'my own footage'?", True):
            self.p.say("   Left out. You can come back to it.")
            return False
        if grant is None:
            me = Actor(name="setup", kind="system")
            if self.registry.repo.get_creator(SELF) is None:
                self.registry.add_creator(Creator(id=SELF, name="Our own videos"), me)
            self.registry.add_grant(RightsGrant(id=OWN, creator_id=SELF, permission=PermissionClass.OWNED, third_party_content="none"), me)
        self.f.desk.confirm([OWN], credential=self._credential(), note="Said in the set-up: only videos I made, with nobody else's content in them.")
        self.p.say(f"   Confirmed: --creator {SELF} --grant {OWN}")
        return True

    def sample(self) -> bool:
        self.p.say("\n3. The sample video that comes with the factory. We made it; its permission covers that one file.")
        grant = self.registry.repo.get_grant(sample.GRANT.id)
        if grant is not None and not sample.intact(self.registry):
            self.p.say(f"   The permission {sample.GRANT.id} on file is not the one that comes with the factory. It stays as it is.")
            return False
        if grant is not None and grant.human_confirmed:
            self.p.say("   On file and confirmed.")
            return True
        if not self.p.yes("   Allow the sample too, to practise with?", True):
            return False
        sample.register(self.registry)
        self.f.desk.confirm([sample.GRANT.id], credential=self._credential(), note=sample.NOTE)
        self.p.say(f"   Confirmed: --creator {sample.CREATOR.id} --grant {sample.GRANT.id}")
        return True

    # -------------------------------------------------------------- 4. a language model, if there is one
    def _provider(self) -> tuple[str, OpenAICompatProvider] | None:
        found = [(n, p) for n, p in self.f.cfg.llm.providers.items() if isinstance(p, OpenAICompatProvider) and p.base_url_env]
        return found[0] if found else None

    def model_server(self) -> str:
        self.p.say("\n4. A language model picks better moments. It is optional. Any server with an OpenAI-style address works, here or on another machine.")
        slot = self._provider()
        if slot is None:
            self.p.say("   Your config has no place for one (a provider with base_url_env). See docs/MODEL_PROVIDERS.md.")
            return "no place in the config"
        name, provider = slot
        url_var, key_var = str(provider.base_url_env), provider.api_key_env
        known = os.environ.get(url_var, "") or _read_env(self.env_file).get(url_var, "")
        while True:
            typed = self.p.ask(f"   Address, such as http://192.0.2.10:8000/v1 [{'keep the one there is' if known else 'none'}]: ").strip().rstrip("/")
            url = typed or known
            if not url:
                self.p.say("   None. The built-in rules choose the moments.")
                return "none"
            if _URL.fullmatch(url):
                break
            self.p.say("   That is not an address of this kind. No user names or keys in it, please.")
        if not re.search(r"://[^/]+/", url):
            url += "/v1"
        key = os.environ.get(key_var or "", "") or _read_env(self.env_file).get(key_var or "", "")
        if key_var and typed:
            key = self.p.secret("   Its key, if it wants one (not shown, may be empty): ").strip()
            if key and not re.fullmatch(r"[\x21-\x26\x28-\x7e]+", key):
                self.p.say("   That key has a space or a quote in it and was not kept.")
                key = ""
        ids, why = _models(url, key, provider.trust_env)
        if ids is None:
            self.p.say(f"   It does not answer: {why}")
            if host.MAC:
                self.p.say("   On a Mac also look at System Settings, Privacy & Security, Local Network.")
            if not typed or not self.p.yes("   Keep the address anyway?", False):
                return "does not answer"
        else:
            self.p.say(f"   It answers. Models it has: {len(ids)}. None was loaded for this test.")
        if typed:
            # A local server without a key still gets a word: a named variable that is empty counts as a mistake elsewhere.
            values = {url_var: url} | ({key_var: key or "none"} if key_var else {})
            if self.env_file is None:
                self.p.say(f"   There is no settings file here. Set {' and '.join(values)} yourself before you start the worker.")
                return "not stored"
            try:
                _write_env(self.env_file, values)
            except PermissionError:
                self.p.say(f"   This account may not write {self.env_file}. Put {' and '.join(values)} there yourself.")
                return "not stored"
            os.environ.update(values)
            self.env_changed = True
            self.p.say(f"   Kept in {self.env_file}, readable for you only.")
        if ids is not None:
            self._match(name, ids)
        return "answers" if ids is not None else "does not answer"

    def _match(self, provider: str, ids: list[str]) -> None:
        mine = {alias: m.model for alias, m in self.f.cfg.llm.models.items() if m.provider == provider}
        if good := [a for a, m in mine.items() if m in ids]:
            self.p.say(f"   Set up in your config and there: {', '.join(good)}")
            return
        ids = [i for i in ids if _ID.fullmatch(i)][:30]
        if not mine or not ids:
            return
        alias, old = next(iter(mine.items()))
        self.p.say("   None of the models in your config is on that server. It has:\n" + "\n".join(f"     {n}. {i}" for n, i in enumerate(ids, 1)))
        pick = self.p.ask(f"   Which one shall the factory use as {alias}? A number, or empty to leave it: ").strip()
        if not pick.isdigit() or not 1 <= int(pick) <= len(ids):
            self.p.say(f"   Left. The line to change is 'model:' under llm, models, {alias} in {self.config_file}.")
            return
        if self.config_file and _set_model(self.config_file, alias, old, ids[int(pick) - 1]):
            self.env_changed = True
            self.p.say(f"   Written to {self.config_file}. Check 'context' and 'max_output' there too; the copy from before is beside it.")
        else:
            self.p.say(f"   I could not find that one line safely. Please change it yourself: llm, models, {alias}, model: {ids[int(pick) - 1]}")

    # -------------------------------------------------------------- 5. go
    def worker(self) -> tuple[bool, str]:
        self.p.say("\n5. The worker, which does the work.")
        ok, how = background.start(self.f.cfg, str(self.config_file) if self.config_file else None, again=self.env_changed)
        self.p.say(f"   {how[:1].upper()}{how[1:]}.")
        if ok and background.script() and background.service("manager")[1] != "none" and self.p.yes("   Start it at every login too?", False):
            done, said = background.service("enable")
            self.p.say("   It will." if done else f"   That did not work: {said}")
        return ok, how

    def line(self, own: bool) -> str:
        at = background.script()
        command = str(at.with_name("agent-verbs")) if at else "clipfactory"
        what = f"My own videos go in with --creator {SELF} --grant {OWN}." if own else "Ask me for the creator and the grant of each video."
        return f"Load the skill clipping-factory. The factory's command is {command} and it is set up. {what} Run doctor, tell me what is not good, and then ask me for a video."


# ------------------------------------------------------------------ small tools
def _models(url: str, key: str, trust_env: bool) -> tuple[list[str] | None, str]:
    """Ids the server lists. Asking for the list loads nothing."""
    import httpx
    try:
        r = httpx.Client(trust_env=trust_env, timeout=10).get(f"{url}/models", headers={"Authorization": f"Bearer {key}"} if key else {})
        if r.status_code in (401, 403):
            return None, "it wants another key"
        r.raise_for_status()
        return [str(m["id"]) for m in r.json()["data"]], ""
    except httpx.HTTPStatusError as e:
        return None, f"it answered with code {e.response.status_code}"
    except (httpx.HTTPError, OSError) as e:
        return None, f"{type(e).__name__}. Is the server on, and can this machine reach it?"
    except (ValueError, KeyError, TypeError):
        return None, "something answers, but it has no list of models in the usual form"


def _read_env(file: Path | None) -> dict[str, str]:
    try:
        lines = file.read_text(encoding="utf-8").splitlines() if file else []
    except OSError:
        return {}
    return {m[1]: m[2].strip("'\"") for x in lines if (m := re.fullmatch(r"\s*([A-Za-z_]\w*)=(.*?)\s*", x))}


def _replace(file: Path, text: str, mode: int) -> None:
    fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=f".{file.name}.")    # made with mode 600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            host.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, file)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _write_env(file: Path, values: dict[str, str]) -> None:
    """The other lines stay. A shell reads this file, so each value stands in single quotes and can hold none."""
    if any("'" in v or "\n" in v for v in values.values()):
        raise ValueError("a value for the settings file cannot hold a quote")
    old = file.read_text(encoding="utf-8").splitlines() if file.is_file() else []
    kept = [x for x in old if not any(re.match(rf"\s*#?\s*{re.escape(k)}=", x) for k in values)]
    file.parent.mkdir(parents=True, exist_ok=True)
    _replace(file, "\n".join([*kept, *(f"{k}='{v}'" for k, v in values.items())]) + "\n", 0o600)


def _set_model(file: Path, alias: str, old: str, new: str) -> bool:
    """Change one value in the person's config and nothing else, and put the file back when it no longer reads."""
    text = file.read_text(encoding="utf-8")
    changed, n = re.subn(rf"(^ *{re.escape(alias)}: *\n(?:^ +(?!model:).*\n)*?^ +model: *){re.escape(old)}(?= *(?:#.*)?$)", lambda m: m[1] + json.dumps(new), text, flags=re.M)
    if n != 1:
        return False
    mode = file.stat().st_mode & 0o777
    _replace(file.with_name(f"{file.name}.before-setup"), text, mode)
    _replace(file, changed, mode)
    try:
        if Config.load(file).llm.models[alias].model == new:
            return True
    except (ConfigError, KeyError):
        pass
    _replace(file, text, mode)
    return False

"""A command-line program that reads a prompt on stdin and prints the answer.

For the operator's own, officially installed CLI (Command Code, OpenCode and the like), signed in by the operator.
We start the program and read its output. We never open, copy or reuse its stored login, and never call the
service behind it ourselves.

The program runs without a shell, in an empty temporary directory, with a short list of environment variables. The
prompt goes to stdin, so it does not appear in the process list.
"""
from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import tempfile
from collections.abc import Mapping

from ..core.config import CommandProvider
from ..core.secretscan import redact
from .base import ChatRequest, ChatResult, ProviderError

_ENV = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
        "XDG_STATE_HOME", "XDG_RUNTIME_DIR", "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY",
        "https_proxy", "http_proxy", "no_proxy")


class Command:
    def __init__(self, name: str, cfg: CommandProvider, env: Mapping[str, str] | None = None) -> None:
        self.name, self.cfg = name, cfg
        self.env = os.environ if env is None else env

    def close(self) -> None:
        pass

    def chat(self, request: ChatRequest) -> ChatResult:
        if request.images:
            raise ProviderError("bad_request", "this provider cannot see images")
        argv = [a.replace("{model}", request.model) for a in self.cfg.argv]
        env = {k: self.env[k] for k in (*_ENV, *self.cfg.env_pass) if k in self.env}
        with tempfile.TemporaryDirectory(prefix="clipfactory-llm-") as cwd:
            try:
                proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, env=env,
                                        start_new_session=True)
            except OSError as e:
                raise ProviderError("misconfigured", f"cannot start '{argv[0]}': {e.strerror}") from None
            try:
                out, err = proc.communicate(flatten(request.messages).encode(), timeout=request.timeout_s)
            except subprocess.TimeoutExpired:
                raise ProviderError("timeout", f"'{argv[0]}' gave no answer in {request.timeout_s:g} s", maybe_billed=True) from None
            finally:
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(proc.pid, signal.SIGKILL)  # and anything it left running
                proc.wait()
                for pipe in (proc.stdin, proc.stdout, proc.stderr):
                    with contextlib.suppress(OSError):
                        pipe.close()                     # type: ignore[union-attr]
        if proc.returncode:
            kind = self.cfg.exit_codes.get(proc.returncode, "unavailable")
            note = redact(" ".join(err[-600:].decode("utf-8", "replace").split()))[-240:]
            raise ProviderError("invalid_output" if kind == "invalid" else kind, f"'{argv[0]}' ended with code {proc.returncode}: {note}")
        text = out.decode("utf-8", "replace")
        return ChatResult(text=self._result(text) if self.cfg.output == "ndjson" else text)

    def _result(self, text: str) -> str:
        for line in reversed(text.splitlines()):
            with contextlib.suppress(ValueError):
                event = json.loads(line)
                if isinstance(event, dict) and isinstance(event.get(self.cfg.result_field), str):
                    return event[self.cfg.result_field]
        raise ProviderError("invalid_output", f"no '{self.cfg.result_field}' in the program's output")


def flatten(messages: list[dict[str, str]]) -> str:
    names = {"system": "INSTRUCTIONS", "user": "REQUEST", "assistant": "YOUR PREVIOUS REPLY"}
    return "\n\n".join(f"## {names[m['role']]}\n{m['content']}" for m in messages) + "\n"

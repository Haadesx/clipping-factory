"""What every provider adapter speaks: one request in, one text answer or one typed error out."""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

ErrorKind = Literal["timeout", "unavailable", "rate_limit", "auth", "billing", "bad_request", "context", "misconfigured", "invalid_output",
                    "refused", "truncated", "model_mismatch"]


class ProviderError(RuntimeError):
    """``maybe_billed``: the server may have done the work, so the budget counts it."""

    def __init__(self, kind: ErrorKind, message: str, *, retry_after_s: float | None = None, maybe_billed: bool = False) -> None:
        super().__init__(message)
        self.kind, self.retry_after_s, self.maybe_billed = kind, retry_after_s, maybe_billed


class TaskInputError(ValueError):
    """The caller's mistake: wrong variables, or text too long for the task. No provider can fix it."""


class NoProvider(RuntimeError):
    """Nothing in the chain gave a valid answer. Use the deterministic path. ``attempts`` says what was tried."""

    def __init__(self, task: str, attempts: list[Attempt], call_id: str = "") -> None:
        self.task, self.attempts, self.call_id = task, attempts, call_id
        tried = "; ".join(f"{a.route}: {a.reason}" for a in attempts) or "the route is 'none'"
        super().__init__(f"no model answered '{task}' ({tried})")


class BudgetExceeded(NoProvider):
    """A ``NoProvider`` where only the money limits stood in the way. It resets at 00:00 UTC."""


@dataclass(frozen=True)
class Attempt:
    route: str
    outcome: str                                         # ok | skipped | an ErrorKind
    reason: str = ""


@dataclass(frozen=True)
class Image:
    data: bytes
    media_type: str

    @classmethod
    def of(cls, source: Image | bytes | str | Path) -> Image:
        if isinstance(source, Image):
            return source
        data = source if isinstance(source, bytes) else Path(source).read_bytes()
        for magic, kind in ((b"\x89PNG", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF8", "image/gif")):
            if data.startswith(magic):
                return cls(data, kind)
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return cls(data, "image/webp")
        raise TaskInputError("an image must be PNG, JPEG, WebP or GIF")

    @property
    def data_url(self) -> str:
        return f"data:{self.media_type};base64,{base64.b64encode(self.data).decode()}"


@dataclass(frozen=True)
class ChatRequest:
    task: str
    model: str
    messages: list[dict[str, str]]                       # role, content
    json_schema: dict[str, Any]
    max_tokens: int
    timeout_s: float
    temperature: float | None = None
    thinking: Literal["default", "disabled", "enabled"] = "default"
    images: list[Image] = field(default_factory=list)    # shown with the first user message
    extra_body: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ChatResult:
    text: str
    reasoning: str = ""
    reported_model: str | None = None
    prompt_tokens: int | None = None
    cached_tokens: int = 0
    completion_tokens: int | None = None
    finish_reason: str | None = None


class Adapter(Protocol):
    def chat(self, request: ChatRequest) -> ChatResult: ...

    def close(self) -> None: ...

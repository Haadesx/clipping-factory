"""Any server that speaks the OpenAI chat-completions protocol: DeepSeek, vLLM, llama.cpp, a local router, others.

Structured output is negotiated: ``json_schema``, then ``json_object``, then the prompt alone. A server that rejects a
mode answers 400; the mode that worked is remembered per model. The schema is always in the prompt as well, because
some servers accept ``response_format`` and ignore it.
"""
from __future__ import annotations

import email.utils
import json
import re
import threading
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import SecretStr

from ..core.config import ConfigError, OpenAICompatProvider
from ..core.secretscan import redact
from .base import ChatRequest, ChatResult, ProviderError
from .jsonx import extract_json

_MODES = ("json_schema", "json_object", "prompt")
_TOO_LONG = re.compile(r"context.{0,20}(length|size|window)|maximum.{0,20}tokens|too many tokens|prompt is too long|exceed_context", re.I)
_MAX_BODY = 32 * 1024 * 1024


class OpenAICompat:
    def __init__(self, name: str, cfg: OpenAICompatProvider, env: Mapping[str, str] | None = None) -> None:
        self.name, self.cfg, self.env = name, cfg, env
        self._http = httpx.Client(trust_env=cfg.trust_env, follow_redirects=False,
                                  limits=httpx.Limits(max_connections=max(cfg.max_parallel, 4)))
        self._mode: dict[str, str] = {}
        self._key: SecretStr | None = None
        self._guard = threading.Lock()

    def close(self) -> None:
        self._http.close()

    # -------------------------------------------------------------- request
    def chat(self, request: ChatRequest) -> ChatResult:
        fixed = self.cfg.structured != "auto"
        mode = self.cfg.structured if fixed else self._mode.get(request.model, "json_schema")
        deadline = time.monotonic() + request.timeout_s
        while True:
            try:
                result = self._send(self._body(request, mode), deadline)
            except ProviderError as e:
                if fixed or mode == "prompt" or e.kind != "bad_request":
                    raise
                mode = _MODES[_MODES.index(mode) + 1]
                continue
            if not fixed:
                self._mode[request.model] = mode         # only after it worked: a 400 can have other causes
            return result

    def _body(self, r: ChatRequest, mode: str) -> dict[str, Any]:
        messages: list[dict[str, Any]] = [dict(m) for m in r.messages]
        if r.images:
            first = next(m for m in messages if m["role"] == "user")
            first["content"] = [{"type": "text", "text": first["content"]},
                                *({"type": "image_url", "image_url": {"url": i.data_url}} for i in r.images)]
        body: dict[str, Any] = {"model": r.model, "messages": messages, "max_tokens": r.max_tokens, "stream": False}
        if r.temperature is not None:
            body["temperature"] = r.temperature
        if mode == "json_schema":
            shape: dict[str, Any] = {"name": re.sub(r"\W", "_", r.task)[:60], "schema": r.json_schema}
            if self.cfg.strict_schema:
                shape["strict"] = True
            body["response_format"] = {"type": "json_schema", "json_schema": shape}
        elif mode == "json_object":
            body["response_format"] = {"type": "json_object"}
        if r.thinking != "default":
            on = r.thinking == "enabled"
            match self.cfg.reasoning_control:
                case "deepseek":
                    body["thinking"] = {"type": r.thinking}
                case "chat_template_kwargs":
                    body["chat_template_kwargs"] = {"enable_thinking": on}
                case "reasoning_effort":
                    body["reasoning_effort"] = "high" if on else "none"
        return body | r.extra_body

    def _headers(self) -> dict[str, str]:
        with self._guard:
            if self._key is None:
                self._key = self.cfg.api_key(self.env)
            return {"Authorization": f"Bearer {self._key.get_secret_value()}"} if self._key else {}

    def _send(self, body: dict[str, Any], deadline: float) -> ChatResult:
        """The timeout covers the whole answer. Servers that send blank keep-alive lines (DeepSeek does) would defeat a
        plain read timeout, so the clock is also checked as bytes arrive."""
        left = deadline - time.monotonic()
        if left <= 0:
            raise ProviderError("timeout", "no time left")
        try:
            url, headers = self.cfg.url(self.env) + "/chat/completions", self._headers()
        except ConfigError as e:
            raise ProviderError("misconfigured", str(e)) from None
        raw, started = bytearray(), False
        try:
            with self._http.stream("POST", url, json=body, headers=headers, timeout=httpx.Timeout(left, connect=min(left, 10.0))) as response:
                started = True
                for chunk in response.iter_bytes():
                    raw += chunk
                    if time.monotonic() > deadline:
                        raise ProviderError("timeout", "the answer took too long", maybe_billed=True)
                    if len(raw) > _MAX_BODY:
                        raise ProviderError("invalid_output", "the reply was unreasonably large", maybe_billed=True)
        except (httpx.ConnectTimeout, httpx.PoolTimeout, httpx.ConnectError) as e:
            raise ProviderError("unavailable", f"cannot connect ({type(e).__name__})") from None
        except httpx.TimeoutException:
            raise ProviderError("timeout", "no answer in time", maybe_billed=True) from None
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise ProviderError("unavailable", f"the connection broke ({type(e).__name__})", maybe_billed=started) from None
        if response.status_code != 200:
            raise self._http_error(response, bytes(raw))
        return _parse_reply(bytes(raw))

    def _http_error(self, response: httpx.Response, raw: bytes) -> ProviderError:
        code, wait = response.status_code, retry_after(response.headers.get("retry-after"))
        text = redact(" ".join(raw[:2000].decode("utf-8", "replace").split()))[:240]
        message = f"HTTP {code}: {text}" if text else f"HTTP {code}"
        if code in (401, 403):
            with self._guard:
                self._key = None                         # a rotated key is read again next time
            return ProviderError("auth", message)
        if code == 402 or (code == 429 and re.search(r"insufficient_quota|insufficient balance|billing", text, re.I)):
            return ProviderError("billing", message)
        if code == 429:
            return ProviderError("rate_limit", message, retry_after_s=wait)
        if code == 413 or (code in (400, 422) and _TOO_LONG.search(text)):
            return ProviderError("context", message)
        if code in (408, 409, 425) or code >= 500 and code != 501:
            return ProviderError("unavailable", message, retry_after_s=wait)
        if 300 <= code < 400:
            return ProviderError("misconfigured", f"HTTP {code}: the address redirects; use the final one")
        if code in (404, 405):
            return ProviderError("misconfigured", message)
        return ProviderError("bad_request", message)


def retry_after(value: str | None) -> float | None:
    """Seconds, from either form the header allows."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = email.utils.parsedate_to_datetime(value)
    except ValueError:
        return None
    return max(0.0, (when if when.tzinfo else when.replace(tzinfo=UTC)).timestamp() - datetime.now(UTC).timestamp())


def _parse_reply(raw: bytes) -> ChatResult:
    try:
        body = json.loads(raw)
        choice = body["choices"][0]
        message = choice.get("message") or {}
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise ProviderError("unavailable", "the server answered 200 with something that is not a chat completion", maybe_billed=True) from None
    text = message.get("content") or ""
    if isinstance(text, list):
        text = "".join(p.get("text") or "" for p in text if isinstance(p, dict))
    reasoning = message.get("reasoning_content") or message.get("reasoning") or ""
    reasoning = reasoning if isinstance(reasoning, str) else ""
    finish = choice.get("finish_reason")
    if finish in ("insufficient_system_resource", "aborted"):
        raise ProviderError("unavailable", f"the server gave up ({finish})", maybe_billed=True)
    if not text.strip() and _is_only_json(reasoning):
        text = reasoning                                 # a server whose parser filed the whole answer as reasoning
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    details = usage.get("prompt_tokens_details") if isinstance(usage.get("prompt_tokens_details"), dict) else {}
    cached = details.get("cached_tokens") or details.get("prompt_cache_hit_tokens") or usage.get("prompt_cache_hit_tokens") or 0
    model = body.get("model")
    return ChatResult(text=text, reasoning=reasoning, reported_model=model if isinstance(model, str) and model else None,
                      prompt_tokens=_count(usage.get("prompt_tokens")), completion_tokens=_count(usage.get("completion_tokens")),
                      cached_tokens=_count(cached) or 0, finish_reason=finish)


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _is_only_json(text: str) -> bool:
    text = text.strip()
    if not (text.startswith("{") and text.endswith("}")):
        return False
    try:
        return isinstance(extract_json(text), dict) and json.loads(text) is not None
    except ValueError:
        return False

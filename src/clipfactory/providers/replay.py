"""Recorded answers, for tests, demos and evaluation runs that must not depend on a model being up.

One JSON file per distinct request. The files hold the prompt and the answer, so treat a recording of private
footage like the footage itself.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict

from ..core.artifacts import atomic_write
from ..core.config import ReplayProvider
from ..core.ids import content_hash
from ..core.secretscan import redact_value
from .base import Adapter, ChatRequest, ChatResult, ProviderError


class Replay:
    def __init__(self, name: str, cfg: ReplayProvider, upstream: Adapter | None = None) -> None:
        self.name, self.cfg, self.upstream = name, cfg, upstream

    def close(self) -> None:
        if self.upstream:
            self.upstream.close()

    @staticmethod
    def key(r: ChatRequest) -> str:
        return content_hash({"model": r.model, "messages": r.messages, "schema": r.json_schema, "temperature": r.temperature, "thinking": r.thinking,
                             "images": [hashlib.sha256(i.data).hexdigest() for i in r.images]})

    def chat(self, request: ChatRequest) -> ChatResult:
        key = self.key(request)
        path = self.cfg.dir / request.task / f"{key[:32]}.json"
        if self.cfg.mode != "record" and path.exists():
            try:
                return ChatResult(**json.loads(path.read_text(encoding="utf-8"))["result"])
            except (ValueError, KeyError, TypeError):
                raise ProviderError("unavailable", f"the recording {path.name} is damaged") from None
        if self.cfg.mode == "playback" or self.upstream is None:
            raise ProviderError("unavailable", f"no recording for this request ({key[:12]})")
        result = self.upstream.chat(request)
        note = {"task": request.task, "model": request.model, "messages": request.messages}
        atomic_write(path, json.dumps(redact_value({"request": note, "result": asdict(result)}), indent=1, ensure_ascii=False))
        return result

"""Ids and content hashes. Everything that decides whether work is repeated goes through here."""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel

_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"


def new_id(prefix: str) -> str:
    """Sortable by creation time (ms), 50 random bits: ``clip_01jf...``."""
    n = (time.time_ns() // 1_000_000) << 50 | secrets.randbits(50)
    out = ""
    for _ in range(19):
        out = _ALPHABET[n & 31] + out
        n >>= 5
    return f"{prefix}_{out}"


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _plain(value.model_dump(mode="json"))
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_plain(v) for v in value), key=repr)
    if isinstance(value, float) and value.is_integer():
        return int(value)                                # 1 and 1.0 in a YAML file mean the same
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def canonical_json(value: Any) -> str:
    return json.dumps(_plain(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def content_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def sha256_file(path: str | Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


# ---------------------------------------------------------------- stage keys
def _meaning(value: Any, at: str = "inputs") -> Any:
    """What decides a result: a contract type's ``identity`` fields, or all of them. Unknown (None) fields and the
    schema version are left out, so a new optional field does not repeat old work. Times and paths are refused."""
    if isinstance(value, BaseModel):
        only = getattr(value, "identity", None) or type(value).model_fields
        rows = {k: getattr(value, k) for k in only if k != "schema_version"}
        return {k: _meaning(v, f"{at}.{k}") for k, v in rows.items() if v is not None}
    if isinstance(value, Mapping):
        return {str(k): _meaning(v, f"{at}.{k}") for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_meaning(v, at) for v in value]
    if isinstance(value, (Path, datetime)):
        raise TypeError(f"{at} is a {type(value).__name__}: a stage key holds what a file contains, not where or when it is")
    return value


def meaning_hash(value: Any) -> str:
    return content_hash(_meaning(value))


class _Config(Protocol):
    def config_hash(self, *sections: str) -> str: ...


@dataclass(frozen=True)
class Stage:
    """A step whose result can be reused. Declared beside its code, which raises ``version`` when results change.

    ``config`` names every setting that changes the result, as dotted paths, and no other: thread counts and
    directories do not belong there.
    """
    name: str
    version: int
    config: tuple[str, ...] = ()

    def key(self, inputs: Mapping[str, Any], cfg: _Config | None = None, *, model: str | None = None) -> str:
        """Same key: the stored result may be used. ``model`` is the fingerprint of the models and prompts asked
        (``LLM.fingerprint``) or the name of the model a media stage loads."""
        if self.config and cfg is None:
            raise ValueError(f"stage '{self.name}' reads settings; pass the config")
        return content_hash([self.name, self.version, _meaning(inputs), cfg.config_hash(*self.config) if cfg and self.config else None, model])

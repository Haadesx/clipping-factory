"""Ids and content hashes. Everything that decides whether work is repeated goes through here."""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from pathlib import Path
from typing import Any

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


def stage_key(stage: str, version: int | str, inputs: Any, config_hash: str) -> str:
    """Same stage code version, same inputs, same config: same key, so the work is done once."""
    return content_hash([stage, version, inputs, config_hash])

"""Find things that must never be written down: keys, tokens and private network addresses.

Used by the config loader, the event log, provider error messages and the repository test. Findings
carry a masked excerpt, never the value itself.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_KEY_PATTERNS: dict[str, re.Pattern[str]] = {
    "private key block": re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY(?: BLOCK)?-----"),
    "sk- style API key": re.compile(r"\b(?:sk|rk|pk)[-_](?:[A-Za-z]{2,12}[-_]){0,3}[A-Za-z0-9_-]*[A-Za-z0-9]{16,}"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "Google API key": re.compile(r"\bAIza[A-Za-z0-9_-]{30,}"),
    "Slack token": re.compile(r"\bxox[abeoprs]-[A-Za-z0-9-]{10,}"),
    "Hugging Face token": re.compile(r"\bhf_[A-Za-z0-9]{20,}"),
    "Tailscale key": re.compile(r"\btskey-[A-Za-z]+-[A-Za-z0-9-]{8,}"),
    "JSON web token": re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    "bearer token": re.compile(r"(?i)\bbearer\s+(?=[A-Za-z0-9._~+/-]*\d)[A-Za-z0-9._~+/-]{20,}=*"),
    "password in a URL": re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@{}$<>\"',]+:[^\s/@{}$<>\"',]+@"),
    # A secret-sounding name given a long literal that mixes letters and digits.
    "value assigned to a secret name": re.compile(
        r"(?i)\b[a-z0-9_-]*(?:api[_-]?key|secret|token|passwd|password|credential)[\"']?\s*[:=]\s*"
        r"[\"']?(?=[A-Za-z0-9_+/-]*[0-9])(?=[A-Za-z0-9_+/-]*[A-Za-z])[A-Za-z0-9_+/-]{24,}"
    ),
}
_OCTET = r"(?:25[0-5]|2[0-4]\d|1?\d?\d)"
_ADDR_PATTERNS: dict[str, re.Pattern[str]] = {
    "private network address": re.compile(
        rf"(?<![\d.])(?:10\.{_OCTET}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.{_OCTET}\.{_OCTET}(?![\d.]*\d)(?!/\d)"
    ),
    "tailnet address": re.compile(
        rf"(?<![\d.])100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.{_OCTET}\.{_OCTET}(?![\d.]*\d)(?!/\d)"
    ),
    "tailnet host name": re.compile(r"\b[a-z0-9-]+\.[a-z0-9-]+\.ts\.net\b", re.I),
}


@dataclass(frozen=True)
class Finding:
    kind: str
    line: int
    excerpt: str


def _mask(value: str) -> str:
    return value[:4] + "***"


def scan(text: str, *, addresses: bool = True) -> list[Finding]:
    patterns = {**_KEY_PATTERNS, **(_ADDR_PATTERNS if addresses else {})}
    found = [
        Finding(kind, text.count("\n", 0, m.start()) + 1, _mask(m.group()))
        for kind, pattern in patterns.items()
        for m in pattern.finditer(text)
    ]
    return sorted(found, key=lambda f: (f.line, f.kind))


def redact(text: str) -> str:
    """Replace anything key-like. Addresses stay: they are useful in a local log."""
    for kind, pattern in _KEY_PATTERNS.items():
        text = pattern.sub(f"[redacted {kind}]", text)
    return text


def redact_value(value: object) -> object:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(v) for v in value]
    return value

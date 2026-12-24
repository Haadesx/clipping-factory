"""``stages.api`` in the config file."""
from __future__ import annotations

import ipaddress
from pathlib import Path

from pydantic import Field, model_validator

from clipfactory.core.config import C, Config, ConfigError


class ApiSettings(C):
    host: str = "127.0.0.1"
    port: int = Field(8710, ge=0, le=65535)
    allowed_hosts: list[str] = Field(default_factory=list, description="other names this page is opened under, e.g. the name of an HTTPS proxy in front of it")
    https: bool = Field(False, description="a proxy in front speaks HTTPS; cookies are then never sent over plain HTTP")
    agent_folders: list[Path] = Field(default_factory=list, description="the agent may add files from these folders only; watch folders count too")
    look_days: int = Field(30, ge=1, le=365, description="how long a browser may look after a sign-in; deciding ends after approval.session_minutes")

    @model_validator(mode="after")
    def _closed(self) -> ApiSettings:
        if any("*" in h or "/" in h for h in self.allowed_hosts):
            raise ValueError("allowed_hosts holds plain names, without wildcards, ports or paths")
        if not self.https and not _loopback(self.host):
            raise ValueError("outside this machine the passphrase would travel unprotected; keep host 127.0.0.1 and put an HTTPS proxy in front (https: true)")
        return self

    @property
    def names(self) -> set[str]:
        return {"127.0.0.1", "localhost", "::1", *(h.lower() for h in self.allowed_hosts)}


def _loopback(host: str) -> bool:
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def settings(cfg: Config) -> ApiSettings:
    try:
        return ApiSettings.model_validate(cfg.stages.get("api") or {})
    except ValueError as e:
        raise ConfigError(f"stages.api: {e}") from None

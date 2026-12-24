"""Settings of this module (``stages.distribution`` in the config file) and the platform facts in ``config/platforms``."""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from datetime import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import Field, ValidationError, field_validator, model_validator

from ..core.config import _ENV_NAME, ENV_PREFIX, C, Config, ConfigError, explain, load_yaml
from ..rights.rules import Fact

PLATFORMS_DIR = Path(__file__).resolve().parents[3] / "config" / "platforms"
Privacy = Literal["private", "unlisted", "public"]
OPENNESS: dict[str, int] = {"private": 0, "unlisted": 1, "public": 2}


class YouTubeSettings(C):
    """Off, and useless without the three variables. This program never signs in; docs/PUBLISHING.md says who does."""
    enabled: bool = False
    account: str | None = Field(None, description="the channel, as a name for records")
    client_id_env: _ENV_NAME | None = None
    client_secret_env: _ENV_NAME | None = None
    refresh_token_env: _ENV_NAME | None = None
    category_id: str | None = Field(None, pattern=r"^\d+$", description="YouTube's category number; None lets YouTube decide")
    made_for_kids: bool | None = Field(None, description="a legal statement about the audience; only the operator can make it")
    notify_subscribers: bool = False


class DistributionSettings(C):
    privacy: Privacy = Field("private", description="the most open setting any post may have")
    max_posts_per_day: int = Field(5, ge=0, le=100, description="house rule from BUSINESS_STRATEGY.md: five or fewer")
    min_gap_hours: float = Field(4.0, ge=0)
    post_times: list[time] = Field(default_factory=lambda: [time(12), time(17), time(20)], min_length=1)
    timezone: str = "UTC"
    platforms_dir: Path = PLATFORMS_DIR
    youtube: YouTubeSettings = YouTubeSettings()

    @field_validator("timezone")
    @classmethod
    def _zone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (KeyError, ValueError, OSError):
            raise ValueError(f"'{v}' is not a time zone name such as America/New_York") from None
        return v


def settings(cfg: Config, env: Mapping[str, str] | None = None) -> DistributionSettings:
    """Read from the config file only. Whoever can set a variable for a worker must not be able to open a post up."""
    env = os.environ if env is None else env
    for name in env:
        if name.startswith(ENV_PREFIX) and re.match(r"stages(__distribution(__|$)|$)", name[len(ENV_PREFIX):], re.I):
            raise ConfigError(f"{name} is not accepted: posting settings can only be given in the config file")
    try:
        return DistributionSettings.model_validate(cfg.stages.get("distribution", {}))
    except ValidationError as e:
        raise ConfigError(explain(e, "stages.distribution")) from None


# ---------------------------------------------------------------- platform facts
class Schedule(C):
    basis: str
    source_url: str | None = None


class Posting(C):
    adapter: Literal["youtube"] | None
    why: str = Field(min_length=10)
    source_url: str = Field(pattern=r"^https://")


class PlatformSpec(C):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    name: str
    one_text: bool                                       # one caption box instead of title and description
    count: Literal["utf16", "x_weighted"]
    forbidden: str = ""
    title_max: Fact
    text_max: Fact
    hashtags_max: Fact
    mentions_max: Fact
    paid_switch: str
    ai_switch: str
    thumbnail: str
    privacy_words: dict[Privacy, str]
    schedule: Schedule
    posting: Posting
    api: dict[str, Fact] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _limits(self) -> PlatformSpec:
        for name in ("title_max", "text_max"):
            if not isinstance(getattr(self, name).value, int):
                raise ValueError(f"{name} needs a number; use a house rule when the platform publishes none")
        if set(self.privacy_words) != set(OPENNESS):
            raise ValueError("privacy_words needs private, unlisted and public")
        return self

    @property
    def title_limit(self) -> int:
        return int(self.title_max.value or 0)

    @property
    def text_limit(self) -> int:
        return int(self.text_max.value or 0)

    def length(self, text: str) -> int:
        """Counted the strictest way the platform's page allows, so that we never come out too long."""
        if self.count == "utf16":
            return len(text.encode("utf-16-le")) // 2
        links = _URL.findall(text)
        rest = _URL.sub("", text)
        return 23 * len(links) + sum(1 if _light(ord(c)) else 2 for c in rest)


_URL = re.compile(r"https?://\S+")


def _light(cp: int) -> bool:
    return cp <= 4351 or 8192 <= cp <= 8205 or 8208 <= cp <= 8223 or 8242 <= cp <= 8247


class Marketplace(C):
    submit_within_minutes: Fact | None = None
    notes: list[str] = Field(default_factory=list)


def _read(path: Path) -> dict[str, Any]:
    return load_yaml(path)


@lru_cache(maxsize=64)
def platform(name: str, root: Path = PLATFORMS_DIR) -> PlatformSpec:
    known = sorted(p.stem for p in root.glob("*.yaml") if p.stem != "marketplaces")
    if name not in known:
        raise ConfigError(f"no facts about the platform '{name}'; known: {', '.join(known) or 'none'}. Add config/platforms/{name}.yaml with sources")
    try:
        spec = PlatformSpec.model_validate(_read(root / f"{name}.yaml"))
    except ValidationError as e:
        raise ConfigError(explain(e, f"config/platforms/{name}.yaml")) from None
    if spec.id != name:
        raise ConfigError(f"config/platforms/{name}.yaml describes '{spec.id}'")
    return spec


@lru_cache(maxsize=8)
def marketplaces(root: Path = PLATFORMS_DIR) -> dict[str, Marketplace]:
    path = root / "marketplaces.yaml"
    rows = _read(path).get("marketplaces", {}) if path.is_file() else {}
    return {str(k).casefold(): Marketplace.model_validate(v) for k, v in rows.items()}

"""Typed configuration: defaults < YAML file < environment.

* Unknown keys are errors, so a typo cannot silently leave a default in place.
* Secrets are only ever *named* (``api_key_env``) or *fetched* (``api_key_cmd``). A literal key is refused.
* The two switches that let anything leave this machine can be turned on in the file only. The
  environment may turn them off, never on.
"""
from __future__ import annotations

import ipaddress
import os
import re
import subprocess
from collections.abc import Mapping
from datetime import time as clock_time
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)

from .ids import content_hash
from .secretscan import scan

ENV_PREFIX = "CLIPFACTORY__"
FILE_ONLY_SWITCHES = ("publishing.enabled", "operator.commercial_activation")
FILE_ONLY_SETTINGS = ("approval.credential_file",)      # who may approve is not the caller's choice
_SECRET_NAME = re.compile(r"(?i)(api[_-]?key|secret|passw(or)?d|access[_-]?token|auth[_-]?token|credential)")
_ENV_NAME = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]


class ConfigError(ValueError):
    """Says what is wrong and where, in words an operator can act on. Never repeats a value."""


class C(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True, validate_default=True)


class PathsConfig(C):
    data_dir: Path = Path("var")
    db: Path | None = Field(None, description="default: <data_dir>/clipfactory.db")
    artifacts: Path | None = None
    backups: Path | None = None
    events: Path | None = None

    def resolved(self, name: Literal["db", "artifacts", "backups", "events"]) -> Path:
        given = getattr(self, name)
        return given or self.data_dir / ("clipfactory.db" if name == "db" else name)


class DbConfig(C):
    busy_timeout_s: float = Field(15.0, gt=0, le=300)


class ArtifactsConfig(C):
    quota_gb: float = Field(200.0, gt=0)
    min_free_gb: float = Field(20.0, ge=0, description="always leave this much disk for everything else")
    gc_grace_hours: float = Field(24.0, ge=0)


class QueueConfig(C):
    lease_s: float = Field(120.0, gt=0)
    max_attempts: int = Field(4, ge=1)
    backoff_base_s: float = Field(10.0, ge=0)
    backoff_max_s: float = Field(1800.0, ge=0)


class PublishingConfig(C):
    enabled: bool = False


class OperatorConfig(C):
    commercial_activation: bool = False


# ------------------------------------------------------------------ language models
class SecretSource(C):
    """Mixin: where a provider's key comes from. Only HTTP providers have one; a CLI signs in by itself."""
    api_key_env: _ENV_NAME | None = None
    api_key_cmd: list[str] | None = Field(None, min_length=1, description="argv that prints the key; no shell")

    @model_validator(mode="after")
    def _one(self) -> SecretSource:
        if self.api_key_env and self.api_key_cmd:
            raise ValueError("give api_key_env or api_key_cmd, not both")
        return self

    def api_key(self, env: Mapping[str, str] | None = None) -> SecretStr | None:
        env = os.environ if env is None else env
        if self.api_key_env:
            value = env.get(self.api_key_env, "").strip()
            if not value:
                raise ConfigError(f"the environment variable {self.api_key_env} is not set, so this provider has no key")
            return SecretStr(value)
        if self.api_key_cmd:
            tool = self.api_key_cmd[0]
            try:
                done = subprocess.run(self.api_key_cmd, capture_output=True, text=True, timeout=20, check=False,
                                      stdin=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired) as e:
                raise ConfigError(f"api_key_cmd ({tool}) could not run: {type(e).__name__}") from None
            value = done.stdout.strip()
            if done.returncode or not value:
                raise ConfigError(f"api_key_cmd ({tool}) gave no key (exit code {done.returncode})")
            return SecretStr(value)
        return None


class ProviderBase(C):
    single_engine: bool = Field(False, description="this server holds one model at a time; batch calls by model id")
    engine_max_hold_s: float = Field(600.0, gt=0, description="let another waiting model in after this long")
    engine_wait_s: float = Field(900.0, ge=0, description="give up and fall back after waiting this long")
    max_parallel: int = Field(1, ge=1, le=256)


class OpenAICompatProvider(ProviderBase, SecretSource):
    kind: Literal["openai_compat"]
    base_url: str | None = None
    base_url_env: _ENV_NAME | None = None
    structured: Literal["auto", "json_schema", "json_object", "prompt"] = "auto"
    strict_schema: bool = False
    reasoning_control: Literal["none", "deepseek", "chat_template_kwargs", "reasoning_effort"] = "none"
    trust_env: bool = Field(True, description="use HTTPS_PROXY and friends")

    @model_validator(mode="after")
    def _url(self) -> OpenAICompatProvider:
        if bool(self.base_url) == bool(self.base_url_env):
            raise ValueError("give exactly one of base_url or base_url_env")
        if self.base_url:
            check_url(self.base_url)
        return self

    def url(self, env: Mapping[str, str] | None = None) -> str:
        env = os.environ if env is None else env
        url = self.base_url or env.get(self.base_url_env or "", "").strip()
        if not url:
            raise ConfigError(f"the environment variable {self.base_url_env} is not set, so this provider has no address")
        check_url(url)
        if urlsplit(url).scheme == "http" and (self.api_key_env or self.api_key_cmd) and not _is_local(url):
            raise ConfigError("refusing to send a key over plain http to a public host; use https")
        return url.rstrip("/")


class CommandProvider(ProviderBase):
    """The operator's own, officially installed CLI. It signs in by itself; we never touch its credentials."""
    kind: Literal["command"]
    argv: list[str] = Field(min_length=1, description="{model} is replaced; the prompt goes to stdin; no shell")
    env_pass: list[_ENV_NAME] = Field(default_factory=list, description="extra variables the CLI may see")
    output: Literal["text", "ndjson"] = "text"
    result_field: str = "finalText"
    exit_codes: dict[int, Literal["auth", "rate_limit", "unavailable", "billing", "invalid"]] = Field(default_factory=dict)


class ReplayProvider(ProviderBase):
    kind: Literal["replay"]
    dir: Path
    mode: Literal["playback", "record", "auto"] = "playback"
    upstream: str | None = None

    @model_validator(mode="after")
    def _up(self) -> ReplayProvider:
        if self.mode != "playback" and not self.upstream:
            raise ValueError(f"mode {self.mode} needs an upstream provider to record from")
        return self


Provider = Annotated[OpenAICompatProvider | CommandProvider | ReplayProvider, Field(discriminator="kind")]


class PeakPricing(C):
    multiplier: Decimal = Field(gt=0)
    windows_utc: list[tuple[clock_time, clock_time]]
    weekdays_only: bool = True


class Price(C):
    """USD per million tokens, which is the same number as micro-USD per token."""
    input: Decimal = Field(Decimal(0), ge=0)
    cached_input: Decimal | None = Field(None, ge=0)
    output: Decimal = Field(Decimal(0), ge=0)
    checked_on: str | None = None
    source: str | None = None
    peak: PeakPricing | None = None


class ModelConfig(C):
    provider: str
    model: str = Field(min_length=1, description="the id sent to the server")
    accept_reported: list[str] = Field(default_factory=list, description="other ids the server may truthfully report")
    on_mismatch: Literal["flag", "reject"] = "flag"
    context: int = Field(ge=512)
    max_output: int = Field(8192, ge=1)
    capabilities: list[Literal["json", "vision", "reasoning", "long_context"]] = Field(default_factory=lambda: ["json"])
    billing: Literal["api", "electricity", "subscription"]
    price: Price | None = None
    watts: float | None = Field(None, gt=0, description="whole-machine draw while answering")
    evals: dict[str, float] = Field(default_factory=dict, description="measured score per task, 0..1")
    chars_per_token: float = Field(3.6, gt=0)
    extra_body: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _billing(self) -> ModelConfig:
        if self.billing == "api" and self.price is None:
            raise ValueError("a model billed by api needs a price table, or the budget guard cannot work")
        if self.billing == "electricity" and self.watts is None:
            raise ValueError("a model billed by electricity needs watts")
        return self


class BudgetConfig(C):
    daily_usd: Decimal = Field(Decimal("1.00"), ge=0, description="all paid API calls, per UTC day")
    per_task_daily_usd: dict[str, Decimal] = Field(default_factory=dict)


class BreakerConfig(C):
    failures: int = Field(3, ge=1)
    cooldown_s: float = Field(60.0, gt=0)
    hard_cooldown_s: float = Field(900.0, gt=0, description="after a refused key or an empty balance")
    max_rate_limit_wait_s: float = Field(5.0, ge=0, description="wait this long in place; otherwise fall back")


class LLMConfig(C):
    tasks_file: Path | None = Field(None, description="default: config/tasks.yaml beside the config file")
    providers: dict[str, Provider] = Field(default_factory=dict)
    models: dict[str, ModelConfig] = Field(default_factory=dict)
    routes: dict[str, list[str]] = Field(default_factory=lambda: {"default": ["none"]})
    budget: BudgetConfig = BudgetConfig()
    breaker: BreakerConfig = BreakerConfig()
    electricity_usd_per_kwh: Decimal = Field(Decimal("0.20"), ge=0)

    @model_validator(mode="after")
    def _links(self) -> LLMConfig:
        for name, model in self.models.items():
            if model.provider not in self.providers:
                raise ValueError(f"model '{name}' uses provider '{model.provider}', which is not listed under llm.providers")
        for task, chain in self.routes.items():
            for alias in chain:
                if alias != "none" and alias not in self.models:
                    raise ValueError(f"route '{task}' names '{alias}', which is not listed under llm.models")
            if "none" in chain[:-1]:
                raise ValueError(f"route '{task}' has 'none' before the end; nothing after it would ever run")
        for name, p in self.providers.items():
            if isinstance(p, ReplayProvider) and p.upstream and isinstance(self.providers.get(p.upstream), ReplayProvider | None):
                raise ValueError(f"replay provider '{name}' needs an upstream that is a real provider in llm.providers")
        return self


# ------------------------------------------------------------------ the worker
_CLOCK = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")]


class ResourcesConfig(C):
    """What our own work may use. Other programs are only ever looked at, never stopped, started or swapped."""
    threads: int = Field(0, ge=0, le=256, description="most threads one job may use; 0 = half of the cores")
    light_jobs: int = Field(2, ge=1, le=16, description="small jobs beside the one heavy job")
    nice: int = Field(10, ge=0, le=19)
    gpu: Literal["off", "encode", "all"] = Field("encode", description="off; encode: NVENC, on a Mac VideoToolbox, when it works and there is room; all: speech and vision too (NVIDIA)")
    vram_free_mb: int = Field(1500, ge=0, description="leave the GPU alone when less than this is free")
    gpu_max_busy: int = Field(80, ge=0, le=100, description="leave the GPU alone when others keep it busier than this, in percent")
    ram_free_mb: int = Field(2000, ge=0, description="start no heavy job with less memory available")
    cpu_max_busy: int = Field(90, ge=1, le=100, description="wait while others use more of the CPU than this, in percent")
    patience_s: float = Field(900.0, ge=0, description="stop waiting for a quiet CPU after this long and work at low priority")
    windows: list[_CLOCK] = Field(default_factory=list, description='local times heavy work may start, e.g. "22:00-07:00"; empty = always')
    yield_to_files: list[Path] = Field(default_factory=list, description="start nothing heavy while one of these files exists")
    yield_to_programs: list[str] = Field(default_factory=list, description="start nothing heavy while a program with this name runs")


class ApprovalConfig(C):
    credential_file: Path | None = Field(None, description="default: <data_dir>/operator/approval.json; better outside, where the agent cannot write")
    session_minutes: int = Field(60, ge=1, le=1440)


class WatchFolder(C):
    """Files that appear here are added under one permission."""
    path: Path
    creator_id: str
    grant_id: str
    campaign_id: str | None = None
    niche: str | None = None
    run: bool = Field(False, description="also start the pipeline")


class PipelineConfig(C):
    mode: Literal["production", "research"] = Field("production", description="research: local work on our own footage, nothing may be packaged")
    platforms: list[str] = Field(default_factory=list, description="package for these; empty = the platform of the render profile")
    watch: list[WatchFolder] = Field(default_factory=list)
    settle_s: float = Field(10.0, ge=0, description="a watched file must have stopped changing for this long")
    recheck_s: float = Field(300.0, gt=0, description="look again at blocked work this often")
    stall_s: float = Field(300.0, gt=0, description="stop a job that neither reports progress nor uses the CPU for this long")
    model_wait_s: float = Field(1800.0, gt=0, description="the same, for stages that may wait for a language model")
    job_timeout_s: float = Field(6 * 3600.0, gt=0)
    inline_ingest_mb: float = Field(150.0, ge=0, description="bigger files are copied and checked by the worker")
    backup_hours: float = Field(24.0, ge=0, description="the worker copies the database to paths.backups this often; 0 = never")
    backups_kept: int = Field(14, ge=1)
    watts: float | None = Field(None, gt=0, description="measured draw of the machine while it works; without it electricity stays unknown")


class Config(C):
    paths: PathsConfig = PathsConfig()
    db: DbConfig = DbConfig()
    artifacts: ArtifactsConfig = ArtifactsConfig()
    queue: QueueConfig = QueueConfig()
    publishing: PublishingConfig = PublishingConfig()
    operator: OperatorConfig = OperatorConfig()
    llm: LLMConfig = LLMConfig()
    resources: ResourcesConfig = ResourcesConfig()
    approval: ApprovalConfig = ApprovalConfig()
    pipeline: PipelineConfig = PipelineConfig()
    stages: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="settings owned and validated by each stage module, e.g. stages.render")

    @field_validator("stages")
    @classmethod
    def _no_secrets(cls, value: dict[str, Any]) -> dict[str, Any]:
        _refuse_secret_names(value, "stages")
        return value

    # -------------------------------------------------------------- loading
    @classmethod
    def load(cls, path: str | Path | None = None, *, env: Mapping[str, str] | None = None) -> Config:
        """``path`` or $CLIPFACTORY_CONFIG or nothing (pure defaults). Relative paths follow the file."""
        env = os.environ if env is None else env
        path = path or env.get("CLIPFACTORY_CONFIG")
        data: dict[str, Any] = {}
        base = Path.cwd()
        if path:
            path = Path(path).expanduser()
            data = _read_yaml(path)
            base = path.resolve().parent
        _refuse_secret_values(data)
        fixed = {name: _dig(data, name) for name in FILE_ONLY_SETTINGS}
        switches = {name: _dig(data, name) for name in FILE_ONLY_SWITCHES}
        _apply_env(data, env)
        for name, in_file in switches.items():
            if _dig(data, name) not in (in_file, False, None):
                raise ConfigError(f"{name} can only be switched on in the config file, not from the environment")
        for name, in_file in fixed.items():
            if _dig(data, name) != in_file:
                raise ConfigError(f"{name} can only be set in the config file, not from the environment")
        try:
            cfg = cls.model_validate(data)
        except ValidationError as e:
            raise ConfigError(explain(e, f"the configuration ({path or 'environment'})")) from None
        return cfg._anchored(base, "tasks.yaml" if path else "config/tasks.yaml")

    def _anchored(self, base: Path, tasks: str) -> Config:
        def fix(p: Path | None) -> Path | None:
            return p if p is None else (base / p.expanduser())
        paths = PathsConfig(**{k: fix(v) for k, v in self.paths})
        providers = {k: p.model_copy(update={"dir": fix(p.dir)}) if isinstance(p, ReplayProvider) else p
                     for k, p in self.llm.providers.items()}
        llm = self.llm.model_copy(update={"tasks_file": fix(self.llm.tasks_file or Path(tasks)), "providers": providers})
        approval = self.approval.model_copy(update={"credential_file": fix(self.approval.credential_file)})
        resources = self.resources.model_copy(update={"yield_to_files": [fix(p) for p in self.resources.yield_to_files]})
        pipeline = self.pipeline.model_copy(update={"watch": [w.model_copy(update={"path": fix(w.path)}) for w in self.pipeline.watch]})
        return self.model_copy(update={"paths": paths, "llm": llm, "approval": approval, "resources": resources, "pipeline": pipeline})

    # -------------------------------------------------------------- hashing
    def section(self, dotted: str) -> Any:
        value: Any = self
        for part in dotted.split("."):
            if isinstance(value, BaseModel) and part in type(value).model_fields:
                value = getattr(value, part)
            elif isinstance(value, dict) and part in value:
                value = value[part]
            elif dotted.startswith("stages."):
                return {}                                # an unset stage setting: the stage's own default
            else:
                raise ConfigError(f"there is no config section '{dotted}'")
        return value

    def config_hash(self, *sections: str) -> str:
        """Stable across key order, file layout and explicit-versus-default. Name only what the stage reads."""
        if not sections:
            raise ConfigError("config_hash needs at least one section name")
        return content_hash({s: self.section(s) for s in sorted(set(sections))})


# ---------------------------------------------------------------------- helpers
def check_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError("a provider address must start with http:// or https:// and name a host")
    if parts.username or parts.password:
        raise ConfigError("a provider address must not contain a user name or password; use api_key_env")


def _is_local(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    try:
        return not ipaddress.ip_address(host).is_global  # loopback, LAN and carrier-grade NAT (tailnets)
    except ValueError:
        return "." not in host or host.endswith((".local", ".lan", ".internal", ".ts.net"))


class _Loader(yaml.SafeLoader):
    """YAML keeps the last of two equal keys without a word. We refuse instead."""


def _mapping(loader: _Loader, node: yaml.MappingNode) -> dict[Any, Any]:
    seen: set[Any] = set()
    for key_node, _ in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=True)
        if key in seen:
            raise ConfigError(f"line {key_node.start_mark.line + 1}: '{key}' is given twice")
        seen.add(key)
    loader.flatten_mapping(node)
    return {loader.construct_object(k, deep=True): loader.construct_object(v, deep=True) for k, v in node.value}


_Loader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}") from None
    except OSError as e:
        raise ConfigError(f"cannot read {path}: {e.strerror}") from None
    try:
        data = yaml.load(text, _Loader)                  # noqa: S506  (a SafeLoader subclass)
    except ConfigError as e:
        raise ConfigError(f"{path}: {e}") from None
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark else ""
        raise ConfigError(f"{path} is not valid YAML{where}") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain settings as 'name: value' pairs")
    return data


load_yaml = _read_yaml


def _dig(data: Any, dotted: str) -> Any:
    for part in dotted.split("."):
        data = data.get(part) if isinstance(data, dict) else None
    return data


def _apply_env(data: dict[str, Any], env: Mapping[str, str]) -> None:
    """CLIPFACTORY__LLM__BUDGET__DAILY_USD=2 sets llm.budget.daily_usd. Values are read as YAML."""
    for name in sorted(env):
        if not name.startswith(ENV_PREFIX):
            continue
        parts = [p.lower() for p in name[len(ENV_PREFIX):].split("__")]
        if not all(parts):
            raise ConfigError(f"{name} is not a usable setting name")
        try:
            value = yaml.safe_load(env[name])
        except yaml.YAMLError:
            raise ConfigError(f"{name} does not hold a valid value") from None
        node = data
        for part in parts[:-1]:
            part = _existing(node, part)
            child = node.get(part)
            if child is None:
                child = node[part] = {}
            if not isinstance(child, dict):
                raise ConfigError(f"{name} points inside '{part}', which is a single value")
            node = child
        node[_existing(node, parts[-1])] = value


def _existing(node: dict[str, Any], part: str) -> str:
    """Environment names lose case and dashes; match the key the file already uses."""
    return next((k for k in node if isinstance(k, str) and k.lower().replace("-", "_") == part), part)


def _refuse_secret_names(value: Any, where: str) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if _SECRET_NAME.search(str(k)) and not str(k).endswith(("_env", "_cmd")):
                raise ValueError(f"'{where}.{k}' looks like a secret; name a variable with {k}_env or a command with {k}_cmd")
            _refuse_secret_names(v, f"{where}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _refuse_secret_names(v, f"{where}[{i}]")


def _refuse_secret_values(value: Any, where: str = "") -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _refuse_secret_values(v, f"{where}.{k}" if where else str(k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _refuse_secret_values(v, f"{where}[{i}]")
    elif isinstance(value, str) and (hits := scan(value, addresses=False)):
        raise ConfigError(f"{where} contains what looks like a secret ({hits[0].kind}). Put it in an environment "
                          "variable and give its name with api_key_env, or give a command with api_key_cmd")


def explain(e: ValidationError, what: str) -> str:
    """A pydantic error as sentences, without the offending values."""
    lines = []
    for err in e.errors(include_input=False, include_url=False, include_context=False):
        loc = ".".join(str(p) for p in err["loc"]) or "(whole file)"
        last = str(err["loc"][-1]) if err["loc"] else ""
        kind = err["type"]
        if kind == "extra_forbidden":
            if _SECRET_NAME.fullmatch(last):
                text = f"secrets are never written here; use {last}_env (a variable name) or {last}_cmd (a command)"
            else:
                text = "is not a known setting (check the spelling)"
        elif kind == "missing":
            text = "is required but missing"
        elif kind.startswith("bool"):
            text = "must be true or false"
        elif kind.startswith(("int", "float", "decimal")):
            text = "must be a number"
        elif kind == "literal_error":
            text = err["msg"].replace("Input should be", "must be one of:")
        else:
            text = err["msg"].removeprefix("Value error, ")
        lines.append(f"  {loc}: {text}")
    return f"{what} has {len(lines)} problem(s):\n" + "\n".join(lines)

"""Strict operator configuration; all paths belong to its directory."""
import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Literal

Domain = Literal['world', 'social', 'spatial', 'self', 'task', 'system']
# An install may add its own domains, such as the worlds its agent lives in (1 Jan 2027).
BASE_DOMAINS = Domain.__args__


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Session(Strict):
    model: str
    session: str
    wake: int = Field(ge=0)


class Bind(Strict):
    host: Literal['127.0.0.1', '::1']
    port: int = Field(ge=1, le=65535)


class Paths(Strict):
    ledgers: str
    install: str
    state: str


class Layers(Strict):
    L1: bool
    L2: bool
    L3: bool


class Limits(Strict):
    disk_warn_bytes: int = Field(default=1000000000, ge=0)
    max_inline_bytes: int = Field(ge=0)
    recall_per_call: int = Field(gt=0)
    recall_per_wake: int = Field(gt=0)
    answer_bytes: int = Field(default=20000, gt=0)
    wake_bytes: int = Field(default=48000, gt=0)
    associate_entries: int = Field(default=20, gt=0)
    inspect_entries: int = Field(default=50, gt=0)
    inspect_bytes: int = Field(default=16000, gt=0)

    @model_validator(mode='after')
    def byte_allowances(self):
        if self.answer_bytes < self.max_inline_bytes + 4000:
            raise ValueError('answer_bytes must be at least max_inline_bytes + 4000')
        if self.wake_bytes < self.answer_bytes:
            raise ValueError('wake_bytes must be at least answer_bytes')
        return self


class Channel(Strict):
    domain: list[str]
    own: bool


class IngestKey(Strict):
    can: list[str] = Field(default_factory=list)
    channels: list[str]
    source_kinds: list[Literal['self', 'operator', 'resident', 'site', 'subagent', 'unknown', 'system']]


class Ingest(Strict):
    keys: dict[str, IngestKey]


class Foundation(Strict):
    path: str


class Capture(Strict):
    sweeper: Literal["none", "fixture", "antigravity"] = "none"
    transcripts: str = "."
    ignore_tools: list[str] = Field(default_factory=list)
    source_kinds: dict[str, str] = Field(default_factory=dict)


class Backup(Strict):
    default_dir: str | None = None


class Auth(Strict):
    session_seconds: int = Field(default=7200, gt=0)


class Config(Strict):
    auth: Auth = Field(default_factory=Auth)
    backup: Backup = Field(default_factory=Backup)
    memory_tools: list[str] = Field(default_factory=list)
    capture: Capture = Field(default_factory=Capture)
    foundation: Foundation
    agent: str
    session: Session
    bind: Bind
    paths: Paths
    layers: Layers
    limits: Limits
    channels: dict[str, Channel]
    ingest: Ingest
    extra_domains: list[str] = Field(default_factory=list)

    @property
    def domains(self) -> tuple[str, ...]:
        return BASE_DOMAINS + tuple(self.extra_domains)

    @model_validator(mode='after')
    def safe_names_and_channels(self):
        if not re.fullmatch(r'[A-Za-z0-9_-]+', self.agent):
            raise ValueError('agent must be a single safe directory name')
        for extra in self.extra_domains:
            if not re.fullmatch(r'[a-z][a-z0-9_]{0,31}', extra) or extra in BASE_DOMAINS:
                raise ValueError(f'extra domain {extra!r} must be a new lower-case name')
        if len(set(self.extra_domains)) != len(self.extra_domains):
            raise ValueError('extra domains must not repeat')
        for name, channel in self.channels.items():
            unknown = [d for d in channel.domain if d not in self.domains]
            if unknown:
                raise ValueError(f'channel {name} names unknown domains {unknown}')
        for name in ('model_report', 'memory', *('tool:' + t for t in self.memory_tools)):
            if name in self.channels and self.channels[name].own:
                raise ValueError(f'{name} must set own: false; its observations are external')
        return self


def load_config(path):
    path = Path(path).resolve()
    config = Config.model_validate(json.loads(path.read_text(encoding='utf-8')))
    for name, value in config.paths.model_dump().items():
        setattr(config.paths, name, str((path.parent / value).resolve()))
    config.foundation.path = str((path.parent / config.foundation.path).resolve())
    config.capture.transcripts = str((path.parent / config.capture.transcripts).resolve())
    if config.backup.default_dir is not None:
        config.backup.default_dir = str((path.parent / config.backup.default_dir).resolve())
    return config

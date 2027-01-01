"""Validated fixture ingress envelope; no capture adapter or transitions."""
from typing import Literal
from pydantic import Field
from .config import Strict


class Source(Strict):
    kind: Literal['self', 'operator', 'resident', 'site', 'subagent', 'unknown', 'system']
    id: str | None = None


class Event(Strict):
    client: str
    conversation: str
    call: str
    part: int = Field(ge=0)


class Request(Strict):
    step: int | None = Field(default=None, ge=0)
    key: str
    channel: str
    source: Source
    event: Event
    status: Literal['generated', 'delivered', 'failed', 'missing_result']
    route: Literal['boundary', 'hook', 'sweep', 'recovered']
    cards: list[str] | None = None

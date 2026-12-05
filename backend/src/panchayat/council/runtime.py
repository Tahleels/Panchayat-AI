"""Per-session runtime objects that must not live in (serializable) ADK session state.

Workflow nodes are plain functions; they find their session's emitter, steering channel, memory and
persona registry through ``runtime(ctx)``, keyed by the ADK session id.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Literal

from google.adk.agents.context import Context

from panchayat.agents.ledger import SessionTelemetry
from panchayat.agents.registry import PersonaRegistry
from panchayat.config import Settings
from panchayat.contracts.council import Blackboard
from panchayat.events.log import Emitter
from panchayat.memory.embeddings import Embedder
from panchayat.memory.long_term import LongTermMemory
from panchayat.memory.short_term import Checkpointer

from .steering import SteeringChannel


@dataclass
class SessionRuntime:
    sid: str
    uid: str
    visibility: Literal["private", "unlisted", "public"]
    settings: Settings
    registry: PersonaRegistry
    emitter: Emitter
    steering: SteeringChannel
    memory: LongTermMemory
    checkpointer: Checkpointer
    embedder: Embedder
    started_monotonic: float = field(default_factory=time.monotonic)
    wall_clock_s: float = 600.0
    persona_vectors: dict[str, list[float]] = field(default_factory=dict)
    scheduled_turns: int = 0
    effective_max_rounds: int | None = None
    telemetry: SessionTelemetry = field(default_factory=SessionTelemetry)
    report: Any = None

    @property
    def elapsed_s(self) -> float:
        return time.monotonic() - self.started_monotonic


_RUNTIMES: dict[str, SessionRuntime] = {}


def register(rt: SessionRuntime) -> None:
    _RUNTIMES[rt.sid] = rt


def unregister(sid: str) -> None:
    _RUNTIMES.pop(sid, None)


def lookup(sid: str) -> SessionRuntime | None:
    return _RUNTIMES.get(sid)


def runtime(ctx: Context) -> SessionRuntime:
    rt = _RUNTIMES.get(ctx.session.id)
    if rt is None:
        raise RuntimeError(f"no runtime registered for session {ctx.session.id}")
    return rt


# ------------------------------------------------------------------ blackboard in session.state

BB_KEY = "bb"


def read_bb(ctx: Context) -> Blackboard:
    return Blackboard.model_validate(ctx.state[BB_KEY])


def write_bb(ctx: Context, bb: Blackboard) -> None:
    """Only called from serialized graph nodes — never from inside a parallel worker item."""
    ctx.state[BB_KEY] = bb.model_dump(mode="json")

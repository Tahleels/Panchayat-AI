"""CouncilEvent: the single envelope every client surface (3D arena, thread, report) is projected from."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from .council import utcnow

EventType = Literal[
    "session.status",
    "memory.recalled",
    "council.assembled",
    "plan.revised",
    "agent.state",
    "turn.completed",
    "claim.verified",
    "edge.created",
    "round.completed",
    "consensus.updated",
    "interjection.received",
    "moderator.question",
    "resilience.updated",
    "report.completed",
    "error",
]

AgentState = Literal["idle", "thinking", "searching", "speaking", "done", "timeout", "superseded"]


class CouncilEvent(BaseModel):
    v: Literal[1] = 1
    sid: str
    seq: int
    ts: datetime = Field(default_factory=utcnow)
    type: EventType
    ephemeral: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)

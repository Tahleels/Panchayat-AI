"""Firestore document models for both memory tiers. See docs/MEMORY_SCHEMA.md for collection layout.

Tier 1 (short-term): ``sessions/{sid}`` + ``turns`` + ``events`` + ``inbox`` subcollections.
Tier 2 (long-term): ``memories/{mid}`` (atomic findings, Mem0-style) and ``precedents/{pid}``
(the debate-synthesis cache). Both carry a 768-d normalized Gemini embedding.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from .arguments import Evidence
from .council import utcnow

Scope = Literal["public", "user"]  # public = shared memory; user = owner's private namespace
Volatility = Literal["stable", "slow", "volatile"]

VOLATILITY_TTL: dict[Volatility, timedelta] = {
    "stable": timedelta(days=365),
    "slow": timedelta(days=90),
    "volatile": timedelta(days=7),
}


class SessionDoc(BaseModel):
    """sessions/{sid} — checkpoint of the live debate (written at every round boundary)."""

    sid: str
    owner_uid: str
    question: str
    visibility: Literal["private", "unlisted", "public"] = "private"
    status: str = "queued"
    round: int = 0
    seq: int = 0  # last event sequence number (single writer: the orchestrator)
    blackboard: dict = Field(default_factory=dict)  # Blackboard.model_dump(mode="json")
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class MemoryRecord(BaseModel):
    """memories/{mid} — one atomic, verified finding. Deduplicated on write (ADD/UPDATE/NOOP)."""

    mid: str
    scope: Scope
    owner_uid: str | None = None  # set when scope == "user"
    text: str
    kind: str
    language: str = "en"
    topic_tags: list[str] = Field(default_factory=list)
    citations: list[Evidence] = Field(default_factory=list)
    confidence: float
    volatility: Volatility = "slow"
    source_sessions: list[str] = Field(default_factory=list)
    hits: int = 0
    created_at: datetime = Field(default_factory=utcnow)
    verified_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime
    embedding: list[float] = Field(default_factory=list, exclude=True)  # stored as a Firestore Vector


class PrecedentDoc(BaseModel):
    """precedents/{pid} — the debate-synthesis cache: one finished council, ready for instant replay."""

    pid: str
    scope: Scope
    owner_uid: str | None = None
    question: str
    proposition: str
    language: str
    dimensions: list[str]
    verdict: str
    executive_summary: str
    confidence: float
    consensus: float
    council: list[str]
    report: dict  # TradeOffReport.model_dump(mode="json")
    memory_ids: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime
    embedding: list[float] = Field(default_factory=list, exclude=True)


MemoryOp = Literal["ADD", "UPDATE", "NOOP"]


class MemoryDecision(BaseModel):
    op: MemoryOp
    candidate_text: str
    target_mid: str | None = None
    similarity: float | None = None

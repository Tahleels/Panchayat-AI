"""The council's argument contract (A2A artifact payload).

Two layers:
* ``*Draft`` models are what an LLM fills via ``output_schema``. They reference evidence only by
  index into the numbered evidence list the server showed them — never by URL.
* The bound models (``Argument``, ``Claim``, ``Evidence``) are what the server stores and streams,
  with citations attached from Google Search grounding metadata.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ClaimKind = Literal["factual", "causal", "predictive", "normative"]
RelationKind = Literal["supports", "rebuts", "qualifies", "questions"]
VerdictKind = Literal["verified", "contested", "unsupported", "unverifiable"]
TurnStatus = Literal["ok", "timeout", "failed", "superseded"]


# ---------------------------------------------------------------- LLM-facing drafts


class CounterTargetDraft(BaseModel):
    target_claim_id: str = Field(description="ID of another agent's claim, exactly as shown in the briefing.")
    relation: RelationKind
    strength: float = Field(ge=0, le=1)
    reason: str = Field(description="One sentence: why this claim supports/rebuts/qualifies the target.")


class ClaimDraft(BaseModel):
    text: str = Field(description="One atomic, checkable statement.")
    kind: ClaimKind
    confidence: float = Field(ge=0, le=1)
    evidence_refs: list[int] = Field(
        default_factory=list, description="Indexes of supporting items in the EVIDENCE list, e.g. [1, 3]."
    )


class ArgumentDraft(BaseModel):
    headline: str = Field(description="The position in at most 140 characters.")
    body: str = Field(description="The argument in 2-5 short paragraphs of markdown.")
    claims: list[ClaimDraft] = Field(min_length=1, max_length=6)
    counter_targets: list[CounterTargetDraft] = Field(default_factory=list, max_length=4)
    stance: dict[str, float] = Field(
        description="Stance per impact dimension of the question, each in [-1, 1] (-1 strongly against)."
    )


class VerdictDraft(BaseModel):
    claim_id: str
    verdict: VerdictKind
    rationale: str
    evidence_refs: list[int] = Field(default_factory=list)


class FactCheckDraft(BaseModel):
    verdicts: list[VerdictDraft]


# ---------------------------------------------------------------- bound (server-side) models


class Evidence(BaseModel):
    """A citation bound from grounding metadata. ``ref`` is the session-global [n] number."""

    ref: int
    url: str
    title: str
    snippet: str | None = None
    support_confidence: float | None = None


class Verification(BaseModel):
    verdict: VerdictKind
    rationale: str
    evidence: list[Evidence] = Field(default_factory=list)
    checked_round: int


class Claim(BaseModel):
    claim_id: str
    agent_id: str
    round: int
    text: str
    kind: ClaimKind
    confidence: float
    evidence: list[Evidence] = Field(default_factory=list)
    verification: Verification | None = None


class CounterTarget(BaseModel):
    source_claim_id: str | None = None
    target_claim_id: str
    target_agent_id: str
    relation: RelationKind
    strength: float
    reason: str


class Argument(BaseModel):
    """One agent turn: the unit shown as a thread card and as a node pulse in the arena."""

    turn_id: str
    agent_id: str
    round: int
    kind: Literal["opening", "rebuttal"]
    status: TurnStatus = "ok"
    headline: str = ""
    body: str = ""
    claims: list[Claim] = Field(default_factory=list)
    counter_targets: list[CounterTarget] = Field(default_factory=list)
    stance: dict[str, float] = Field(default_factory=dict)
    directive: str | None = None  # what the Moderator asked this agent to do this round
    model: str | None = None
    latency_ms: int | None = None

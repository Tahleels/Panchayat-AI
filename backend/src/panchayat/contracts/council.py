"""Planning, seating, steering and blackboard contracts."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from .arguments import Argument, Claim, Evidence


def utcnow() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- warm start (LLM-facing)


class QuestionFrameDraft(BaseModel):
    proposition: str = Field(description="The scenario restated as one testable proposition.")
    language: str = Field(description="BCP-47 code of the user's language, e.g. 'en', 'hi', 'mr'.")
    geography: str | None = None
    horizon: str | None = Field(default=None, description="Time horizon, e.g. '1-3 years'.")
    dimensions: list[str] = Field(
        min_length=3, max_length=6,
        description="Impact dimensions as short snake_case ids, e.g. economic, social, feasibility.",
    )
    sub_questions: list[str] = Field(min_length=2, max_length=6)
    controversy_axes: list[str] = Field(default_factory=list, max_length=4)


class GuestPersonaDraft(BaseModel):
    """A Co-STORM-style perspective generated for this question when the registry has a gap."""

    display_name: str
    expertise: str
    why_needed: str
    dimensions: list[str]


class SeatDraft(BaseModel):
    persona_id: str
    mandate: str = Field(description="The sub-question this seat owns in the debate.")


class CouncilPlanDraft(BaseModel):
    seats: list[SeatDraft]
    guests: list[GuestPersonaDraft] = Field(default_factory=list)
    rationale: str


class ModeratorQuestionDraft(BaseModel):
    """Used when the debate stagnates: a new question grounded in unused evidence."""

    question: str
    evidence_refs: list[int] = Field(default_factory=list)
    addressed_to: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- bound planning models


class QuestionFrame(QuestionFrameDraft):
    question: str


class Seat(BaseModel):
    persona_id: str
    display_name: str
    mandate: str
    cluster: str
    is_guest: bool = False


class SpeakerAssignment(BaseModel):
    """The parallel worker's per-item input: who speaks this round and what they must address."""

    persona_id: str
    round: int
    kind: Literal["opening", "rebuttal"]
    directive: str
    focus_claim_ids: list[str] = Field(default_factory=list)


class Budget(BaseModel):
    max_rounds: int
    speakers_per_round: int
    turn_timeout_s: float
    round_timeout_s: float
    convergence_epsilon: float
    started_at: datetime = Field(default_factory=utcnow)
    wall_clock_s: float = 600.0


# ---------------------------------------------------------------- steering (voice / text barge-in)


class Interjection(BaseModel):
    interjection_id: str
    session_id: str
    text: str
    kind: Literal["constraint", "question", "challenge", "new_angle"] = "constraint"
    urgency: Literal["normal", "redirect"] = "normal"
    target_agent: str | None = None
    language: str | None = None
    source: Literal["voice", "text"] = "voice"
    created_at: datetime = Field(default_factory=utcnow)


# ---------------------------------------------------------------- short-term memory (blackboard)


class RoundSummary(BaseModel):
    round: int
    consensus: float
    delta: float | None
    novelty: float
    speakers: list[str]
    timed_out: list[str] = Field(default_factory=list)
    superseded: list[str] = Field(default_factory=list)
    moderator_note: str = ""


class Blackboard(BaseModel):
    """Live debate working memory, stored in ADK ``session.state['bb']`` and checkpointed to Firestore.

    Parallel branches share session state, so each node reads → mutates → writes the whole board
    only at node boundaries that are serialized by the graph (never from inside a parallel worker).
    """

    session_id: str
    question: str
    frame: QuestionFrame | None = None
    background: str = ""
    seats: list[Seat] = Field(default_factory=list)
    round: int = 0
    turns: dict[str, Argument] = Field(default_factory=dict)
    claims: dict[str, Claim] = Field(default_factory=dict)
    evidence_pool: list[Evidence] = Field(default_factory=list)  # every citation seen, global [n] refs
    cited_refs: list[int] = Field(default_factory=list)  # refs actually used by some claim
    user_constraints: list[Interjection] = Field(default_factory=list)
    rounds: list[RoundSummary] = Field(default_factory=list)
    stance_history: list[dict[str, dict[str, float]]] = Field(default_factory=list)  # per round: agent → dims
    precedent_ids: list[str] = Field(default_factory=list)
    recalled_findings: list[str] = Field(default_factory=list)
    status: Literal["running", "replayed", "completed", "failed"] = "running"

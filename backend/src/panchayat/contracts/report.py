"""Final Trade-Off Report.

The LLM writes the narrative (``TradeOffReportDraft``). Every *number* in the final report — radar
values, consensus, confidence — is computed in code from the blackboard, so scores are reproducible
and can't be invented by the model.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .arguments import Claim, Evidence


class TradeOffDraft(BaseModel):
    dimension: str
    upside: str
    downside: str
    who_benefits: list[str]
    who_bears_cost: list[str]
    claim_ids: list[str] = Field(default_factory=list)


class ScenarioDraft(BaseModel):
    name: str = Field(description="best | base | worst, or a named scenario")
    narrative: str
    triggers: list[str]
    likelihood: float = Field(ge=0, le=1)


class TradeOffReportDraft(BaseModel):
    executive_summary: str
    verdict: str = Field(description="One-paragraph bottom line in the user's language.")
    tradeoffs: list[TradeOffDraft]
    scenarios: list[ScenarioDraft] = Field(min_length=2, max_length=4)
    recommendations: list[str]
    open_questions: list[str]
    minority_report: str | None = Field(
        default=None, description="The strongest dissenting view, attributed to its agent."
    )


class ConfidenceBreakdown(BaseModel):
    evidence_coverage: float = Field(description="Share of factual/causal claims with ≥1 citation.")
    verified_ratio: float = Field(description="Share of fact-checked claims judged 'verified'.")
    agreement: float = Field(description="1 − weighted stance dispersion in the final round.")
    participation: float = Field(description="Share of scheduled turns that completed.")
    overall: float


class RadarAxis(BaseModel):
    dimension: str
    mean_stance: float  # [-1, 1], net assessment across the council
    agreement: float  # [0, 1]
    by_agent: dict[str, float]


class TradeOffReport(TradeOffReportDraft):
    session_id: str
    question: str
    language: str
    confidence: ConfidenceBreakdown
    radar: list[RadarAxis]
    consensus_trajectory: list[float]
    key_claims: list[Claim]
    citations: list[Evidence]
    council: list[str]
    rounds: int

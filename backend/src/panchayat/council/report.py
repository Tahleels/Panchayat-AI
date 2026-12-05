"""Final Trade-Off Report Generator.

The Moderator (reasoning tier) writes the narrative from a compact debate record. Every score is
computed here from the blackboard: radar axes, consensus trajectory and the confidence breakdown. The
report can therefore be audited, and the model can't inflate its own certainty.
"""

from __future__ import annotations

from typing import Any

from google.adk.agents.context import Context

from panchayat.agents.models import resolve_model
from panchayat.agents.prompts import REPORT_TASK
from panchayat.agents.turns import structured_only
from panchayat.contracts.council import Blackboard
from panchayat.contracts.report import (
    ConfidenceBreakdown,
    RadarAxis,
    TradeOffReport,
    TradeOffReportDraft,
)

from .briefing import compile_debate_record
from .consensus import agent_weights, current_stances, dimension_agreement
from .runtime import read_bb, runtime, write_bb

WEIGHTS = {"evidence_coverage": 0.35, "verified_ratio": 0.25, "agreement": 0.25, "participation": 0.15}


def compute_confidence(bb: Blackboard, scheduled_turns: int) -> ConfidenceBreakdown:
    empirical = [c for c in bb.claims.values() if c.kind in ("factual", "causal")]
    coverage = sum(bool(c.evidence) for c in empirical) / len(empirical) if empirical else 0.0
    checked = [c for c in bb.claims.values() if c.verification]
    verified = sum(c.verification.verdict == "verified" for c in checked) / len(checked) if checked else 0.0
    agreement = bb.rounds[-1].consensus if bb.rounds else 0.0
    ok = sum(t.status == "ok" for t in bb.turns.values())
    participation = ok / scheduled_turns if scheduled_turns else 0.0
    parts = {"evidence_coverage": coverage, "verified_ratio": verified, "agreement": agreement,
             "participation": min(1.0, participation)}
    overall = sum(WEIGHTS[k] * v for k, v in parts.items())
    return ConfidenceBreakdown(**{k: round(v, 3) for k, v in parts.items()}, overall=round(overall, 3))


def compute_radar(bb: Blackboard) -> list[RadarAxis]:
    assert bb.frame is not None
    stances, weights = current_stances(bb), agent_weights(bb)
    axes = []
    for d in bb.frame.dimensions:
        mean, agreement = dimension_agreement(stances, weights, d)
        axes.append(RadarAxis(dimension=d, mean_stance=round(mean, 3), agreement=round(agreement, 3),
                              by_agent={a: round(s[d], 3) for a, s in stances.items() if d in s}))
    return axes


def assemble_report(bb: Blackboard, draft: TradeOffReportDraft, scheduled_turns: int) -> TradeOffReport:
    assert bb.frame is not None
    known = set(bb.claims)
    for t in draft.tradeoffs:  # drop hallucinated claim references
        t.claim_ids = [c for c in t.claim_ids if c in known]
    verified = sorted(
        (c for c in bb.claims.values() if c.verification and c.verification.verdict == "verified"),
        key=lambda c: -c.confidence,
    )
    cited = set(bb.cited_refs) | {e.ref for c in bb.claims.values() if c.verification for e in c.verification.evidence}
    return TradeOffReport(
        **draft.model_dump(),
        session_id=bb.session_id,
        question=bb.question,
        language=bb.frame.language,
        confidence=compute_confidence(bb, scheduled_turns),
        radar=compute_radar(bb),
        consensus_trajectory=[r.consensus for r in bb.rounds],
        key_claims=verified[:8],
        citations=[e for e in bb.evidence_pool if e.ref in cited],
        council=[s.persona_id for s in bb.seats],
        rounds=len(bb.rounds),
    )


async def report_node(ctx: Context, node_input: Any) -> dict[str, Any]:
    rt = runtime(ctx)
    bb = read_bb(ctx)
    await rt.emitter.emit("session.status", status="running", phase="synthesizing")
    draft = await structured_only(
        ctx, name="trade_off_report", system=REPORT_TASK + "\nAgent id: moderator",
        task=compile_debate_record(bb), schema=TradeOffReportDraft,
        model=resolve_model("reasoning", rt.settings),
    )
    report = assemble_report(bb, draft, rt.scheduled_turns)
    bb.status = "completed"
    write_bb(ctx, bb)
    rt.report = report
    await rt.emitter.emit("resilience.updated", **rt.telemetry.to_payload())
    await rt.emitter.emit("report.completed", report=report.model_dump(mode="json"))
    return {"confidence": report.confidence.overall}


async def commit_memory_node(ctx: Context, node_input: Any) -> dict[str, Any]:
    rt = runtime(ctx)
    bb = read_bb(ctx)
    result = await rt.memory.commit(bb, rt.report, uid=rt.uid, visibility=rt.visibility)
    await rt.checkpointer.save(bb, seq=0, status="completed")
    await rt.emitter.emit("session.status", status="completed",
                          memory={"committed": result.committed, "reason": result.reason,
                                  "ops": [d.op for d in result.decisions]})
    return {"committed": result.committed}

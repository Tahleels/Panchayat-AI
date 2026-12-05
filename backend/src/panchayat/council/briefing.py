"""Context compiler: each agent gets a compact, role-specific briefing built from the blackboard and
never the raw transcript. Together with ``include_contents='none'``, this keeps per-turn input
tokens roughly constant as the debate grows."""

from __future__ import annotations

from panchayat.contracts.arguments import Claim, Evidence
from panchayat.contracts.council import Blackboard, Seat, SpeakerAssignment

from .citations import evidence_block

MAX_CLAIMS_IN_BRIEFING = 12
MAX_POOL_EVIDENCE = 16
BACKGROUND_CHARS = 1800


def _claim_line(c: Claim) -> str:
    verdict = f", fact-check: {c.verification.verdict}" if c.verification else ""
    cites = f", cites {[e.ref for e in c.evidence]}" if c.evidence else ", uncited"
    return f"- [{c.claim_id}] ({c.agent_id}, {c.kind}, conf {c.confidence:.2f}{cites}{verdict}) {c.text}"


def claims_on_table(bb: Blackboard, a: SpeakerAssignment) -> list[Claim]:
    """Focus claims first, then the latest round's claims by others, newest first, capped."""
    focus = [bb.claims[c] for c in a.focus_claim_ids if c in bb.claims]
    others = sorted(
        (c for c in bb.claims.values() if c.agent_id != a.persona_id and c.claim_id not in a.focus_claim_ids),
        key=lambda c: (-c.round, -c.confidence),
    )
    return (focus + others)[:MAX_CLAIMS_IN_BRIEFING]


def evidence_for_briefing(bb: Blackboard, limit: int = MAX_POOL_EVIDENCE) -> list[Evidence]:
    """Slice of the shared Evidence Pool shown to specialists in pooled-reasoning mode."""
    if not bb.evidence_pool:
        return []
    return bb.evidence_pool[-limit:]


def compile_briefing(bb: Blackboard, seat: Seat, a: SpeakerAssignment, *, include_pool: bool = True) -> str:
    f = bb.frame
    assert f is not None
    lines = [
        f"QUESTION: {bb.question}",
        f"PROPOSITION: {f.proposition}",
        f"DIMENSIONS: {', '.join(f.dimensions)}",
        f"SCOPE: {f.geography or 'unspecified'} | horizon {f.horizon or 'unspecified'}",
        f"YOUR MANDATE: {seat.mandate}",
        f"ROUND: {a.round} ({a.kind})",
        f"DIRECTIVE: {a.directive}",
    ]
    if bb.user_constraints:
        lines.append("USER CONSTRAINTS (the human in the council; you MUST take these into account):")
        lines += [f"- {u.text}" for u in bb.user_constraints[-5:]]
    if a.kind == "opening" and bb.background:
        lines.append(f"<background>\n{bb.background[:BACKGROUND_CHARS]}\n</background>")
    if bb.recalled_findings:
        lines.append("PRIOR COUNCIL FINDINGS (from earlier debates; re-verify anything time-sensitive):")
        lines += [f"- {t}" for t in bb.recalled_findings[:5]]
    if bb.rounds:
        r = bb.rounds[-1]
        lines.append(f"STATE OF DEBATE: consensus {r.consensus:.2f}. {r.moderator_note}".strip())
    if include_pool and bb.evidence_pool:
        pool = evidence_for_briefing(bb)
        lines.append(f"EVIDENCE POOL (cite these [n] numbers in evidence_refs):\n<evidence>\n{evidence_block(pool)}\n</evidence>")
    table = claims_on_table(bb, a)
    if table:
        lines.append("CLAIMS ON THE TABLE (reference these IDs in counter_targets):")
        lines += [_claim_line(c) for c in table]
    return "\n".join(lines)


def compile_debate_record(bb: Blackboard, max_turns: int = 30) -> str:
    """Compact record for the report generator: summaries + headlines + claims with verdicts."""
    f = bb.frame
    out = [
        f"QUESTION: {bb.question}",
        f"PROPOSITION: {f.proposition if f else ''}",
        f"DIMENSIONS: {', '.join(f.dimensions) if f else ''}",
        f"LANGUAGE: {f.language if f else 'en'}",
    ]
    if bb.user_constraints:
        out.append("USER CONSTRAINTS: " + " | ".join(u.text for u in bb.user_constraints))
    for r in bb.rounds:
        out.append(f"ROUND {r.round}: consensus {r.consensus:.2f}; {r.moderator_note}")
    turns = sorted((t for t in bb.turns.values() if t.status == "ok"), key=lambda t: (t.round, t.agent_id))
    for t in turns[-max_turns:]:
        out.append(f"\n## {t.agent_id} (round {t.round}): {t.headline}")
        out.append("stance: " + ", ".join(f"{k}={v:+.2f}" for k, v in t.stance.items()))
        for c in t.claims:
            live = bb.claims.get(c.claim_id, c)
            out.append(_claim_line(live))
    return "\n".join(out)

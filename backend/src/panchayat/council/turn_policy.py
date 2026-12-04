"""Turn-management policy, adapted from Co-STORM's discourse manager.

Co-STORM decides *who speaks next* (expert, moderator, or user) instead of letting everyone talk every
turn, and has the moderator inject new questions from unused retrieved information when the conversation
stalls. We do the same per round:

1. **Score each speaker seat** by obligation and value: rebuttals aimed at its claims, fact-check flags
   on its claims, user interjections that target it or its dimensions, how long it has been silent,
   minus a repetition penalty when its last turn added nothing new.
2. **Pick the top-k** (``speakers_per_round``). That keeps tokens per round flat no matter how big the
   council is.
3. **Stagnation detection.** When the share of genuinely new claims falls below a threshold, the
   Moderator asks a new question grounded in evidence nobody has cited yet.
4. **Anti-groupthink.** When consensus is high, the Skeptic is obliged to attack the strongest claim.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from panchayat.agents.registry import PersonaRegistry
from panchayat.contracts.arguments import Claim, Evidence
from panchayat.contracts.council import Blackboard, Interjection, SpeakerAssignment

NEAR_DUPLICATE_JACCARD = 0.6
STAGNATION_NOVELTY = 0.35
GROUPTHINK_CONSENSUS = 0.75
NON_SPEAKERS = {"moderator", "fact_checker"}


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"\w+", text.lower()) if len(t) > 2}


def jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0


def is_repetition(claim: Claim, earlier: list[Claim]) -> bool:
    return any(jaccard(claim.text, e.text) >= NEAR_DUPLICATE_JACCARD for e in earlier)


def round_novelty(bb: Blackboard, round_: int) -> float:
    """Share of this round's claims that aren't near-duplicates of any earlier claim."""
    now = [c for c in bb.claims.values() if c.round == round_]
    earlier = [c for c in bb.claims.values() if c.round < round_]
    if not now:
        return 0.0
    return sum(not is_repetition(c, earlier) for c in now) / len(now)


def unused_evidence(bb: Blackboard, limit: int = 8) -> list[Evidence]:
    cited = set(bb.cited_refs)
    return [e for e in bb.evidence_pool if e.ref not in cited][:limit]


@dataclass
class SeatScore:
    persona_id: str
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    focus_claim_ids: list[str] = field(default_factory=list)


def _relevant(interjection: Interjection, words: set[str]) -> bool:
    return bool(_tokens(interjection.text) & words)


def select_speakers(
    bb: Blackboard,
    registry: PersonaRegistry,
    *,
    k: int,
    next_round: int,
    consensus_score: float,
    new_interjections: list[Interjection],
    moderator_question: str | None = None,
    moderator_addressees: list[str] | None = None,
) -> list[SpeakerAssignment]:
    last = next_round - 1
    seats = [s for s in bb.seats if s.persona_id not in NON_SPEAKERS]
    scores = {s.persona_id: SeatScore(s.persona_id) for s in seats}

    # 1. Obligations from the debate graph: rebuttals/questions aimed at a seat's claims.
    for turn in bb.turns.values():
        if turn.round != last or turn.status != "ok":
            continue
        for ct in turn.counter_targets:
            if ct.relation in ("rebuts", "questions") and ct.target_agent_id in scores:
                sc = scores[ct.target_agent_id]
                if len(sc.focus_claim_ids) < 3:
                    sc.score += 2.0 * ct.strength + 1.0
                    sc.focus_claim_ids.append(ct.target_claim_id)
                    sc.reasons.append(f"respond to {turn.agent_id}'s {ct.relation.rstrip('s')} of [{ct.target_claim_id}]")

    # 2. Fact-check flags on a seat's claims.
    for c in bb.claims.values():
        if c.verification and c.verification.verdict in ("contested", "unsupported") and c.agent_id in scores:
            sc = scores[c.agent_id]
            sc.score += 1.5
            if c.claim_id not in sc.focus_claim_ids:
                sc.focus_claim_ids.append(c.claim_id)
            sc.reasons.append(f"defend or revise [{c.claim_id}] (fact-check: {c.verification.verdict})")

    # 3. User steering: direct targets dominate; topical relevance adds weight.
    for ij in new_interjections:
        for pid, sc in scores.items():
            spec = registry.get(pid)
            if ij.target_agent == pid:
                sc.score += 5.0
                sc.reasons.append("the user addressed you directly")
            elif _relevant(ij, _tokens(" ".join([spec.summary, *spec.tags, *spec.dimensions]))):
                sc.score += 1.5

    # 4. Silence bonus / repetition and monopoly penalties.
    spoke_rounds: dict[str, list[int]] = {}
    for t in bb.turns.values():
        if t.status == "ok":
            spoke_rounds.setdefault(t.agent_id, []).append(t.round)
    for pid, sc in scores.items():
        rounds = sorted(spoke_rounds.get(pid, []))
        silent_for = next_round - (rounds[-1] + 1) if rounds else next_round
        sc.score += 0.75 * silent_for
        last_claims = [c for c in bb.claims.values() if c.agent_id == pid and c.round == (rounds[-1] if rounds else -1)]
        earlier = [c for c in bb.claims.values() if c.round < (rounds[-1] if rounds else 0) and c.agent_id != pid]
        if last_claims and all(is_repetition(c, earlier) for c in last_claims):
            sc.score -= 2.0
            sc.reasons.append("bring NEW evidence; your last turn repeated earlier points")
        if len(rounds) >= 2 and rounds[-2:] == [last - 1, last] and not sc.focus_claim_ids:
            sc.score -= 1.0

    # 5. Anti-groupthink obligation for the Skeptic.
    if consensus_score >= GROUPTHINK_CONSENSUS and "skeptic" in scores:
        strongest = max(bb.claims.values(), key=lambda c: c.confidence, default=None)
        scores["skeptic"].score += 3.0
        if strongest:
            scores["skeptic"].focus_claim_ids.insert(0, strongest.claim_id)
            scores["skeptic"].reasons.insert(0, f"the council is converging; attack the strongest claim [{strongest.claim_id}]")

    # 6. Moderator question addressees get priority.
    for pid in moderator_addressees or []:
        if pid in scores:
            scores[pid].score += 2.5

    ranked = sorted(scores.values(), key=lambda s: (-s.score, s.persona_id))[:k]
    assignments = []
    for sc in ranked:
        parts = list(dict.fromkeys(sc.reasons)) or ["advance the debate with new evidence on your mandate"]
        if moderator_question:
            parts.append(f"answer the Moderator's question: {moderator_question}")
        assignments.append(SpeakerAssignment(
            persona_id=sc.persona_id,
            round=next_round,
            kind="rebuttal",
            directive="; ".join(parts),
            focus_claim_ids=sc.focus_claim_ids,
        ))
    return assignments

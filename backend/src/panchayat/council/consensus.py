"""Consensus maths. Pure functions over the blackboard; every gauge in the UI comes from here."""

from __future__ import annotations

import math

from panchayat.contracts.council import Blackboard

Stances = dict[str, dict[str, float]]  # agent → dimension → [-1, 1]


def current_stances(bb: Blackboard) -> Stances:
    """Latest stance of every agent: a silent agent keeps their last stated position."""
    latest: Stances = {}
    for turn in sorted(bb.turns.values(), key=lambda t: t.round):
        if turn.status == "ok" and turn.stance:
            latest[turn.agent_id] = dict(turn.stance)
    return latest


def agent_weights(bb: Blackboard) -> dict[str, float]:
    """Weight = mean claim confidence × (0.5 + 0.5 × verified share). Unchecked claims count half."""
    weights: dict[str, float] = {}
    by_agent: dict[str, list] = {}
    for c in bb.claims.values():
        by_agent.setdefault(c.agent_id, []).append(c)
    for agent, claims in by_agent.items():
        conf = sum(c.confidence for c in claims) / len(claims)
        checked = [c for c in claims if c.verification]
        verified = (
            sum(c.verification.verdict == "verified" for c in checked) / len(checked) if checked else 0.5
        )
        weights[agent] = max(0.05, conf * (0.5 + 0.5 * verified))
    return weights


def dimension_agreement(stances: Stances, weights: dict[str, float], dimension: str) -> tuple[float, float]:
    """Return (weighted mean, agreement) for one dimension. Agreement = 1 − weighted std (std ≤ 1 on [-1,1])."""
    pts = [(s[dimension], weights.get(a, 0.5)) for a, s in stances.items() if dimension in s]
    if not pts:
        return 0.0, 0.0
    wsum = sum(w for _, w in pts)
    mean = sum(v * w for v, w in pts) / wsum
    var = sum(w * (v - mean) ** 2 for v, w in pts) / wsum
    return mean, max(0.0, 1.0 - min(1.0, math.sqrt(var)))


def consensus(bb: Blackboard, dimensions: list[str]) -> tuple[float, dict[str, tuple[float, float]]]:
    stances = current_stances(bb)
    weights = agent_weights(bb)
    per_dim = {d: dimension_agreement(stances, weights, d) for d in dimensions}
    score = sum(a for _, a in per_dim.values()) / len(per_dim) if per_dim else 0.0
    return score, per_dim


def stance_delta(prev: Stances, cur: Stances, dimensions: list[str]) -> float:
    """Mean absolute movement of the council's average position between rounds."""
    def means(st: Stances) -> dict[str, float]:
        out = {}
        for d in dimensions:
            vals = [s[d] for s in st.values() if d in s]
            out[d] = sum(vals) / len(vals) if vals else 0.0
        return out

    a, b = means(prev), means(cur)
    return sum(abs(a[d] - b[d]) for d in dimensions) / len(dimensions) if dimensions else 0.0

"""Fact-check node: ingests the round that just finished, then verifies its riskiest claims.

Runs once per round, after every parallel specialist round, as a serialized graph node, so it is the
safe place to write the round into the blackboard.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from google.adk.agents.context import Context

from panchayat.agents.models import resolve_model
from panchayat.agents.prompts import FACT_CHECK_TASK, persona_header
from panchayat.agents.turns import grounded_structured
from panchayat.contracts.arguments import Claim, Evidence, FactCheckDraft, Verification
from panchayat.contracts.council import Blackboard

from .citations import CitationRegistry
from .cluster import ingest_round
from .runtime import read_bb, runtime, write_bb

log = logging.getLogger(__name__)
MAX_CHECKS_PER_ROUND = 5


def select_claims_to_check(bb: Blackboard, round_: int) -> list[Claim]:
    """Riskiest first: rebutted claims, then confident-but-uncited, then confident cited factual claims."""
    rebutted = {
        ct.target_claim_id for t in bb.turns.values() if t.round == round_
        for ct in t.counter_targets if ct.relation == "rebuts"
    }
    pool = [
        c for c in bb.claims.values()
        if c.kind in ("factual", "causal") and c.verification is None and (c.round == round_ or c.claim_id in rebutted)
    ]

    def risk(c: Claim) -> tuple:
        return (c.claim_id in rebutted, not c.evidence and c.confidence > 0.4, c.confidence)

    return sorted(pool, key=risk, reverse=True)[:MAX_CHECKS_PER_ROUND]


async def fact_check_node(ctx: Context, node_input: Any) -> dict[str, Any]:
    rt = runtime(ctx)
    bb = read_bb(ctx)
    results = node_input if isinstance(node_input, list) else []
    round_ = results[0]["assignment"]["round"] if results else bb.round

    # 1. Ingest the round (serialized write point).
    args, edges = ingest_round(bb, results)
    for arg in args:
        await rt.emitter.emit("turn.completed", turn=arg.model_dump(mode="json"))
    for e in edges:
        await rt.emitter.emit("edge.created", **e.model_dump(mode="json"))

    # 2. Verify the riskiest claims with fresh grounding.
    to_check = select_claims_to_check(bb, round_)
    verdicts = 0
    if to_check:
        persona = rt.registry.get("fact_checker")
        briefing = "CLAIMS TO CHECK:\n" + "\n".join(f"- [{c.claim_id}] {c.text}" for c in to_check)
        try:
            async with asyncio.timeout(rt.settings.turn_timeout_s):
                turn = await grounded_structured(
                    ctx, name=f"fact_checker_r{round_}",
                    system=persona_header(persona, bb.frame.language if bb.frame else "en") + "\n" + FACT_CHECK_TASK,
                    briefing=briefing, schema=FactCheckDraft,
                    research_model=resolve_model("fast", rt.settings),
                    formalize_model=resolve_model("structured", rt.settings),
                )
            mapping = CitationRegistry(bb.evidence_pool).register(
                [Evidence.model_validate(e.model_dump()) for e in turn.evidence]
            )
            checkable = {c.claim_id for c in to_check}
            for v in turn.draft.verdicts:
                if v.claim_id not in checkable:
                    continue
                claim = bb.claims[v.claim_id]
                claim.verification = Verification(
                    verdict=v.verdict, rationale=v.rationale,
                    evidence=CitationRegistry.bind(v.evidence_refs, mapping), checked_round=round_,
                )
                verdicts += 1
                await rt.emitter.emit("claim.verified", claim_id=claim.claim_id, agent_id=claim.agent_id,
                                      **claim.verification.model_dump(mode="json"))
        except TimeoutError:
            await rt.emitter.emit("error", scope="phase", phase="fact_check", message="fact-check timed out")
        except Exception as exc:
            log.exception("fact-check failed")
            await rt.emitter.emit("error", scope="phase", phase="fact_check", message=type(exc).__name__)

    write_bb(ctx, bb)
    return {"round": round_, "turns": len(args), "verdicts": verdicts}

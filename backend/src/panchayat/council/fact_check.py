"""Fact-check node: ingests the round that just finished, then verifies its riskiest claims.

Runs once per round, after every parallel specialist round, as a serialized graph node, so it is the
safe place to write the round into the blackboard.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from google.adk.agents.context import Context

from panchayat.agents.models import has_search_capacity, is_overloaded, is_quota_error, resolve_model
from panchayat.agents.prompts import FACT_CHECK_TASK, persona_header
from panchayat.agents.turns import grounded_structured, pooled_structured
from panchayat.contracts.arguments import Claim, Evidence, FactCheckDraft, Verification
from panchayat.contracts.council import Blackboard

from .briefing import evidence_for_briefing
from .citations import CitationRegistry, evidence_block
from .cluster import ingest_round
from .retrieval import retrieve_fallback_evidence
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
        lang = bb.frame.language if bb.frame else "en"
        briefing = "CLAIMS TO CHECK:\n" + "\n".join(f"- [{c.claim_id}] {c.text}" for c in to_check)
        try:
            async with asyncio.timeout(rt.settings.turn_timeout_s):
                turn = None
                if has_search_capacity(rt.settings):
                    try:
                        turn = await grounded_structured(
                            ctx,
                            name=f"fact_checker_r{round_}",
                            system=persona_header(persona, lang) + "\n" + FACT_CHECK_TASK,
                            briefing=briefing,
                            schema=FactCheckDraft,
                            research_model=resolve_model("fast", rt.settings),
                            formalize_model=resolve_model("structured", rt.settings),
                        )
                    except Exception as exc:
                        if not (is_quota_error(exc) or is_overloaded(exc)) or rt.settings.fake_llm:
                            raise
                        log.warning("fact-check search failed (%s); falling back to keyless + pool", exc)
                if turn is None:
                    fb_ev, fb_sources = (
                        ([], []) if rt.settings.fake_llm else await retrieve_fallback_evidence(bb.question, max_results=5)
                    )
                    for s_name in fb_sources:
                        rt.telemetry.record_source(s_name)
                    pool_ev = fb_ev or evidence_for_briefing(bb, limit=8)
                    pooled_briefing = f"{briefing}\n\nEVIDENCE POOL:\n<evidence>\n{evidence_block(pool_ev)}\n</evidence>"
                    turn = await pooled_structured(
                        ctx,
                        name=f"fact_checker_r{round_}",
                        system=persona_header(persona, lang) + "\n" + FACT_CHECK_TASK,
                        briefing=pooled_briefing,
                        pool_evidence=pool_ev,
                        schema=FactCheckDraft,
                        model=resolve_model("structured", rt.settings),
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
    await rt.emitter.emit("resilience.updated", **rt.telemetry.to_payload())
    return {"round": round_, "turns": len(args), "verdicts": verdicts}

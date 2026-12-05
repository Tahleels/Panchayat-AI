"""Specialist Council Cluster: one round of parallel specialist turns.

``speak`` is the per-item function of an ADK parallel worker node: the Moderator emits a list of
``SpeakerAssignment``s and ADK runs one ``speak`` per item concurrently (bounded by
``max_parallel_workers``), so a round takes as long as its slowest *non-timed-out* turn.

Isolation rules:
* Each turn has its own deadline (``turn_timeout_s``) and its own barge-in scope. A slow, failing or
  superseded agent produces a status record and never blocks or fails the round.
* Items only **read** the blackboard. All writes happen afterwards in ``ingest_round`` (called from
  the serialized fact-check node), because ADK parallel branches share ``session.state``.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from google.adk.agents.context import Context

from panchayat.agents.models import has_search_capacity, resolve_model
from panchayat.agents.prompts import persona_header
from panchayat.agents.turns import grounded_structured, pooled_structured
from panchayat.contracts.arguments import (
    Argument,
    ArgumentDraft,
    Claim,
    CounterTarget,
    Evidence,
)
from panchayat.contracts.council import Blackboard, SpeakerAssignment

from .briefing import compile_briefing, evidence_for_briefing
from .citations import CitationRegistry
from .runtime import read_bb, runtime
from .steering import Superseded

log = logging.getLogger(__name__)


def claim_id(agent_id: str, round_: int, i: int) -> str:
    return f"c-{agent_id}-{round_}-{i}"


async def speak(ctx: Context, node_input: dict[str, Any]) -> dict[str, Any]:
    rt = runtime(ctx)
    a = SpeakerAssignment.model_validate(node_input)
    bb = read_bb(ctx)
    seat = next(s for s in bb.seats if s.persona_id == a.persona_id)
    persona = rt.registry.get(a.persona_id)
    language = bb.frame.language if bb.frame else "en"
    use_pool = rt.settings.shared_evidence_pool and (bool(bb.evidence_pool) or not has_search_capacity(rt.settings))
    briefing = compile_briefing(bb, seat, a, include_pool=use_pool)

    await rt.emitter.emit("agent.state", agent_id=a.persona_id, state="thinking", round=a.round)
    result: dict[str, Any] = {"assignment": a.model_dump(), "status": "ok"}
    try:
        async with rt.steering.turn_scope():
            async with asyncio.timeout(rt.settings.turn_timeout_s):
                if use_pool:
                    pool_slice = evidence_for_briefing(bb)
                    turn = await pooled_structured(
                        ctx,
                        name=f"{a.persona_id}_r{a.round}",
                        system=persona_header(persona, language),
                        briefing=briefing,
                        pool_evidence=pool_slice,
                        schema=ArgumentDraft,
                        model=resolve_model("structured", rt.settings),
                    )
                    if persona.grounded:
                        rt.telemetry.record_saved_call(1)
                else:
                    turn = await grounded_structured(
                        ctx,
                        name=f"{a.persona_id}_r{a.round}",
                        system=persona_header(persona, language),
                        briefing=briefing,
                        schema=ArgumentDraft,
                        research_model=resolve_model(persona.model_tier, rt.settings),
                        formalize_model=resolve_model("structured", rt.settings),
                        grounded=persona.grounded,
                    )
        result |= {
            "draft": turn.draft.model_dump(),
            "evidence": [e.model_dump() for e in turn.evidence],
            "model": turn.model,
            "latency_ms": turn.latency_ms,
        }
        state = "done"
    except TimeoutError:
        result["status"], state = "timeout", "timeout"
    except Superseded:
        result["status"], state = "superseded", "superseded"
    except Exception as exc:
        log.exception("turn failed: %s r%s", a.persona_id, a.round)
        result |= {"status": "failed", "error": type(exc).__name__}
        state = "timeout"
    await rt.emitter.emit("agent.state", agent_id=a.persona_id, state=state, round=a.round)
    return result


def ingest_round(bb: Blackboard, results: list[dict[str, Any]]) -> tuple[list[Argument], list[CounterTarget]]:
    """Bind citations, mint claim IDs, validate counter-targets, and write the round into the blackboard.

    Returns (new arguments, new debate-graph edges) for event emission.
    """
    citations = CitationRegistry(bb.evidence_pool)
    known_claims = dict(bb.claims)  # counter-targets may only reference claims that existed before
    args: list[Argument] = []
    edges: list[CounterTarget] = []

    for r in results:
        a = SpeakerAssignment.model_validate(r["assignment"])
        turn_id = f"{bb.session_id}:{a.round}:{a.persona_id}"
        if r["status"] != "ok":
            arg = Argument(turn_id=turn_id, agent_id=a.persona_id, round=a.round, kind=a.kind,
                           status=r["status"], directive=a.directive)
            bb.turns[turn_id] = arg
            args.append(arg)
            continue

        draft = ArgumentDraft.model_validate(r["draft"])
        mapping = citations.register([Evidence.model_validate(e) for e in r.get("evidence", [])])
        claims: list[Claim] = []
        for i, cd in enumerate(draft.claims):
            ev = CitationRegistry.bind(cd.evidence_refs, mapping)
            conf = cd.confidence if ev or cd.kind in ("normative", "predictive") else min(cd.confidence, 0.5)
            claims.append(Claim(
                claim_id=claim_id(a.persona_id, a.round, i), agent_id=a.persona_id, round=a.round,
                text=cd.text, kind=cd.kind, confidence=conf, evidence=ev,
            ))
            bb.cited_refs.extend(e.ref for e in ev if e.ref not in bb.cited_refs)

        targets: list[CounterTarget] = []
        for ct in draft.counter_targets:
            target = known_claims.get(ct.target_claim_id)
            if target is None or target.agent_id == a.persona_id:
                continue  # hallucinated or self-referencing target: dropped, never trusted
            targets.append(CounterTarget(
                source_claim_id=claims[0].claim_id if claims else None,
                target_claim_id=target.claim_id, target_agent_id=target.agent_id,
                relation=ct.relation, strength=ct.strength, reason=ct.reason,
            ))

        given = draft.stance_map()
        dims = bb.frame.dimensions if bb.frame else list(given)
        stance = {d: max(-1.0, min(1.0, float(given.get(d, 0.0)))) for d in dims}
        arg = Argument(
            turn_id=turn_id, agent_id=a.persona_id, round=a.round, kind=a.kind, status="ok",
            headline=draft.headline[:140], body=draft.body, claims=claims, counter_targets=targets,
            stance=stance, directive=a.directive, model=r.get("model"), latency_ms=r.get("latency_ms"),
        )
        bb.turns[turn_id] = arg
        for c in claims:
            bb.claims[c.claim_id] = c
        args.append(arg)
        edges.extend(targets)
    return args, edges

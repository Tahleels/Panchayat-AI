"""The Moderator: the graph nodes that own the debate's control flow.

recall       Tier-2 memory lookup. Near-duplicate fresh precedent → instant replay route.
warm_start   Co-STORM warm start: grounded background research builds a shared briefing and an
             evidence pool (later mined for unused evidence), then frames the question.
plan_council Router: embedding retrieval over AgentCard skills + MMR diversity → LLM seat picker →
             hard constraints in code (process seats, dimension coverage, caps, guest experts).
moderate     Runs after every round: drains user interjections into the blackboard, updates
             consensus, checkpoints, detects stagnation, enforces budgets, and either routes to
             another rebuttal round (with turn-policy assignments) or to synthesis.
"""

from __future__ import annotations

import logging
from typing import Any

from google.adk.agents.context import Context

from panchayat.agents.ledger import get_ledger
from panchayat.agents.models import (
    has_search_capacity,
    is_overloaded,
    is_quota_error,
    resolve_model,
)
from panchayat.agents.prompts import (
    FRAME_TASK,
    MODERATOR_QUESTION_TASK,
    PLAN_TASK,
    WARM_START_RESEARCH,
)
from panchayat.agents.registry import PROCESS_SEATS, PersonaSpec
from panchayat.agents.turns import grounded_text, structured_only
from panchayat.contracts.arguments import Evidence
from panchayat.contracts.council import (
    Blackboard,
    CouncilPlanDraft,
    Interjection,
    ModeratorQuestionDraft,
    QuestionFrame,
    QuestionFrameDraft,
    RoundSummary,
    Seat,
    SpeakerAssignment,
)
from panchayat.memory.embeddings import cosine

from .citations import CitationRegistry, evidence_block
from .consensus import consensus, current_stances, stance_delta
from .retrieval import retrieve_fallback_evidence
from .runtime import BB_KEY, read_bb, runtime, write_bb
from .turn_policy import STAGNATION_NOVELTY, round_novelty, select_speakers, unused_evidence

log = logging.getLogger(__name__)
ROUTER_CANDIDATES = 10
MMR_LAMBDA = 0.7


# ====================================================================== recall


async def recall_node(ctx: Context) -> Any:
    rt = runtime(ctx)
    question: str = ctx.state["question"]
    bb = Blackboard(session_id=rt.sid, question=question)
    await rt.emitter.emit("session.status", status="running", phase="recall")

    recalled = await rt.memory.recall(question, rt.uid)
    if recalled.replayable(rt.settings.precedent_replay_similarity) and not ctx.state.get("force_fresh"):
        bb.status = "replayed"
        bb.precedent_ids = [recalled.precedent["pid"]]  # type: ignore[index]
        write_bb(ctx, bb)
        ctx.route = "replay"
        return {"precedent": recalled.precedent, "similarity": recalled.precedent_similarity}

    bb.recalled_findings = [f["text"] for f in recalled.findings]
    if recalled.precedent:
        bb.precedent_ids = [recalled.precedent["pid"]]
    write_bb(ctx, bb)
    await rt.emitter.emit(
        "memory.recalled",
        findings=[{"text": f["text"], "similarity": round(f["similarity"], 3), "mid": f["mid"]}
                  for f in recalled.findings],
        precedent=({"pid": recalled.precedent["pid"], "question": recalled.precedent["question"],
                    "similarity": round(recalled.precedent_similarity, 3)} if recalled.precedent else None),
    )
    ctx.route = "fresh"
    return {"findings": len(recalled.findings)}


async def replay_node(ctx: Context, node_input: dict[str, Any]) -> dict[str, Any]:
    rt = runtime(ctx)
    precedent = node_input["precedent"]
    await rt.emitter.emit("report.completed", report=precedent["report"], replayed_from=precedent["pid"],
                          similarity=node_input["similarity"])
    await rt.emitter.emit("session.status", status="replayed", precedent=precedent["pid"])
    return {"replayed": precedent["pid"]}


# ====================================================================== warm start (Co-STORM)


async def warm_start_node(ctx: Context) -> dict[str, Any]:
    rt = runtime(ctx)
    bb = read_bb(ctx)
    await rt.emitter.emit("session.status", status="running", phase="warm_start")

    ledger = get_ledger(rt.settings.effective_cache_db_path())
    background = ""
    evidence: list[Evidence] = []

    cached = None
    if not rt.settings.fake_llm and not ctx.state.get("force_fresh"):
        cached = ledger.get_evidence(bb.question)

    if cached is not None:
        background, raw_ev, src = cached
        evidence = [Evidence.model_validate(e) for e in raw_ev]
        rt.telemetry.record_cache_hit(1)
        rt.telemetry.record_saved_call(1)
        rt.telemetry.record_source(src or "cache")
    else:
        if has_search_capacity(rt.settings):
            try:
                background, evidence = await grounded_text(
                    ctx,
                    name="warm_start_research",
                    system=WARM_START_RESEARCH + "\nAgent id: researcher",
                    task=f"QUESTION: {bb.question}",
                    model=resolve_model("reasoning", rt.settings),
                )
                if evidence:
                    rt.telemetry.record_source("fake" if rt.settings.fake_llm else "gemini_search")
            except Exception as exc:
                if not (is_quota_error(exc) or is_overloaded(exc)):
                    raise
                log.warning("warm_start grounded search failed (%s); falling back to keyless retrieval", exc)

        if not evidence and not rt.settings.fake_llm:
            fb_evidence, fb_sources = await retrieve_fallback_evidence(bb.question)
            if fb_evidence:
                evidence = fb_evidence
                for s_name in fb_sources:
                    rt.telemetry.record_source(s_name)
                if not background:
                    background = "\n".join(
                        f"- {e.title}: {e.snippet or ''}".strip() for e in evidence
                    )

        if not rt.settings.fake_llm and evidence:
            src_label = ",".join(rt.telemetry.retrieval_sources) or "web"
            ledger.put_evidence(
                bb.question,
                background,
                [e.model_dump(mode="json") for e in evidence],
                src_label,
                ttl_s=rt.settings.evidence_cache_ttl_s,
            )

    CitationRegistry(bb.evidence_pool).register(evidence)
    bb.background = background

    draft = await structured_only(
        ctx,
        name="frame_question",
        system=FRAME_TASK + "\nAgent id: moderator",
        task=f"QUESTION: {bb.question}\n<background>\n{background[:3000]}\n</background>",
        schema=QuestionFrameDraft,
        model=resolve_model("structured", rt.settings),
    )
    bb.frame = QuestionFrame(question=bb.question, **draft.model_dump())
    write_bb(ctx, bb)
    await rt.emitter.emit("resilience.updated", **rt.telemetry.to_payload())
    return {"frame": bb.frame.model_dump(), "evidence": len(evidence)}


# ====================================================================== router / plan


async def _persona_vectors(rt: Any, personas: list[PersonaSpec]) -> dict[str, list[float]]:
    missing = [p for p in personas if p.id not in rt.persona_vectors]
    if missing:
        vecs = await rt.embedder.embed([p.skill_text for p in missing], "SEMANTIC_SIMILARITY")
        rt.persona_vectors.update({p.id: v for p, v in zip(missing, vecs, strict=True)})
    return rt.persona_vectors


def mmr(query: list[float], items: dict[str, list[float]], k: int, lam: float = MMR_LAMBDA) -> list[str]:
    """Maximal Marginal Relevance: relevant to the question but different from each other."""
    chosen: list[str] = []
    rest = dict(items)
    while rest and len(chosen) < k:
        def score(pid: str) -> float:
            rel = cosine(query, rest[pid])
            red = max((cosine(rest[pid], items[c]) for c in chosen), default=0.0)
            return lam * rel - (1 - lam) * red
        best = max(rest, key=score)
        chosen.append(best)
        rest.pop(best)
    return chosen


def enforce_council(
    plan: CouncilPlanDraft, frame: QuestionFrame, candidates: list[PersonaSpec], registry: Any,
    *, max_specialists: int, max_guests: int,
) -> list[Seat]:
    """Hard constraints the LLM can't override."""
    allowed = {p.id for p in candidates}
    seats: list[Seat] = []
    for s in plan.seats:
        if s.persona_id in allowed and s.persona_id not in {x.persona_id for x in seats}:
            p = registry.get(s.persona_id)
            seats.append(Seat(persona_id=p.id, display_name=p.display_name, mandate=s.mandate, cluster=p.cluster))
    seats = seats[:max_specialists]

    # Dimension coverage: every frame dimension must be owned by ≥1 specialist.
    for dim in frame.dimensions:
        if not any(dim in registry.get(s.persona_id).dimensions for s in seats):
            owner = next((p for p in candidates if dim in p.dimensions
                          and p.id not in {s.persona_id for s in seats}), None)
            if owner:
                seats.append(Seat(persona_id=owner.id, display_name=owner.display_name, cluster=owner.cluster,
                                  mandate=f"Assess the {dim.replace('_', ' ')} impact."))

    # Co-STORM-style guest experts for perspectives the registry lacks.
    for g in plan.guests[:max_guests]:
        spec = registry.register_guest(g)
        seats.append(Seat(persona_id=spec.id, display_name=spec.display_name, cluster="guest",
                          mandate=g.why_needed, is_guest=True))

    for pid in PROCESS_SEATS:  # always seated
        p = registry.get(pid)
        mandate = {"skeptic": "Stress-test the emerging consensus and expose hidden assumptions."}.get(pid, p.summary)
        seats.append(Seat(persona_id=pid, display_name=p.display_name, mandate=mandate, cluster="process"))
    return seats


async def plan_council_node(ctx: Context) -> list[dict[str, Any]]:
    rt = runtime(ctx)
    bb = read_bb(ctx)
    frame = bb.frame
    assert frame is not None

    routable = rt.registry.routable()
    vectors = await _persona_vectors(rt, routable)
    [qv] = await rt.embedder.embed(
        [f"{frame.proposition} {' '.join(frame.dimensions)} {' '.join(frame.sub_questions)}"], "SEMANTIC_SIMILARITY"
    )
    shortlist_ids = mmr(qv, {p.id: vectors[p.id] for p in routable}, ROUTER_CANDIDATES)
    candidates = [rt.registry.get(pid) for pid in shortlist_ids]

    # Budget planner (R4): adapt seats and rounds to remaining search capacity.
    search_ok = has_search_capacity(rt.settings)
    if rt.settings.fake_llm:
        rt.telemetry.tier = "offline"
        max_spec, max_rounds_cap = rt.settings.max_specialists, rt.settings.max_rounds
    elif not search_ok:
        rt.telemetry.tier = "fallback"
        max_spec = min(rt.settings.max_specialists, 3)
        max_rounds_cap = min(rt.settings.max_rounds, 1)
    elif rt.settings.shared_evidence_pool:
        rt.telemetry.tier = "standard"
        max_spec, max_rounds_cap = rt.settings.max_specialists, rt.settings.max_rounds
    else:
        rt.telemetry.tier = "full"
        max_spec, max_rounds_cap = rt.settings.max_specialists, rt.settings.max_rounds
    rt.effective_max_rounds = max_rounds_cap

    cand_text = "\n".join(f"- {p.id}: {p.display_name} — {p.summary} [dims: {', '.join(p.dimensions)}]"
                          for p in candidates)
    plan = await structured_only(
        ctx, name="plan_council", system=PLAN_TASK.format(max_guests=rt.settings.max_guest_experts)
        + "\nAgent id: moderator",
        task=(f"PROPOSITION: {frame.proposition}\nDIMENSIONS: {', '.join(frame.dimensions)}\n"
              f"SUB-QUESTIONS: {' | '.join(frame.sub_questions)}\n"
              f"Seat at most {max_spec} specialists.\nCANDIDATES:\n{cand_text}"),
        schema=CouncilPlanDraft, model=resolve_model("structured", rt.settings),
    )
    bb.seats = enforce_council(plan, frame, candidates, rt.registry,
                               max_specialists=max_spec,
                               max_guests=rt.settings.max_guest_experts)
    write_bb(ctx, bb)
    await rt.emitter.emit("council.assembled", seats=[s.model_dump() for s in bb.seats],
                          rationale=plan.rationale, frame=frame.model_dump(),
                          resilience=rt.telemetry.to_payload())

    opening = [
        SpeakerAssignment(persona_id=s.persona_id, round=0, kind="opening",
                          directive="Give your opening position on your mandate with evidence.")
        for s in bb.seats if s.persona_id not in ("moderator", "fact_checker")
    ]
    rt.scheduled_turns += len(opening)
    return [a.model_dump() for a in opening]


# ====================================================================== moderate (loop controller)


def _absorb_interjections(bb: Blackboard, items: list[Interjection]) -> list[Interjection]:
    for ij in items:
        bb.user_constraints.append(ij)
    return items


async def moderate_node(ctx: Context, node_input: Any) -> Any:
    rt = runtime(ctx)
    bb = read_bb(ctx)
    frame = bb.frame
    assert frame is not None
    s = rt.settings
    finished_round = node_input.get("round", bb.round) if isinstance(node_input, dict) else bb.round

    # --- 1. consensus, novelty, round summary
    score, _per_dim = consensus(bb, frame.dimensions)
    prev = bb.stance_history[-1] if bb.stance_history else None
    cur = current_stances(bb)
    delta = stance_delta(prev, cur, frame.dimensions) if prev is not None else None
    bb.stance_history.append(cur)
    novelty = round_novelty(bb, finished_round)
    turns = [t for t in bb.turns.values() if t.round == finished_round]
    summary = RoundSummary(
        round=finished_round, consensus=round(score, 4), delta=None if delta is None else round(delta, 4),
        novelty=round(novelty, 3),
        speakers=[t.agent_id for t in turns if t.status == "ok"],
        timed_out=[t.agent_id for t in turns if t.status in ("timeout", "failed")],
        superseded=[t.agent_id for t in turns if t.status == "superseded"],
    )

    # --- 2. steering: user interjections enter session.state here
    new_ij = _absorb_interjections(bb, rt.steering.drain())
    for ij in new_ij:
        await rt.emitter.emit("interjection.received", **ij.model_dump(mode="json"))
    must_speak: list[str] = [ij.target_agent for ij in new_ij if ij.target_agent]
    if new_ij:
        summoned = await _maybe_summon_specialist(rt, bb, new_ij)
        if summoned:
            must_speak.append(summoned.persona_id)
            await rt.emitter.emit("plan.revised", added=[summoned.model_dump()],
                                  reason="user interjection opened a new angle")

    # --- 3. decide: another round, or synthesize?
    next_round = finished_round + 1
    over_budget = rt.elapsed_s > rt.wall_clock_s
    base_rounds = rt.effective_max_rounds if rt.effective_max_rounds is not None else s.max_rounds
    hard_cap = base_rounds + (1 if bb.user_constraints else 0)  # one extra round to honour the user
    converged = delta is not None and delta < s.convergence_epsilon and finished_round >= 1 and not new_ij
    done = over_budget or next_round > hard_cap or converged

    moderator_q: ModeratorQuestionDraft | None = None
    if not done and finished_round >= 1 and novelty < STAGNATION_NOVELTY and not new_ij:
        moderator_q = await _ask_new_question(ctx, rt, bb)

    summary.moderator_note = (
        "converged" if converged else "time budget reached" if over_budget else
        f"user steering: {new_ij[-1].text}" if new_ij else
        f"new question: {moderator_q.question}" if moderator_q else ""
    )
    bb.rounds.append(summary)
    await rt.emitter.emit("round.completed", **summary.model_dump())
    await rt.emitter.emit("consensus.updated", round=finished_round, consensus=summary.consensus,
                          per_dimension={d: {"mean": round(m, 3), "agreement": round(a, 3)}
                                         for d, (m, a) in _per_dim.items()})
    await rt.emitter.emit("resilience.updated", **rt.telemetry.to_payload())

    if done:
        bb.round = finished_round
        write_bb(ctx, bb)
        await rt.checkpointer.save(bb, seq=0, status="synthesizing")
        ctx.route = "synthesize"
        return {"reason": summary.moderator_note or "max rounds"}

    assignments = select_speakers(
        bb, rt.registry, k=s.speakers_per_round, next_round=next_round, consensus_score=score,
        new_interjections=new_ij,
        moderator_question=moderator_q.question if moderator_q else None,
        moderator_addressees=[*must_speak, *(moderator_q.addressed_to if moderator_q else [])],
    )
    bb.round = next_round
    write_bb(ctx, bb)
    await rt.checkpointer.save(bb, seq=0, status="running")
    rt.scheduled_turns += len(assignments)
    ctx.route = "debate"
    return [a.model_dump() for a in assignments]


async def _maybe_summon_specialist(rt: Any, bb: Blackboard, items: list[Interjection]) -> Seat | None:
    """If the user's interjection is closest to an unseated persona, seat it (re-planning)."""
    seated = {s.persona_id for s in bb.seats}
    candidates = [p for p in rt.registry.routable() if p.id not in seated]
    if not candidates or len([s for s in bb.seats if s.cluster != "process"]) >= rt.settings.max_specialists + 2:
        return None
    vectors = await _persona_vectors(rt, candidates)
    [qv] = await rt.embedder.embed([" ".join(i.text for i in items)], "SEMANTIC_SIMILARITY")
    best = max(candidates, key=lambda p: cosine(qv, vectors[p.id]))
    seated_best = max((cosine(qv, vectors[pid]) for pid in seated if pid in vectors), default=0.0)
    if cosine(qv, vectors[best.id]) <= seated_best + 0.05:
        return None  # an existing seat already covers it
    seat = Seat(persona_id=best.id, display_name=best.display_name, cluster=best.cluster,
                mandate=f"Address the user's point: {items[-1].text}")
    bb.seats.append(seat)
    return seat


async def _ask_new_question(ctx: Context, rt: Any, bb: Blackboard) -> ModeratorQuestionDraft | None:
    """Co-STORM moderator move: when the debate stalls, open a new angle from uncited evidence."""
    unused = unused_evidence(bb)
    if not unused:
        return None
    seats = ", ".join(s.persona_id for s in bb.seats if s.cluster != "process")
    try:
        q = await structured_only(
            ctx, name=f"moderator_question_r{bb.round}", system=MODERATOR_QUESTION_TASK + "\nAgent id: moderator",
            task=f"PROPOSITION: {bb.frame.proposition if bb.frame else bb.question}\nSEATS: {seats}\n"
                 f"UNUSED EVIDENCE:\n<evidence>\n{evidence_block(unused)}\n</evidence>",
            schema=ModeratorQuestionDraft, model=resolve_model("structured", rt.settings),
        )
    except Exception:
        log.exception("moderator question failed")
        return None
    unused_refs = {e.ref for e in unused}  # evidence_block shows global refs
    await rt.emitter.emit("moderator.question", question=q.question, addressed_to=q.addressed_to,
                          evidence_refs=[r for r in q.evidence_refs if r in unused_refs])
    return q


__all__ = [
    "BB_KEY",
    "enforce_council",
    "mmr",
    "moderate_node",
    "plan_council_node",
    "recall_node",
    "replay_node",
    "warm_start_node",
]

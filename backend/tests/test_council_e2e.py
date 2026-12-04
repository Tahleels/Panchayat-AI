"""End-to-end: the real ADK Workflow, real nodes, real parsing — on the deterministic fake model."""

import asyncio
import uuid

from panchayat.agents import fake_llm
from panchayat.contracts.council import Interjection
from panchayat.contracts.report import TradeOffReport
from panchayat.memory.long_term import MEMORIES, PRECEDENTS

Q = "What if Pune introduced a 4-day workweek?"


def types_of(service, sid):
    return [e.type for e in service.backends.events.events(sid)]


async def test_full_deliberation(service):
    sid = await service.create(Q, uid="u1", visibility="public")
    await service.run(sid)
    events = service.backends.events.events(sid)
    kinds = [e.type for e in events]

    # contiguous single-writer sequence
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    # phase order
    for a, b in [("memory.recalled", "council.assembled"), ("council.assembled", "turn.completed"),
                 ("round.completed", "report.completed")]:
        assert kinds.index(a) < kinds.index(b)
    assert events[-1].type == "session.status" and events[-1].payload["status"] == "completed"

    seated = next(e for e in events if e.type == "council.assembled").payload["seats"]
    ids = {s["persona_id"] for s in seated}
    assert {"moderator", "fact_checker", "skeptic"} <= ids
    assert any(s["is_guest"] for s in seated)  # Co-STORM warm-start guest expert

    rounds = [e.payload for e in events if e.type == "round.completed"]
    assert 2 <= len(rounds) <= 3  # opening + bounded rebuttal rounds
    # turn policy caps speakers per rebuttal round
    for r in rounds[1:]:
        assert len(r["speakers"]) <= 3

    assert "claim.verified" in kinds
    assert "edge.created" in kinds  # counter-targets became debate-graph edges

    report = TradeOffReport.model_validate(next(e for e in events if e.type == "report.completed").payload["report"])
    assert 0 <= report.confidence.overall <= 1
    assert {a.dimension for a in report.radar} == {"economic", "social", "feasibility", "wellbeing"}
    assert report.citations and all(c.url.startswith("https://") for c in report.citations)
    assert report.consensus_trajectory == [r["consensus"] for r in rounds]


async def test_memory_commit_and_instant_replay(service):
    sid = await service.create(Q, uid="u1", visibility="public")
    await service.run(sid)
    status = service.backends.events.events(sid)[-1].payload
    assert status["memory"]["committed"], status
    vectors = service.backends.vectors._data
    assert vectors[PRECEDENTS] and vectors[MEMORIES]

    # Same question again → served from the debate-synthesis cache without convening the council.
    sid2 = await service.create(Q, uid="u2", visibility="public")
    await service.run(sid2)
    kinds = types_of(service, sid2)
    assert "council.assembled" not in kinds
    assert service.backends.events.events(sid2)[-1].payload["status"] == "replayed"

    # A private session never feeds shared memory, and other users can't replay it.
    sid3 = await service.create("What if Mumbai banned private cars downtown?", uid="u3", visibility="private")
    await service.run(sid3)
    sid4 = await service.create("What if Mumbai banned private cars downtown?", uid="u4", visibility="public")
    await service.run(sid4)
    assert "council.assembled" in types_of(service, sid4)


async def test_repeated_commit_deduplicates(service):
    """Mem0-style: re-committing the same verified findings updates, never duplicates."""
    for _ in range(2):
        sid = await service.create(Q, uid="u1", visibility="public", force_fresh=True)
        await service.run(sid)
    last = service.backends.events.events(sid)[-1].payload["memory"]
    assert last["committed"]
    assert "ADD" not in last["ops"] and "UPDATE" in last["ops"]


async def test_slow_agent_times_out_without_blocking_round(service, settings):
    settings.turn_timeout_s = 0.5
    fake_llm.SLOW_AGENTS["skeptic"] = 3.0
    sid = await service.create(Q, uid="u1")
    await service.run(sid)
    events = service.backends.events.events(sid)
    opening = next(e for e in events if e.type == "round.completed").payload
    assert "skeptic" in opening["timed_out"]
    assert opening["speakers"]  # others completed
    assert events[-1].payload["status"] == "completed"


async def test_voice_barge_in_interrupts_round_and_pivots(service):
    # Make every specialist slow enough that the round is mid-flight when the user barges in.
    sid = await service.create(Q, uid="u1")
    for pid in ["researcher", "data_scientist", "historian", "comparative_analyst", "macro_economist",
                "labour_economist", "sme_owner", "fiscal_analyst", "policy_expert", "legal_analyst",
                "feasibility_analyst", "citizen_advocate", "public_health_expert", "sociologist",
                "equity_advocate", "urban_planner", "environmental_scientist", "technologist", "ethicist",
                "futurist", "skeptic", "guest_local_hr_director"]:
        fake_llm.SLOW_AGENTS[pid] = 1.0

    run = asyncio.create_task(service.run(sid))
    log = service.backends.events
    while "council.assembled" not in types_of(service, sid):
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.2)  # opening round in flight
    cancelled = service.interject(Interjection(
        interjection_id=uuid.uuid4().hex, session_id=sid, urgency="redirect", source="voice",
        text="Assume it only applies to IT companies and government offices.", kind="constraint",
    ))
    assert cancelled > 0
    fake_llm.SLOW_AGENTS.clear()
    await asyncio.wait_for(run, timeout=30)

    events = log.events(sid)
    opening = next(e for e in events if e.type == "round.completed").payload
    assert opening["superseded"], "in-flight turns should be superseded by the barge-in"
    assert "interjection.received" in [e.type for e in events]
    assert "user steering" in opening["moderator_note"]
    # The constraint reached session.state and the next briefings.
    final_bb = service.backends.checkpointer.snapshots[sid]["bb"]
    assert final_bb["user_constraints"][0]["text"].startswith("Assume it only applies")
    assert events[-1].payload["status"] == "completed"

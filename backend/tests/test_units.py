import asyncio

import pytest
from google.genai import types

from panchayat.agents.cards import agent_card_json
from panchayat.agents.registry import default_registry
from panchayat.contracts.arguments import Argument, Claim, CounterTarget, Evidence, Verification
from panchayat.contracts.council import Blackboard, Interjection, QuestionFrame, Seat
from panchayat.council.citations import CitationRegistry, extract_evidence
from panchayat.council.consensus import consensus, stance_delta
from panchayat.council.steering import SteeringChannel, Superseded
from panchayat.council.turn_policy import round_novelty, select_speakers

DIMS = ["economic", "social", "feasibility"]


def _bb() -> Blackboard:
    bb = Blackboard(session_id="s", question="q")
    bb.frame = QuestionFrame(question="q", proposition="p", language="en", dimensions=DIMS,
                             sub_questions=["a", "b"])
    for pid in ["labour_economist", "sociologist", "skeptic", "moderator", "fact_checker"]:
        bb.seats.append(Seat(persona_id=pid, display_name=pid, mandate="m", cluster="x"))
    return bb


def _turn(bb, agent, rnd, stance, claims, targets=()):
    cl = [Claim(claim_id=f"c-{agent}-{rnd}-{i}", agent_id=agent, round=rnd, text=t, kind="factual",
                confidence=0.8) for i, t in enumerate(claims)]
    arg = Argument(turn_id=f"s:{rnd}:{agent}", agent_id=agent, round=rnd, kind="opening", stance=stance,
                   claims=cl, counter_targets=list(targets))
    bb.turns[arg.turn_id] = arg
    for c in cl:
        bb.claims[c.claim_id] = c


def test_registry_has_22_personas_in_clusters():
    reg = default_registry()
    assert len(reg.all()) == 23 and len(reg.routable()) == 20
    assert not any(p.cluster == "guest" for p in reg.all())  # guests are session-scoped (fork)
    assert {"process", "evidence", "economic", "governance", "human", "systems", "values"} == set(reg.clusters())


def test_agent_card_is_valid_a2a():
    card = agent_card_json(default_registry().get("labour_economist"), "https://x.run.app")
    assert card["name"] == "Labour-Market Economist"
    assert card["supportedInterfaces"][0]["url"] == "https://x.run.app/a2a/labour_economist"
    assert card["skills"][0]["outputModes"] == ["application/vnd.panchayat.argument+json"]
    assert "counter_targets" in card["x-panchayat"]["argumentSchema"]["properties"]


def test_citations_from_grounding_metadata_are_deduplicated_globally():
    gm = types.GroundingMetadata(
        grounding_chunks=[types.GroundingChunk(web=types.GroundingChunkWeb(uri=f"https://s/{i}", title=f"t{i}"))
                          for i in range(3)],
        grounding_supports=[types.GroundingSupport(segment=types.Segment(text="fact"), grounding_chunk_indices=[1],
                                                   confidence_scores=[0.9])],
    )
    local = extract_evidence(gm)
    assert [e.ref for e in local] == [1, 2, 3] and local[1].snippet == "fact"
    pool: list[Evidence] = []
    reg = CitationRegistry(pool)
    m1 = reg.register(local)
    m2 = reg.register([local[2].model_copy(update={"ref": 1})])  # same URL from another agent
    assert m2[1].ref == m1[3].ref == 3 and len(pool) == 3
    assert CitationRegistry.bind([1, 99, 1], m1) == [m1[1]]  # unknown refs dropped, no dupes


def test_consensus_and_delta():
    bb = _bb()
    _turn(bb, "labour_economist", 0, {"economic": 0.8, "social": 0.5}, ["x"])
    _turn(bb, "sociologist", 0, {"economic": 0.7, "social": -0.5}, ["y"])
    score, per = consensus(bb, DIMS)
    assert per["economic"][1] > 0.9 and per["social"][1] < 0.6
    assert 0 < score < 1
    assert stance_delta({"a": {"economic": 0.0, "social": 0.0}}, {"a": {"economic": 0.4, "social": 0.0}}, DIMS) == pytest.approx(0.4 / 3)


def test_turn_policy_prioritises_rebutted_agent_and_user_target():
    bb = _bb()
    _turn(bb, "labour_economist", 0, {"economic": 0.5}, ["Output per hour rises 10% in pilots"])
    _turn(bb, "sociologist", 0, {"economic": -0.2}, ["Families gain time together"],
          targets=[CounterTarget(target_claim_id="c-labour_economist-0-0", target_agent_id="labour_economist",
                                 relation="rebuts", strength=0.9, reason="pilot bias")])
    _turn(bb, "skeptic", 0, {"economic": 0.0}, ["Costs are hidden"])
    out = select_speakers(bb, default_registry(), k=1, next_round=1, consensus_score=0.3, new_interjections=[])
    assert out[0].persona_id == "labour_economist"
    assert out[0].focus_claim_ids == ["c-labour_economist-0-0"]

    ij = Interjection(interjection_id="i", session_id="s", text="what about families?", target_agent="sociologist")
    out = select_speakers(bb, default_registry(), k=1, next_round=1, consensus_score=0.3, new_interjections=[ij])
    assert out[0].persona_id == "sociologist" and "addressed you directly" in out[0].directive


def test_skeptic_obliged_when_consensus_high_and_novelty_detects_repetition():
    bb = _bb()
    _turn(bb, "labour_economist", 0, {"economic": 0.5}, ["Output per hour rises ten percent in pilots"])
    _turn(bb, "sociologist", 1, {"economic": 0.5}, ["Output per hour rises ten percent in the pilots"])
    assert round_novelty(bb, 1) == 0.0
    out = select_speakers(bb, default_registry(), k=3, next_round=2, consensus_score=0.9, new_interjections=[])
    sk = next(a for a in out if a.persona_id == "skeptic")
    assert "attack the strongest claim" in sk.directive


def test_fact_check_flag_creates_obligation():
    bb = _bb()
    _turn(bb, "labour_economist", 0, {"economic": 0.5}, ["x"])
    bb.claims["c-labour_economist-0-0"].verification = Verification(verdict="unsupported", rationale="r",
                                                                    checked_round=0)
    out = select_speakers(bb, default_registry(), k=1, next_round=1, consensus_score=0.2, new_interjections=[])
    assert out[0].persona_id == "labour_economist" and "unsupported" in out[0].directive


async def test_steering_redirect_supersedes_only_inflight_turns():
    ch = SteeringChannel()
    results = []

    async def turn(delay):
        try:
            async with ch.turn_scope():
                await asyncio.sleep(delay)
            results.append("ok")
        except Superseded:
            results.append("superseded")

    tasks = [asyncio.create_task(turn(d)) for d in (0.01, 1.0)]
    await asyncio.sleep(0.1)
    n = ch.submit(Interjection(interjection_id="i", session_id="s", text="stop", urgency="redirect"))
    await asyncio.gather(*tasks)
    assert n == 1 and sorted(results) == ["ok", "superseded"]
    assert [i.text for i in ch.drain()] == ["stop"] and not ch.has_pending


async def test_plain_cancellation_still_propagates():
    ch = SteeringChannel()

    async def turn():
        async with ch.turn_scope():
            await asyncio.sleep(1)

    t = asyncio.create_task(turn())
    await asyncio.sleep(0.01)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t


async def test_voice_barge_in_tool_routes_to_sink(settings):
    from panchayat.events.log import InMemoryEventLog
    from panchayat.voice.barge_in import BargeInHandler

    got = []
    handler = BargeInHandler(settings, lambda ij: got.append(ij) or 3, InMemoryEventLog())
    agent = handler.build_agent("sid-1", "u1")
    tool = agent.tools[0]
    out = await tool(text="Only IT companies", urgency="redirect", target_agent="labour_economist", language="hi")
    assert out["turns_interrupted"] == 3 and got[0].urgency == "redirect" and got[0].session_id == "sid-1"
    rc = handler.run_config()
    assert rc.input_audio_transcription.language_codes == settings.voice_language_hints
    assert rc.session_resumption is not None and rc.context_window_compression is not None

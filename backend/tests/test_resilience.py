"""Free-tier resilience: per-model pacing, quota-aware failover, single-call grounded turns, failure text."""

import asyncio
import json
import time

import pytest
from google.adk.models.google_llm import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.workflow import START, Workflow, node
from google.genai import errors, types

from panchayat.agents import models
from panchayat.agents.models import (
    ChainLlm,
    PacedGemini,
    QuotaInfo,
    RateLimiter,
    resolve_model,
    supports_grounding,
)
from panchayat.agents.turns import grounded_structured
from panchayat.config import Settings
from panchayat.contracts.arguments import ArgumentDraft
from panchayat.council.citations import bind_by_supports
from panchayat.services.council_service import describe_failure, failure_kind


@pytest.fixture(autouse=True)
def _fresh_quota_state():
    models.quota_board.reset()
    models._limiters.clear()
    models._merge_unsupported.clear()
    yield
    models.quota_board.reset()


def _429(daily: bool, retry: str | None = None) -> errors.ClientError:
    details: list[dict] = []
    if daily:
        details.append({"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                        "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]})
    if retry:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry})
    return errors.ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                              "message": "You exceeded your current quota", "details": details}})


def _gm(chunks: list[tuple[str, str]], supports: list[tuple[str, list[int]]]) -> types.GroundingMetadata:
    return types.GroundingMetadata(
        grounding_chunks=[types.GroundingChunk(web=types.GroundingChunkWeb(uri=u, title=t)) for u, t in chunks],
        grounding_supports=[
            types.GroundingSupport(segment=types.Segment(text=s), grounding_chunk_indices=idx) for s, idx in supports
        ],
        web_search_queries=["pune four day week"],
    )


# ---------------------------------------------------------------- pacing + quota parsing

async def test_rate_limiter_admits_rpm_then_waits(monkeypatch):
    lim = RateLimiter(rpm=3)
    clock = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    slept: list[float] = []

    async def fake_sleep(s: float) -> None:
        slept.append(s)
        clock[0] += s

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    for _ in range(3):
        await lim.acquire()
    assert slept == []
    await lim.acquire()
    assert len(slept) == 1 and 59.9 < slept[0] < 60.2


def test_quota_info_reads_daily_flag_and_retry_delay():
    assert QuotaInfo(_429(daily=True)).daily
    info = QuotaInfo(_429(daily=False, retry="33s"))
    assert not info.daily and info.retry_after == 33.0


def test_gemini_tier_wiring(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    s = Settings(fake_llm=False, model_fast="gemini-3.6-flash", model_rpm=7, model_retry_attempts=5,
                 model_fallbacks=["gemini-3.1-flash-lite", "litellm:openrouter/x/y:free"])
    m = resolve_model("fast", s)
    assert isinstance(m, ChainLlm)
    assert [x.model for x in m.members] == ["gemini-3.6-flash", "gemini-3.1-flash-lite"]  # no key: OpenRouter skipped
    p = m.primary
    assert isinstance(p, PacedGemini) and p.rpm == 7
    assert p.retry_options is not None and p.retry_options.attempts == 5
    assert 429 not in (p.retry_options.http_status_codes or [])  # 429 belongs to the failover logic
    assert supports_grounding(m) and m.capabilities.output_schema_and_tools  # Gemini 3: one call per turn
    assert not PacedGemini(model="gemini-2.5-flash").capabilities.output_schema_and_tools
    assert not PacedGemini(model="gemini-3.6-flash", merge_mode="off").merged


def test_structured_tier_uses_gemma_without_search(monkeypatch):
    s = Settings(fake_llm=False, model_fast="gemini-3.6-flash", model_structured="gemma-4-31b-it", gemma_rpm=25)
    m = resolve_model("structured", s)
    assert m.primary.model == "gemma-4-31b-it" and m.primary.rpm == 25
    assert not supports_grounding(m)  # Gemma accepts the search tool but never searches: never attach it
    assert not m.merged
    assert resolve_model("fast", s).primary.model == "gemini-3.6-flash"  # grounded tiers stay on Gemini


def test_openrouter_member_when_key_present(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    s = Settings(fake_llm=False, model_structured="litellm:openrouter/nvidia/nemotron-3.5-super-vl:free", openrouter_rpm=18)
    m = resolve_model("structured", s)
    assert type(m.primary).__name__ == "PacedLiteLlm" and m.primary.rpm == 18
    assert m.primary.model == "openrouter/nvidia/nemotron-3.5-super-vl:free"
    assert not supports_grounding(m)


# ---------------------------------------------------------------- failover

def _ok(text="ok"):
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))


async def test_daily_quota_fails_over_to_next_model(monkeypatch):
    calls: list[str] = []

    async def fake_generate(self, llm_request, stream=False):
        calls.append(llm_request.model)
        if llm_request.model == "gemini-a":
            raise _429(daily=True)
        yield _ok()

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)
    chain = ChainLlm(model="gemini-a", members=[PacedGemini(model="gemini-a", rpm=100), PacedGemini(model="gemini-b", rpm=100)])
    out = [r async for r in chain.generate_content_async(LlmRequest(model="gemini-a"))]
    assert calls == ["gemini-a", "gemini-b"] and out[0].content.parts[0].text == "ok"
    assert not models.quota_board.available("gemini-a")  # parked: later calls skip it outright
    calls.clear()
    [r async for r in chain.generate_content_async(LlmRequest(model="gemini-a"))]
    assert calls == ["gemini-b"]


async def test_search_degrades_to_ungrounded_model_when_gemini_exhausted(monkeypatch):
    seen: list[tuple[str, bool]] = []

    async def fake_generate(self, llm_request, stream=False):
        has_search = any(getattr(t, "google_search", None) is not None for t in (llm_request.config.tools or []))
        seen.append((llm_request.model, has_search))
        if llm_request.model.startswith("gemini"):
            raise _429(daily=True)
        yield _ok("ungrounded answer")

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)
    chain = ChainLlm(model="gemini-3.6-flash", members=[PacedGemini(model="gemini-3.6-flash", rpm=100),
                                                       PacedGemini(model="gemma-4-31b-it", rpm=100)])
    req = LlmRequest(model="gemini-3.6-flash", config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())]))
    out = [r async for r in chain.generate_content_async(req)]
    assert seen == [("gemini-3.6-flash", True), ("gemma-4-31b-it", False)]  # search stripped for Gemma
    assert out[0].content.parts[0].text == "ungrounded answer"


async def test_merged_request_without_capable_member_is_temporary(monkeypatch):
    models.quota_board.block("gemini-3.6-flash", 600)
    chain = ChainLlm(model="gemini-3.6-flash", members=[PacedGemini(model="gemini-3.6-flash", rpm=100),
                                                       PacedGemini(model="gemma-4-31b-it", rpm=100)])
    req = LlmRequest(model="gemini-3.6-flash", config=types.GenerateContentConfig(
        tools=[types.Tool(google_search=types.GoogleSearch())], response_schema=ArgumentDraft))
    with pytest.raises(models.MergeUnavailable):
        [r async for r in chain.generate_content_async(req)]
    assert "gemini-3.6-flash" not in models._merge_unsupported  # not a permanent refusal


async def test_merged_request_falls_back_when_capable_models_run_out(monkeypatch):
    async def fake_generate(self, llm_request, stream=False):
        raise _429(daily=True)
        yield  # pragma: no cover

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)
    chain = ChainLlm(model="gemini-3.6-flash", members=[PacedGemini(model="gemini-3.6-flash", rpm=100),
                                                       PacedGemini(model="gemini-3.5-flash-lite", rpm=100)])
    req = LlmRequest(model="gemini-3.6-flash", config=types.GenerateContentConfig(
        tools=[types.Tool(google_search=types.GoogleSearch())], response_schema=ArgumentDraft))
    with pytest.raises(models.MergeUnavailable):
        [r async for r in chain.generate_content_async(req)]


async def test_overloaded_model_is_skipped(monkeypatch):
    calls: list[str] = []

    async def fake_generate(self, llm_request, stream=False):
        calls.append(llm_request.model)
        if llm_request.model == "gemma-a":
            raise errors.ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE", "message": "high demand"}})
        yield _ok()

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)
    chain = ChainLlm(model="gemma-a", members=[PacedGemini(model="gemma-a", rpm=100), PacedGemini(model="gemma-b", rpm=100)])
    out = [r async for r in chain.generate_content_async(LlmRequest(model="gemma-a"))]
    assert calls == ["gemma-a", "gemma-b"] and out
    assert not models.quota_board.available("gemma-a")


async def test_unexplained_429_gets_one_short_retry(monkeypatch):
    slept: list[float] = []

    async def fake_generate(self, llm_request, stream=False):
        raise _429(daily=False)
        yield  # pragma: no cover

    async def fake_sleep(s: float) -> None:
        slept.append(s)

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    with pytest.raises(errors.ClientError):
        [r async for r in PacedGemini(model="gemini-a", rpm=100).generate_content_async(LlmRequest(model="gemini-a"))]
    assert slept == [15.0] and not models.quota_board.available("gemini-a")


async def test_per_minute_limit_waits_retry_delay_then_succeeds(monkeypatch):
    attempts = {"n": 0}
    slept: list[float] = []

    async def fake_generate(self, llm_request, stream=False):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise _429(daily=False, retry="7s")
        yield _ok()

    async def fake_sleep(s: float) -> None:
        slept.append(s)

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    m = PacedGemini(model="gemini-a", rpm=100)
    out = [r async for r in m.generate_content_async(LlmRequest(model="gemini-a"))]
    assert out and slept == [7.0] and attempts["n"] == 2


# ---------------------------------------------------------------- single-call grounded turns

DRAFT = {
    "headline": "A 4-day week helps knowledge workers but strains small firms",
    "body": "Short argument.",
    "claims": [
        {"text": "Iceland's trials kept productivity steady across 2,500 workers", "kind": "factual", "confidence": 0.8, "evidence_refs": []},
        {"text": "Small manufacturers would face higher overtime costs", "kind": "causal", "confidence": 0.5, "evidence_refs": []},
    ],
    "stance": {"economic": 0.2, "social": 0.5, "feasibility": -0.1},
    "counter_targets": [],
}


def test_bind_by_supports_attaches_only_supported_sources():
    draft = ArgumentDraft.model_validate(DRAFT)
    gm = _gm(
        [("https://a.example/iceland", "Iceland trial"), ("https://b.example/other", "Other")],
        [("Iceland's trials kept productivity steady across 2,500 workers", [0])],
    )
    evidence = bind_by_supports(draft, gm)
    assert [e.url for e in evidence] == ["https://a.example/iceland", "https://b.example/other"]
    assert draft.claims[0].evidence_refs == [1]
    assert draft.claims[1].evidence_refs == []  # unsupported claim gets no invented citation


async def test_merged_turn_is_one_request_with_schema_and_search(monkeypatch):
    requests: list = []

    async def fake_generate(self, llm_request, stream=False):
        requests.append(llm_request)
        yield LlmResponse(
            content=types.Content(role="model", parts=[types.Part(text=json.dumps(DRAFT))]),
            grounding_metadata=_gm(
                [("https://a.example/iceland", "Iceland trial")],
                [("Iceland's trials kept productivity steady across 2,500 workers", [0])],
            ),
        )

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)
    model = PacedGemini(model="gemini-3.6-flash", rpm=100)
    result: dict = {}

    async def turn_node(ctx, node_input):
        t = await grounded_structured(ctx, name="economist", system="You are an economist.", briefing="Q?",
                                      schema=ArgumentDraft, research_model=model, formalize_model=model)
        result["turn"] = t
        return {"ok": True}

    wf = Workflow(name="t", edges=[(START, node(turn_node, name="turn", rerun_on_resume=True))])
    sessions = InMemorySessionService()
    await sessions.create_session(app_name="t", user_id="u", session_id="s")
    runner = Runner(node=wf, app_name="t", session_service=sessions)
    async for _ in runner.run_async(user_id="u", session_id="s",
                                    new_message=types.Content(role="user", parts=[types.Part(text="go")])):
        pass

    assert len(requests) == 1  # research + formalize collapsed into a single call
    req = requests[0]
    assert req.config.response_schema is not None or req.config.response_json_schema is not None
    assert any(getattr(t, "google_search", None) is not None for t in (req.config.tools or []))
    turn = result["turn"]
    assert turn.draft.claims[0].evidence_refs == [1]
    assert turn.evidence[0].url == "https://a.example/iceland"


async def test_merge_rejection_falls_back_to_two_phase(monkeypatch):
    requests: list = []

    async def fake_generate(self, llm_request, stream=False):
        requests.append(llm_request)
        has_schema = llm_request.config.response_schema is not None or llm_request.config.response_json_schema is not None
        has_tools = bool(llm_request.config.tools)
        if has_schema and has_tools:
            raise errors.ClientError(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                                                     "message": "Tool use with a response mime type: 'application/json' is unsupported"}})
        text = json.dumps(DRAFT) if has_schema else "Analysis prose."
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)
    model = PacedGemini(model="gemini-3.6-flash", rpm=100)
    out: dict = {}

    async def turn_node(ctx, node_input):
        out["turn"] = await grounded_structured(ctx, name="economist", system="s", briefing="Q?",
                                                schema=ArgumentDraft, research_model=model, formalize_model=model)
        return {}

    wf = Workflow(name="t2", edges=[(START, node(turn_node, name="turn", rerun_on_resume=True))])
    sessions = InMemorySessionService()
    await sessions.create_session(app_name="t2", user_id="u", session_id="s")
    async for _ in Runner(node=wf, app_name="t2", session_service=sessions).run_async(
        user_id="u", session_id="s", new_message=types.Content(role="user", parts=[types.Part(text="go")])
    ):
        pass

    assert len(requests) == 3  # rejected merged call, then research + formalize
    assert out["turn"].draft.headline.startswith("A 4-day week")
    assert not model.merged  # remembered for the rest of the process


# ---------------------------------------------------------------- failure text

def test_failure_classification():
    quota = RuntimeError("429 RESOURCE_EXHAUSTED. You exceeded your current quota")
    assert failure_kind(quota) == "quota" and "quota" in describe_failure(quota).lower()
    assert failure_kind(RuntimeError("403 PERMISSION_DENIED")) == "auth"
    assert failure_kind(ValueError("boom")) == "internal"
    wrapped = RuntimeError("Dynamic node council failed")
    wrapped.__cause__ = _429(daily=True)
    assert failure_kind(wrapped) == "quota"


@pytest.mark.parametrize("schema_name", [
    "arguments.ArgumentDraft", "arguments.FactCheckDraft", "council.QuestionFrameDraft",
    "council.CouncilPlanDraft", "council.ModeratorQuestionDraft", "report.TradeOffReportDraft",
])
def test_llm_schemas_are_valid_for_gemini_developer_api(schema_name):
    """Free-form dicts become additionalProperties, which the Developer API rejects client-side."""
    import importlib

    from google import genai
    from google.genai import _transformers

    mod, cls = schema_name.split(".")
    schema = getattr(importlib.import_module(f"panchayat.contracts.{mod}"), cls)
    _transformers.t_schema(genai.Client(api_key="offline")._api_client, schema)  # raises if unsupported


def test_quota_info_parses_retry_in_and_limit_zero():
    msg = errors.ClientError(429, {"error": {"code": 429, "message": "Quota limit: 0. Please retry in 32.5s"}})
    info = QuotaInfo(msg)
    assert info.daily and info.retry_after == 32.5


def test_sqlite_ledger_persists_blocks_embeddings_and_evidence(tmp_path):
    from panchayat.agents.ledger import ResilienceLedger, SessionTelemetry

    db = tmp_path / "cache.db"
    ledger = ResilienceLedger(db)
    ledger.record_request("gemini-3.6-flash")
    ledger.record_block("gemini-3.6-flash", 120.0, daily=True, reason="429")
    ledger.put_embedding("gemini-embedding-001", "SEMANTIC_SIMILARITY", "pune 4-day", [0.1, 0.9])
    ledger.put_evidence(
        "What if Pune introduced a 4-day workweek?",
        "Summary text",
        [{"ref": 1, "url": "https://en.wikipedia.org/wiki/Four-day_workweek", "title": "Four-day workweek"}],
        "wikipedia",
        ttl_s=3600,
    )
    ledger.close()

    reopened = ResilienceLedger(db)
    assert reopened.is_daily_exhausted("gemini-3.6-flash")
    assert "gemini-3.6-flash" in reopened.active_blocks()
    assert reopened.get_embedding("gemini-embedding-001", "SEMANTIC_SIMILARITY", "pune 4-day") == [0.1, 0.9]
    ev = reopened.get_evidence("  what if pune introduced a 4-day workweek? ")
    assert ev is not None and ev[2] == "wikipedia" and ev[1][0]["title"] == "Four-day workweek"
    reopened.close()

    tel = SessionTelemetry(tier="standard")
    tel.record_model_call("gemma-4-31b-it", grounded=False)
    tel.record_saved_call(3)
    tel.record_failover("gemini-3.6-flash", "gemma-4-31b-it", "429 rate-limited")
    payload = tel.to_payload()
    assert payload["saved_calls"] == 3 and payload["json_calls"] == 1 and len(payload["failovers"]) == 1


def test_validate_draft_tolerates_markdown_fenced_json():
    from panchayat.agents.turns import _validate_draft

    fenced = f"Here is the JSON:\n```json\n{json.dumps(DRAFT)}\n```"
    parsed = _validate_draft(fenced, ArgumentDraft)
    assert parsed.headline == DRAFT["headline"]


def test_compile_briefing_includes_shared_evidence_pool():
    from panchayat.contracts.arguments import Evidence
    from panchayat.contracts.council import Blackboard, QuestionFrame, Seat, SpeakerAssignment
    from panchayat.council.briefing import compile_briefing

    bb = Blackboard(
        session_id="s1",
        question="What if Pune introduced a 4-day workweek?",
        frame=QuestionFrame(
            question="What if Pune introduced a 4-day workweek?",
            proposition="A 4-day workweek in Pune is net positive.",
            language="en",
            dimensions=["economic", "social", "feasibility"],
            sub_questions=["Productivity?", "Small firm costs?"],
        ),
        evidence_pool=[Evidence(ref=1, url="https://example.org/1", title="Pilot study", snippet="Productivity held.")],
    )
    seat = Seat(persona_id="macro_economist", display_name="Macro-Economist", mandate="Output", cluster="economic")
    assign = SpeakerAssignment(persona_id="macro_economist", round=0, kind="opening", directive="Opening")
    text = compile_briefing(bb, seat, assign, include_pool=True)
    assert "EVIDENCE POOL" in text and "[1] Pilot study" in text


async def test_chain_fails_over_without_sleeping_when_fallback_available(monkeypatch):
    calls: list[str] = []
    slept: list[float] = []

    async def fake_generate(self, llm_request, stream=False):
        calls.append(llm_request.model)
        if llm_request.model == "gemini-a":
            raise _429(daily=False, retry="45s")
        yield _ok("fallback-ok")

    async def fake_sleep(s: float) -> None:
        slept.append(s)

    monkeypatch.setattr(Gemini, "generate_content_async", fake_generate)
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    chain = ChainLlm(
        model="gemini-a",
        members=[PacedGemini(model="gemini-a", rpm=100), PacedGemini(model="gemma-b", rpm=100)],
    )
    out = [r async for r in chain.generate_content_async(LlmRequest(model="gemini-a"))]
    assert calls == ["gemini-a", "gemma-b"]
    assert slept == []  # failed over immediately without sleeping 45s
    assert out[0].content.parts[0].text == "fallback-ok"

"""Deterministic offline model: schema-valid outputs + fake grounding metadata.

Used by tests, by ``FAKE_LLM=1`` local dev (frontend work with zero quota), and for recorded demos.
It reads the same prompts the real model gets, so it exercises the real parsing and binding code.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import AsyncGenerator
from typing import Any

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import Field

SLOW_AGENTS: dict[str, float] = {}  # process-wide test hook: agent id → extra latency (seconds)


def _h(s: str) -> float:
    return int(hashlib.sha256(s.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


def _request_text(req: LlmRequest) -> str:
    parts: list[str] = []
    si = req.config.system_instruction if req.config else None
    if si is not None:
        parts.append(si if isinstance(si, str) else str(si))
    for c in req.contents or []:
        for p in c.parts or []:
            if p.text:
                parts.append(p.text)
    return "\n".join(parts)


def _agent_id(text: str) -> str:
    m = re.search(r"Agent id: (\S+)", text)
    return m.group(1) if m else "agent"


def _dimensions(text: str) -> list[str]:
    m = re.search(r"DIMENSIONS: ([^\n]+)", text)
    return [d.strip() for d in m.group(1).split(",")] if m else ["economic", "social", "feasibility"]


def _evidence_count(text: str) -> int:
    return len(re.findall(r"^\[\d+\] ", text, flags=re.MULTILINE))


class FakeLlm(BaseLlm):
    model: str = "fake"
    latency_s: float = 0.01
    slow_agents: dict[str, float] = Field(default_factory=dict)  # agent id → extra delay (tests for timeouts / barge-in)

    @classmethod
    def supported_models(cls) -> list[str]:
        return ["fake"]

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        text = _request_text(llm_request)
        agent = _agent_id(text)
        await asyncio.sleep(self.latency_s + self.slow_agents.get(agent, SLOW_AGENTS.get(agent, 0.0)))
        schema = llm_request.config.response_schema if llm_request.config else None

        if schema is None:  # research phase → prose + grounding metadata
            yield self._research(agent, text)
            return
        name = schema.__name__ if isinstance(schema, type) else str(schema)
        payload = getattr(self, f"_{name}", self._unknown)(agent, text)
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=json.dumps(payload))]))

    # ------------------------------------------------------------ phase A
    def _research(self, agent: str, text: str) -> LlmResponse:
        n = 2 + int(_h(agent + text[:40]) * 2)
        chunks = [
            types.GroundingChunk(
                web=types.GroundingChunkWeb(
                    uri=f"https://example.org/{agent}/{i}", title=f"{agent} source {i}", domain="example.org"
                )
            )
            for i in range(n)
        ]
        prose = f"{agent} analysis: evidence suggests mixed effects across dimensions."
        supports = [
            types.GroundingSupport(
                segment=types.Segment(text=f"Finding {i} reported by {agent} source {i}."),
                grounding_chunk_indices=[i],
                confidence_scores=[0.8],
            )
            for i in range(n)
        ]
        return LlmResponse(
            content=types.Content(role="model", parts=[types.Part(text=prose)]),
            grounding_metadata=types.GroundingMetadata(
                grounding_chunks=chunks, grounding_supports=supports, web_search_queries=[f"{agent} query"]
            ),
        )

    # ------------------------------------------------------------ phase B / structured calls
    def _ArgumentDraft(self, agent: str, text: str) -> dict[str, Any]:
        dims = _dimensions(text)
        n_ev = _evidence_count(text.split("<evidence>")[-1])
        targets = [c for c in re.findall(r"\[(c-[a-z0-9_]+-\d+-\d+)\]", text) if f"-{agent}-" not in c]
        base = _h(agent) * 2 - 1
        return {
            "headline": f"{agent}: a measured position",
            "body": f"As {agent}, I weigh the trade-offs carefully.",
            "claims": [
                {"text": f"{agent} factual point {i}", "kind": "factual" if i == 0 else "causal",
                 "confidence": round(0.55 + 0.1 * i, 2), "evidence_refs": [1 + i] if n_ev > i else []}
                for i in range(2)
            ],
            "counter_targets": [
                {"target_claim_id": targets[0], "relation": "rebuts" if base < 0 else "supports",
                 "strength": 0.6, "reason": f"{agent} disagrees on magnitude"}
            ] if targets else [],
            "stance": {d: round(max(-1.0, min(1.0, base + 0.2 * (_h(agent + d) - 0.5))), 3) for d in dims},
        }

    def _FactCheckDraft(self, agent: str, text: str) -> dict[str, Any]:
        ids = re.findall(r"^- \[(c-[a-z0-9_]+-\d+-\d+)\]", text, flags=re.MULTILINE)
        verdicts = ["verified", "contested", "verified", "unsupported"]
        return {"verdicts": [
            {"claim_id": cid, "verdict": verdicts[i % 4], "rationale": "checked", "evidence_refs": [1]}
            for i, cid in enumerate(ids)
        ]}

    def _QuestionFrameDraft(self, agent: str, text: str) -> dict[str, Any]:
        return {
            "proposition": "The proposed change would be net beneficial.",
            "language": "en", "geography": None, "horizon": "1-3 years",
            "dimensions": ["economic", "social", "feasibility", "wellbeing"],
            "sub_questions": ["What happens to output?", "Who bears the cost?"],
            "controversy_axes": ["productivity vs cost"],
        }

    def _CouncilPlanDraft(self, agent: str, text: str) -> dict[str, Any]:
        cands = re.findall(r"^- (\w+):", text.split("CANDIDATES:")[-1], flags=re.MULTILINE)
        return {
            "seats": [{"persona_id": c, "mandate": f"Own the {c} angle"} for c in cands[:6]],
            "guests": [{"display_name": "Local HR Director", "expertise": "HR policy at large local employers",
                        "why_needed": "ground truth on adoption", "dimensions": ["economic", "feasibility"]}],
            "rationale": "coverage and disagreement",
        }

    def _ModeratorQuestionDraft(self, agent: str, text: str) -> dict[str, Any]:
        return {"question": "What does the unused evidence imply for small firms?", "evidence_refs": [1],
                "addressed_to": []}

    def _TradeOffReportDraft(self, agent: str, text: str) -> dict[str, Any]:
        dims = _dimensions(text)
        return {
            "executive_summary": "The council found real gains with uneven costs.",
            "verdict": "Promising with conditions.",
            "tradeoffs": [{"dimension": d, "upside": "gain", "downside": "cost", "who_benefits": ["workers"],
                           "who_bears_cost": ["small firms"], "claim_ids": []} for d in dims],
            "scenarios": [{"name": n, "narrative": n, "triggers": ["adoption"], "likelihood": p}
                          for n, p in (("best", 0.25), ("base", 0.5), ("worst", 0.25))],
            "recommendations": ["Pilot first"], "open_questions": ["Informal sector effects?"],
            "minority_report": "Skeptic: costs are underestimated.",
        }

    def _unknown(self, agent: str, text: str) -> dict[str, Any]:
        return {}

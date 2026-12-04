"""The two-phase grounded → structured turn, shared by specialists, the fact-checker and the moderator.

Phase A  LlmAgent + google_search (thinking model). Free-text analysis; grounding metadata is captured
         by an ``after_model_callback`` closure (not session state, so parallel branches never collide).
Phase B  LlmAgent + ``output_schema``. Converts the analysis into the typed draft, citing evidence by index.

ADK reports ``output_schema_and_tools=False`` for current Gemini models, so the phases can't be merged
into one call. When a model reports True, ``single_call`` can collapse them.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.context import Context
from google.adk.models.llm_response import LlmResponse
from google.adk.tools import google_search
from pydantic import BaseModel

from panchayat.contracts.arguments import Evidence
from panchayat.council.citations import evidence_block, extract_evidence

from .models import model_label, supports_grounding


@dataclass
class TurnResult[T: BaseModel]:
    draft: T
    evidence: list[Evidence]  # local 1-based refs, as shown to the model
    research_text: str
    model: str
    latency_ms: int
    grounding_queries: list[str] = field(default_factory=list)


def _safe_name(s: str) -> str:
    return "".join(c if c.isalnum() or c == "_" else "_" for c in s)[:60]


async def grounded_structured[T: BaseModel](
    ctx: Context,
    *,
    name: str,
    system: str,
    briefing: str,
    schema: type[T],
    research_model: Any,
    formalize_model: Any,
    grounded: bool = True,
) -> TurnResult[T]:
    started = time.perf_counter()
    captured: list[Any] = []

    def capture(callback_context: CallbackContext, llm_response: LlmResponse) -> None:
        if llm_response.grounding_metadata is not None:
            captured.append(llm_response.grounding_metadata)

    use_search = grounded and supports_grounding(research_model)
    researcher = LlmAgent(
        name=_safe_name(f"{name}_research"),
        model=research_model,
        instruction=lambda _ctx: system,  # callable → ADK skips {state} templating
        tools=[google_search] if use_search else [],
        include_contents="none",
        after_model_callback=capture,
    )
    from .prompts import formalize_task, research_task

    research_out = await ctx.run_node(researcher, node_input=research_task(briefing))
    research_text = research_out if isinstance(research_out, str) else str(research_out or "")

    evidence: list[Evidence] = []
    queries: list[str] = []
    for gm in captured:
        for ev in extract_evidence(gm):
            if all(e.url != ev.url for e in evidence):
                evidence.append(ev.model_copy(update={"ref": len(evidence) + 1}))
        queries.extend(getattr(gm, "web_search_queries", None) or [])

    formalizer = LlmAgent(
        name=_safe_name(f"{name}_formalize"),
        model=formalize_model,
        instruction=lambda _ctx: system,
        output_schema=schema,
        include_contents="none",
    )
    task = formalize_task(briefing, research_text, evidence_block(evidence), schema.__name__)
    raw = await ctx.run_node(formalizer, node_input=task)
    draft = schema.model_validate(raw)

    return TurnResult(
        draft=draft,
        evidence=evidence,
        research_text=research_text,
        model=model_label(research_model),
        latency_ms=int((time.perf_counter() - started) * 1000),
        grounding_queries=queries,
    )


async def grounded_text(
    ctx: Context, *, name: str, system: str, task: str, model: Any
) -> tuple[str, list[Evidence]]:
    """Phase A only: grounded prose + evidence (Co-STORM warm-start background research)."""
    captured: list[Any] = []

    def capture(callback_context: CallbackContext, llm_response: LlmResponse) -> None:
        if llm_response.grounding_metadata is not None:
            captured.append(llm_response.grounding_metadata)

    agent = LlmAgent(
        name=_safe_name(name),
        model=model,
        instruction=lambda _ctx: system,
        tools=[google_search] if supports_grounding(model) else [],
        include_contents="none",
        after_model_callback=capture,
    )
    out = await ctx.run_node(agent, node_input=task)
    evidence: list[Evidence] = []
    for gm in captured:
        for ev in extract_evidence(gm):
            if all(e.url != ev.url for e in evidence):
                evidence.append(ev.model_copy(update={"ref": len(evidence) + 1}))
    return (out if isinstance(out, str) else str(out or "")), evidence


async def structured_only[T: BaseModel](
    ctx: Context, *, name: str, system: str, task: str, schema: type[T], model: Any
) -> T:
    """A single structured call with no tools (planning, framing, reporting)."""
    agent = LlmAgent(
        name=_safe_name(name),
        model=model,
        instruction=lambda _ctx: system,
        output_schema=schema,
        include_contents="none",
    )
    return schema.model_validate(await ctx.run_node(agent, node_input=task))

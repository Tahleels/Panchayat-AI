"""The two-phase grounded → structured turn, shared by specialists, the fact-checker and the moderator.

Phase A  LlmAgent + google_search (thinking model). Free-text analysis; grounding metadata is captured
         by an ``after_model_callback`` closure (not session state, so parallel branches never collide).
Phase B  LlmAgent + ``output_schema``. Converts the analysis into the typed draft, citing evidence by index.

ADK reports ``output_schema_and_tools=False`` for current Gemini models, so the phases can't be merged
into one call. When a model reports True, ``single_call`` can collapse them.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.context import Context
from google.adk.models.llm_response import LlmResponse
from google.adk.tools import google_search
from pydantic import BaseModel, ValidationError

from panchayat.contracts.arguments import Evidence
from panchayat.council.citations import bind_by_supports, evidence_block, extract_evidence

from .models import (
    _LAST_MODEL,
    MergeUnavailable,
    _chain,
    can_merge,
    is_merge_rejection,
    last_used_model,
    mark_merge_unsupported,
    model_label,
    supports_grounding,
)

log = logging.getLogger(__name__)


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


def _validate_draft[T: BaseModel](raw: Any, schema: type[T]) -> T:
    """Validate structured ADK output, tolerating markdown fences or surrounding prose from fallback models."""
    if isinstance(raw, schema):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
        if fence:
            text = fence.group(1).strip()
        try:
            return schema.model_validate_json(text)
        except ValidationError:
            start, end = text.find("{"), text.rfind("}")
            if start != -1 and end > start:
                return schema.model_validate(json.loads(text[start : end + 1]))
            raise
    return schema.model_validate(raw)


async def _merged_turn[T: BaseModel](
    ctx: Context, *, name: str, system: str, briefing: str, schema: type[T], model: Any
) -> TurnResult[T]:
    """One call: Google Search grounding AND the typed schema (Gemini 3+). Halves calls per turn.

    The model can't see numbered evidence in a single call, so it leaves ``evidence_refs`` empty and
    claims are bound to sources afterwards from the response's own ``grounding_supports``.
    """
    from .prompts import merged_task

    started = time.perf_counter()
    captured: list[Any] = []

    def capture(callback_context: CallbackContext, llm_response: LlmResponse) -> None:
        if llm_response.grounding_metadata is not None:
            captured.append(llm_response.grounding_metadata)

    agent = LlmAgent(
        name=_safe_name(f"{name}_turn"),
        model=model,
        instruction=lambda _ctx: system,
        tools=[google_search],
        output_schema=schema,
        include_contents="none",
        after_model_callback=capture,
    )
    tok = _LAST_MODEL.set(None)
    try:
        raw = await ctx.run_node(agent, node_input=merged_task(briefing, schema.__name__))
        draft = _validate_draft(raw, schema)
        used = last_used_model(model_label(model))
    finally:
        _LAST_MODEL.reset(tok)
    evidence: list[Evidence] = []
    queries: list[str] = []
    for gm in captured:
        queries.extend(getattr(gm, "web_search_queries", None) or [])
    if captured:
        evidence = bind_by_supports(draft, captured[-1])
    return TurnResult(
        draft=draft,
        evidence=evidence,
        research_text="",
        model=used,
        latency_ms=int((time.perf_counter() - started) * 1000),
        grounding_queries=queries,
    )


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
    if grounded and can_merge(research_model):
        try:
            return await _merged_turn(ctx, name=name, system=system, briefing=briefing, schema=schema, model=research_model)
        except Exception as exc:
            if any(isinstance(e, MergeUnavailable) for e in _chain(exc)):
                pass  # merge-capable models are rate-limited right now: two phases for this turn only
            elif is_merge_rejection(exc):  # the model refuses schema + tools together: remember it
                log.warning("model %s rejected merged grounded turns; using two-phase turns", model_label(research_model))
                mark_merge_unsupported(research_model)
            else:
                raise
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
    tok = _LAST_MODEL.set(None)
    try:
        raw = await ctx.run_node(formalizer, node_input=task)
        draft = _validate_draft(raw, schema)
        used = last_used_model(model_label(research_model))
    finally:
        _LAST_MODEL.reset(tok)

    return TurnResult(
        draft=draft,
        evidence=evidence,
        research_text=research_text,
        model=used,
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
    """A single structured call with no tools (planning, framing, reporting, pooled turns)."""
    agent = LlmAgent(
        name=_safe_name(name),
        model=model,
        instruction=lambda _ctx: system,
        output_schema=schema,
        include_contents="none",
    )
    raw = await ctx.run_node(agent, node_input=task)
    try:
        return _validate_draft(raw, schema)
    except (ValidationError, json.JSONDecodeError, ValueError) as exc:
        log.warning("structured_only %s validation failed (%s); retrying once", name, exc)
        retry_agent = LlmAgent(
            name=_safe_name(f"{name}_retry"),
            model=model,
            instruction=lambda _ctx: system,
            output_schema=schema,
            include_contents="none",
        )
        correction = (
            f"{task}\n\nIMPORTANT: Your previous response failed JSON schema validation ({exc}). "
            f"Return strictly valid JSON matching {schema.__name__} with no extra text."
        )
        return _validate_draft(await ctx.run_node(retry_agent, node_input=correction), schema)


async def pooled_structured[T: BaseModel](
    ctx: Context,
    *,
    name: str,
    system: str,
    briefing: str,
    pool_evidence: list[Evidence],
    schema: type[T],
    model: Any,
) -> TurnResult[T]:
    """Single-call turn over the shared Evidence Pool (runs on Gemma / OpenRouter / Gemini fallback)."""
    from .prompts import pooled_task

    started = time.perf_counter()
    tok = _LAST_MODEL.set(None)
    try:
        draft = await structured_only(
            ctx,
            name=f"{name}_pooled",
            system=system,
            task=pooled_task(briefing, schema.__name__),
            schema=schema,
            model=model,
        )
        used = last_used_model(model_label(model))
    finally:
        _LAST_MODEL.reset(tok)
    return TurnResult(
        draft=draft,
        evidence=pool_evidence,
        research_text="",
        model=used,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )

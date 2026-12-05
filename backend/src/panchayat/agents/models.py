"""Model tiers, providers and free-tier economics.

Tiers
  reasoning   grounded research, synthesis            (Gemini: needs Google Search)
  fast        grounded fact-checks                    (Gemini: needs Google Search)
  structured  ungrounded JSON: framing, planning, formalizing turns, moderator questions
              (any provider: Gemma 4 on the Gemini API, OpenRouter via LiteLLM, or Gemini)

Providers, by model name
  gemini-*                Gemini API; Google Search grounding; Gemini 3+ merges search + schema in one call
  gemma-*                 Gemini API; system prompts + JSON schema, but NO search grounding
  litellm:<provider/...>  LiteLLM, e.g. ``litellm:openrouter/nvidia/nemotron-3.5-super-vl:free``

Every tier resolves to a :class:`ChainLlm`: the tier's model followed by ``MODEL_FALLBACKS``. Quotas are
per model, so when one is exhausted the chain moves on, choosing per request only members that can
serve it (a search request needs a Gemini member; search + schema in one call needs a Gemini 3+ one).
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
import os
import re
import time
from collections import deque
from collections.abc import AsyncGenerator
from typing import Any, Literal

from google.adk.models.base_llm import BaseLlm
from google.adk.models.google_llm import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import Field

from panchayat.config import Settings

from .ledger import ResilienceLedger, current_telemetry, get_ledger, reset_ledgers

log = logging.getLogger(__name__)
Tier = Literal["reasoning", "fast", "structured"]
_FAILOVER_FAST: contextvars.ContextVar[bool] = contextvars.ContextVar("panchayat_failover_fast", default=False)
_LAST_MODEL: contextvars.ContextVar[str | None] = contextvars.ContextVar("panchayat_last_model", default=None)


def last_used_model(default: str) -> str:
    return _LAST_MODEL.get() or default


# ---------------------------------------------------------------- pacing + quota memory

class RateLimiter:
    """Sliding-window requests-per-minute gate. Callers queue FIFO instead of stampeding."""

    def __init__(self, rpm: int) -> None:
        self.rpm = max(1, rpm)
        self._stamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = time.monotonic()
                while self._stamps and now - self._stamps[0] >= 60.0:
                    self._stamps.popleft()
                if len(self._stamps) < self.rpm:
                    self._stamps.append(now)
                    return
                await asyncio.sleep(60.0 - (now - self._stamps[0]) + 0.05)


_limiters: dict[tuple[str, int], RateLimiter] = {}


def limiter_for(model: str, rpm: int) -> RateLimiter:
    """One limiter per model: free quotas are per model, so different models run in parallel."""
    key = (model, rpm)
    if key not in _limiters:
        _limiters[key] = RateLimiter(rpm)
    return _limiters[key]


class QuotaBoard:
    """Process-wide memory (optionally backed by SQLite ledger) of rate-limited models."""

    def __init__(self) -> None:
        self._until: dict[str, float] = {}
        self._strikes: dict[str, int] = {}
        self._ledger: ResilienceLedger | None = None

    def bind_ledger(self, ledger: ResilienceLedger | None) -> None:
        self._ledger = ledger
        if ledger is not None:
            now = time.monotonic()
            for model, rem in ledger.active_blocks().items():
                self._until[model] = max(self._until.get(model, 0.0), now + rem)

    def available(self, model: str) -> bool:
        return time.monotonic() >= self._until.get(model, 0.0)

    def block(self, model: str, seconds: float, *, daily: bool = False, reason: str = "") -> None:
        self._until[model] = time.monotonic() + seconds
        if self._ledger is not None:
            self._ledger.record_block(model, seconds, daily=daily, reason=reason)

    def strike(self, model: str) -> int:
        self._strikes[model] = self._strikes.get(model, 0) + 1
        return self._strikes[model]

    def clear(self, model: str) -> None:
        self._strikes.pop(model, None)

    def reset(self) -> None:
        self._until.clear()
        self._strikes.clear()
        reset_ledgers()


quota_board = QuotaBoard()
_merge_unsupported: set[str] = set()  # models that rejected schema + tools in one call


class QuotaInfo:
    """What a 429 tells us: how long to wait, and whether the daily quota is gone."""

    def __init__(self, exc: BaseException) -> None:
        payload: Any = getattr(exc, "details", None) or {}
        text = f"{exc} {payload}"
        self.daily = bool(
            re.search(r"PerDay|per day|daily|free-models-per-day|limit:\s*0\b", text, re.IGNORECASE)
        )
        m = re.search(
            r"(?:retryDelay['\"]?\s*[:=]\s*['\"]?|retry\s+in\s+)(\d+(?:\.\d+)?)s",
            text,
            re.IGNORECASE,
        )
        self.retry_after = float(m.group(1)) if m else None


def _chain(exc: BaseException) -> list[BaseException]:
    """The exception plus its causes (ADK wraps child-node failures in DynamicNodeFailError)."""
    seen: list[BaseException] = []
    cur: BaseException | None = exc
    while cur is not None and cur not in seen and len(seen) < 8:
        seen.append(cur)
        nxt = getattr(cur, "error", None)
        cur = nxt if isinstance(nxt, BaseException) else (cur.__cause__ or cur.__context__)
    return seen


def is_quota_error(exc: BaseException) -> bool:
    for e in _chain(exc):
        if getattr(e, "code", None) == 429 or getattr(e, "status_code", None) == 429:
            return True
        text = str(e)
        if "RESOURCE_EXHAUSTED" in text or type(e).__name__ == "RateLimitError":
            return True
    return False


def is_overloaded(exc: BaseException) -> bool:
    """503 'high demand' (after the SDK's own 5xx retries): skip this model for a minute, try the next."""
    for e in _chain(exc):
        code = getattr(e, "code", None) or getattr(e, "status_code", None)
        if code in (503, 529) or "UNAVAILABLE" in str(e) or "overloaded" in str(e).lower():
            return True
    return False


def is_merge_rejection(exc: BaseException) -> bool:
    """400s that mean 'this model can't do response_schema together with tools'."""
    for e in _chain(exc):
        if getattr(e, "code", None) == 400:
            text = str(e).lower()
            if any(k in text for k in ("mime type", "response_schema", "response schema", "tool use", "unsupported")):
                return True
    return False


class MergeUnavailable(RuntimeError):
    """No member that can do search + schema in one call is available right now (not a permanent refusal)."""


async def paced_attempts(
    name: str,
    rpm: int,
    call: Any,
    *,
    failover_fast: bool | None = None,
    grounded: bool = False,
) -> AsyncGenerator[LlmResponse, None]:
    """Run ``call()`` for one model under its RPM limiter; wait out per-minute 429s, park daily ones.

    When ``failover_fast`` is True (i.e. ``ChainLlm`` has another eligible model ready), a 429
    immediately parks the model and re-raises so failover happens in milliseconds instead of sleeping
    past ``TURN_TIMEOUT_S``.
    """
    fast = _FAILOVER_FAST.get() if failover_fast is None else failover_fast
    telemetry = current_telemetry()
    ledger = quota_board._ledger
    for attempt in range(3):
        await limiter_for(name, rpm).acquire()
        if ledger is not None:
            ledger.record_request(name)
        try:
            async for response in call():
                yield response
            quota_board.clear(name)
            _LAST_MODEL.set(name)
            if telemetry is not None:
                telemetry.record_model_call(name, grounded=grounded)
            return
        except Exception as exc:
            if not is_quota_error(exc):
                raise
            info = QuotaInfo(exc)
            strikes = quota_board.strike(name)
            if fast:
                block_s = 3600.0 if info.daily else min(info.retry_after or 60.0, 300.0)
                quota_board.block(name, block_s, daily=info.daily, reason=str(exc))
                log.warning("model %s rate-limited (daily=%s); failing over immediately", name, info.daily)
                raise
            # Only a server-provided retryDelay marks a per-minute limit worth waiting out twice;
            # an unexplained 429 gets one short retry, then the chain moves to the next model.
            give_up = info.daily or strikes >= 3 or attempt == 2 or (info.retry_after is None and attempt >= 1)
            if give_up:
                quota_board.block(name, 3600.0 if info.daily else 300.0, daily=info.daily, reason=str(exc))
                log.warning("model %s rate-limited (daily=%s); skipping it for now", name, info.daily)
                raise
            wait = min(info.retry_after or 15.0, 65.0)
            log.info("model %s rate-limited; retrying in %.0fs", name, wait)
            await asyncio.sleep(wait)


# ---------------------------------------------------------------- providers

def supports_merged_turns(model: str, mode: str) -> bool:
    if mode == "off" or model in _merge_unsupported:
        return False
    if mode == "on":
        return True
    m = re.match(r"gemini-(\d+)", model)  # auto: Gemini 3+ accepts structured output with built-in tools
    return bool(m and int(m.group(1)) >= 3)


class PacedGemini(Gemini):
    """A Gemini-API model (Gemini or Gemma) behind its own RPM limiter and 429 handling."""

    rpm: int = 10
    merge_mode: str = "auto"  # auto | on | off
    simulate_429: bool = False

    @property
    def capabilities(self) -> Any:
        from google.adk.models._capabilities import LlmCapabilities

        return LlmCapabilities(output_schema_and_tools=self.merged)

    @property
    def merged(self) -> bool:
        return self.grounded and supports_merged_turns(self.model, self.merge_mode)

    @property
    def grounded(self) -> bool:
        return self.model.startswith("gemini")  # Gemma accepts the tool but never searches

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        request = llm_request if llm_request.model == self.model else llm_request.model_copy(update={"model": self.model})
        parent = super().generate_content_async

        async def _call() -> AsyncGenerator[LlmResponse, None]:
            if self.simulate_429 and self.model.startswith("gemini"):
                raise genai_errors.ClientError(
                    429,
                    {
                        "error": {
                            "code": 429,
                            "status": "RESOURCE_EXHAUSTED",
                            "message": f"Simulated 429 on {self.model} (GenerateRequestsPerDayPerProjectPerModel-FreeTier)",
                            "details": [
                                {
                                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                                    "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}],
                                }
                            ],
                        }
                    },
                )
            async for resp in parent(request, stream=stream):
                yield resp

        async for response in paced_attempts(
            self.model, self.rpm, _call, grounded=_wants_search(request)
        ):
            yield response


def _paced_litellm_cls() -> type[BaseLlm]:
    from google.adk.models.lite_llm import LiteLlm  # optional heavy import, only when configured

    class PacedLiteLlm(LiteLlm):
        """OpenRouter (or any LiteLLM provider) behind an RPM limiter. Never grounded."""

        rpm: int = 18

        async def generate_content_async(
            self, llm_request: LlmRequest, stream: bool = False
        ) -> AsyncGenerator[LlmResponse, None]:
            parent = super().generate_content_async
            async for response in paced_attempts(
                self.model, self.rpm, lambda: parent(llm_request, stream=stream), grounded=False
            ):
                yield response

    return PacedLiteLlm


# ---------------------------------------------------------------- the chain

def _wants_search(req: LlmRequest) -> bool:
    return any(getattr(t, "google_search", None) is not None for t in (req.config.tools or []))


def _wants_schema(req: LlmRequest) -> bool:
    return req.config.response_schema is not None or req.config.response_json_schema is not None


def _without_search(req: LlmRequest) -> LlmRequest:
    cfg = req.config.model_copy(update={"tools": [t for t in (req.config.tools or []) if getattr(t, "google_search", None) is None] or None})
    return req.model_copy(update={"config": cfg})


def member_label(m: BaseLlm) -> str:
    return m.model if not type(m).__name__.endswith("LiteLlm") else f"litellm:{m.model}"


class ChainLlm(BaseLlm):
    """Primary model plus fallbacks across providers; picks per request the members that can serve it."""

    members: list[BaseLlm] = Field(default_factory=list)

    @property
    def primary(self) -> BaseLlm:
        return self.members[0]

    @property
    def capabilities(self) -> Any:
        return self.primary.capabilities

    @property
    def merged(self) -> bool:
        return isinstance(self.primary, PacedGemini) and self.primary.merged

    @property
    def grounded(self) -> bool:
        return isinstance(self.primary, PacedGemini) and self.primary.grounded

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        search, schema = _wants_search(llm_request), _wants_schema(llm_request)
        live = [m for m in self.members if quota_board.available(m.model)]

        if search and schema:  # merged grounded turn: only Gemini 3+ members qualify
            eligible = [m for m in live if isinstance(m, PacedGemini) and m.merged]
            if not eligible:
                raise MergeUnavailable("no merge-capable model available; use two-phase turns")
            plan = [(m, llm_request) for m in eligible]
        elif search:  # grounded research: Gemini members first, then degrade to ungrounded rather than fail
            grounded = [m for m in live if isinstance(m, PacedGemini) and m.grounded]
            rest = [m for m in live if m not in grounded]
            plan = [(m, llm_request) for m in grounded] + [(m, _without_search(llm_request)) for m in rest]
        else:
            plan = [(m, llm_request) for m in live]

        last: BaseException | None = None
        merged_request = search and schema
        telemetry = current_telemetry()
        for i, (member, request) in enumerate(plan):
            if search and not _wants_search(request) and i > 0:
                log.warning("no grounded model available; %s answers without Google Search", member_label(member))
            has_next = i < len(plan) - 1
            tok = _FAILOVER_FAST.set(has_next)
            try:
                async for response in member.generate_content_async(request, stream=stream):
                    yield response
                return
            except Exception as exc:
                reason = ""
                if is_quota_error(exc):
                    reason = "429 rate-limited"
                elif is_overloaded(exc):
                    quota_board.block(member.model, 60.0, reason="503 overloaded")
                    log.warning("model %s is overloaded; trying the next model", member_label(member))
                    reason = "503 overloaded"
                elif has_next and not (merged_request and is_merge_rejection(exc)) and getattr(
                    exc, "code", None
                ) in (400, 404):
                    quota_board.block(member.model, 3600.0, reason=f"{getattr(exc, 'code', '')} unavailable")
                    log.warning("model %s unavailable (%s); trying the next model", member_label(member), exc)
                    reason = f"{getattr(exc, 'code', 'error')} unavailable"
                else:
                    raise
                if telemetry is not None and has_next:
                    telemetry.record_failover(
                        member_label(member), member_label(plan[i + 1][0]), reason
                    )
                last = exc
            finally:
                _FAILOVER_FAST.reset(tok)
        if last is not None:
            if merged_request:  # every merge-capable model is out: let the turn fall back to two phases
                raise MergeUnavailable("merge-capable models are rate-limited") from last
            raise last
        raise genai_errors.ClientError(
            429,
            {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                       "message": "every configured model is rate-limited: "
                       + ", ".join(member_label(m) for m in self.members)}},
        )


def build_member(name: str, settings: Settings) -> BaseLlm:
    if name.startswith("litellm:"):
        return _paced_litellm_cls()(model=name.removeprefix("litellm:"), rpm=settings.openrouter_rpm)
    rpm = settings.gemma_rpm if name.startswith("gemma") else settings.model_rpm
    return PacedGemini(
        model=name,
        rpm=rpm,
        merge_mode=settings.merge_grounded_turns,
        simulate_429=settings.simulate_gemini_429,
        # 429 is handled by paced_attempts / ChainLlm; the SDK only retries transient 5xx.
        retry_options=types.HttpRetryOptions(
            attempts=settings.model_retry_attempts,
            initial_delay=2.0,
            max_delay=30.0,
            http_status_codes=[500, 502, 503, 504],
        ),
    )


def resolve_model(tier: Tier, settings: Settings) -> str | BaseLlm:
    if settings.fake_llm:
        from .fake_llm import FakeLlm

        return FakeLlm()
    quota_board.bind_ledger(get_ledger(settings.effective_cache_db_path()))
    primary = {
        "reasoning": settings.model_reasoning,
        "fast": settings.model_fast,
        "structured": settings.model_structured or settings.model_fast,
    }[tier]
    names = [primary, *[m for m in settings.model_fallbacks if m != primary]]
    if not os.environ.get("OPENROUTER_API_KEY"):
        skipped = [n for n in names[1:] if n.startswith("litellm:openrouter/")]
        names = [n for n in names if n not in skipped]
        if skipped:
            log.info("OPENROUTER_API_KEY not set; skipping %s", ", ".join(skipped))
    members = [build_member(n, settings) for n in names]
    return ChainLlm(model=primary, members=members)


# ---------------------------------------------------------------- helpers used by turns

def mark_merge_unsupported(model: Any) -> None:
    target = model.primary if isinstance(model, ChainLlm) else model
    _merge_unsupported.add(model_label(target))


def model_label(model: str | BaseLlm) -> str:
    return model if isinstance(model, str) else model.model


def supports_grounding(model: str | BaseLlm) -> bool:
    """Attach Google Search only for models that really search (Gemini). Gemma silently ignores it."""
    if isinstance(model, ChainLlm | PacedGemini):
        return model.grounded
    # The fake model emits synthetic grounding metadata itself, so it needs no tool attached.
    return model_label(model).startswith("gemini")


def can_merge(model: Any) -> bool:
    return isinstance(model, ChainLlm | PacedGemini) and model.merged


def has_search_capacity(settings: Settings) -> bool:
    """True when at least one Gemini search-capable model is configured and not currently blocked."""
    if settings.fake_llm:
        return True
    if settings.simulate_gemini_429:
        return False
    quota_board.bind_ledger(get_ledger(settings.effective_cache_db_path()))
    candidates = [settings.model_reasoning, settings.model_fast, *settings.model_fallbacks]
    return any(m.startswith("gemini") and quota_board.available(m) for m in candidates)

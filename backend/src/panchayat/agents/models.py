"""Model tier resolution. Seats ask for a tier; this maps it to a Gemini ID, a LiteLLM-backed
provider (``litellm:<provider/model>``), or the offline fake."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import AsyncGenerator
from typing import Literal

from google.adk.models.base_llm import BaseLlm
from google.adk.models.google_llm import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from panchayat.config import Settings

Tier = Literal["reasoning", "fast"]


class RateLimiter:
    """Sliding-window requests-per-minute gate shared by every model call in the process.

    The free tier counts requests per minute per project; a council's opening round alone fans out
    ~2 calls per seat, so without pacing the burst trips 429 before any backoff can help.
    """

    def __init__(self, rpm: int) -> None:
        self.rpm = max(1, rpm)
        self._stamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:  # FIFO: callers queue instead of stampeding when the window frees up
            while True:
                now = time.monotonic()
                while self._stamps and now - self._stamps[0] >= 60.0:
                    self._stamps.popleft()
                if len(self._stamps) < self.rpm:
                    self._stamps.append(now)
                    return
                await asyncio.sleep(60.0 - (now - self._stamps[0]) + 0.05)


_limiters: dict[int, RateLimiter] = {}


def limiter_for(rpm: int) -> RateLimiter:
    if rpm not in _limiters:
        _limiters[rpm] = RateLimiter(rpm)
    return _limiters[rpm]


class PacedGemini(Gemini):
    """Gemini with client-side RPM pacing in front of the SDK's own 429/5xx exponential backoff."""

    rpm: int = 10

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        await limiter_for(self.rpm).acquire()
        async for response in super().generate_content_async(llm_request, stream=stream):
            yield response


def resolve_model(tier: Tier, settings: Settings) -> str | BaseLlm:
    if settings.fake_llm:
        from .fake_llm import FakeLlm

        return FakeLlm()
    name = settings.model_reasoning if tier == "reasoning" else settings.model_fast
    if name.startswith("litellm:"):
        from google.adk.models.lite_llm import LiteLlm  # optional dependency: `uv add litellm`

        return LiteLlm(model=name.removeprefix("litellm:"))
    return PacedGemini(
        model=name,
        rpm=settings.model_rpm,
        retry_options=types.HttpRetryOptions(
            attempts=settings.model_retry_attempts,
            initial_delay=4.0,
            max_delay=45.0,
            http_status_codes=[429, 500, 502, 503, 504],
        ),
    )


def model_label(model: str | BaseLlm) -> str:
    return model if isinstance(model, str) else model.model


def supports_grounding(model: str | BaseLlm) -> bool:
    """Google Search grounding is a Gemini built-in tool; other providers argue from supplied evidence."""
    # The fake model emits synthetic grounding metadata itself, so it needs no tool attached.
    return model_label(model).startswith("gemini")

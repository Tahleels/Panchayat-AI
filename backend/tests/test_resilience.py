"""Free-tier resilience: client-side RPM pacing, SDK retry wiring, readable failure classification."""

import asyncio
import time

from panchayat.agents.models import PacedGemini, RateLimiter, resolve_model, supports_grounding
from panchayat.config import Settings
from panchayat.services.council_service import describe_failure, failure_kind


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
    await lim.acquire()  # 4th request in the same minute must wait for the window
    assert len(slept) == 1 and 59.9 < slept[0] < 60.2


def test_gemini_tier_is_paced_with_retries():
    s = Settings(fake_llm=False, model_rpm=7, model_retry_attempts=5)
    m = resolve_model("fast", s)
    assert isinstance(m, PacedGemini)
    assert m.rpm == 7 and m.retry_options is not None and m.retry_options.attempts == 5
    assert 429 in (m.retry_options.http_status_codes or [])
    assert supports_grounding(m)


def test_failure_classification():
    quota = RuntimeError("429 RESOURCE_EXHAUSTED. You exceeded your current quota")
    assert failure_kind(quota) == "quota" and "quota" in describe_failure(quota).lower()
    assert failure_kind(RuntimeError("403 PERMISSION_DENIED")) == "auth"
    assert failure_kind(ValueError("boom")) == "internal"
